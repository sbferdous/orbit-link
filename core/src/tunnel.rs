//! A tunnel: one long-lived two-way pipe between two of my devices, carrying text and byte messages in order.
//! It is what the phone app's computer link (OrbitLink) and the computer's service already spoke over a
//! WebSocket, so that whole language rides the core's connection unchanged, from anywhere, with nothing to set up.
//! On the stream, after the "tunnel" request and its answer: 1 byte kind (0 text, 1 bytes), 4-byte length, data.

use std::panic::{AssertUnwindSafe, catch_unwind};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex};

use anyhow::{Result, ensure};
use iroh::endpoint::{RecvStream, SendStream};
use tokio::runtime::Handle;
use tokio::sync::{mpsc, watch};

/// Biggest message either way (a screen picture, a file chunk, a long list).
pub const MAX: usize = 16 << 20;
/// Bytes waiting to go out before sending refuses (senders wait at a few MB; this stops one that doesn't).
const BACKLOG: u64 = 32 << 20;

/// Holds one of a device's few tunnel places; gives it back when the tunnel is over.
pub(crate) struct Slot(pub(crate) Arc<Mutex<std::collections::HashMap<String, usize>>>, pub(crate) String);

impl Drop for Slot {
    fn drop(&mut self) {
        let mut m = self.0.lock().unwrap();
        if let Some(n) = m.get_mut(&self.1) {
            *n -= 1;
            if *n == 0 {
                m.remove(&self.1);
            }
        }
    }
}

/// What a tunnel tells the app. Called in order on one background thread per tunnel; may block briefly
/// (that slows the other side down, as it should).
#[uniffi::export(with_foreign)]
pub trait TunnelListener: Send + Sync {
    fn text(&self, text: String);
    fn bytes(&self, data: Vec<u8>);
    /// The tunnel is over: `failed` when the connection broke rather than either side closing it.
    fn closed(&self, failed: bool);
}

#[derive(uniffi::Object)]
pub struct Tunnel {
    rt: Handle,
    out: Arc<Mutex<Option<mpsc::UnboundedSender<(u8, Vec<u8>)>>>>,
    queued: Arc<AtomicU64>,
    recv: Mutex<Option<RecvStream>>,
    stop: watch::Sender<bool>,
    listening: AtomicBool,
    slot: Mutex<Option<Slot>>,
}

impl Tunnel {
    pub(crate) fn new(rt: Handle, mut send: SendStream, recv: RecvStream, slot: Option<Slot>) -> Arc<Tunnel> {
        let (tx, mut rx) = mpsc::unbounded_channel::<(u8, Vec<u8>)>();
        let queued = Arc::new(AtomicU64::new(0));
        let (stop, _) = watch::channel(false);
        let q = queued.clone();
        rt.spawn(async move {
            // ends when the tunnel is closed or dropped, after sending what was queued: a goodbye still arrives
            while let Some((kind, data)) = rx.recv().await {
                let mut head = [kind, 0, 0, 0, 0];
                head[1..].copy_from_slice(&(data.len() as u32).to_be_bytes());
                let ok = send.write_all(&head).await.is_ok() && send.write_all(&data).await.is_ok();
                q.fetch_sub(data.len() as u64, Ordering::Relaxed);
                if !ok {
                    break;
                }
            }
            let _ = send.finish();
        });
        Arc::new(Tunnel {
            rt,
            out: Arc::new(Mutex::new(Some(tx))),
            queued,
            recv: Mutex::new(Some(recv)),
            stop,
            listening: AtomicBool::new(false),
            slot: Mutex::new(slot),
        })
    }

    fn put(&self, kind: u8, data: Vec<u8>) -> bool {
        if data.len() > MAX || self.queued.load(Ordering::Relaxed) > BACKLOG {
            return false;
        }
        let n = data.len() as u64;
        let out = self.out.lock().unwrap();
        let Some(tx) = out.as_ref() else { return false };
        self.queued.fetch_add(n, Ordering::Relaxed);
        if tx.send((kind, data)).is_err() {
            self.queued.fetch_sub(n, Ordering::Relaxed);
            return false;
        }
        true
    }
}

async fn read_one(r: &mut RecvStream) -> Result<Option<(u8, Vec<u8>)>> {
    let mut head = [0u8; 5];
    match r.read_exact(&mut head).await {
        Ok(()) => {}
        Err(iroh::endpoint::ReadExactError::FinishedEarly(0)) => return Ok(None), // closed between messages
        Err(e) => return Err(e.into()),
    }
    let n = u32::from_be_bytes(head[1..].try_into()?) as usize;
    ensure!(n <= MAX, "message too big");
    let mut b = Vec::with_capacity(n.min(64 << 10)); // grown as it arrives: announcing a big one costs nothing
    while b.len() < n {
        let at = b.len();
        b.resize((at + (64 << 10)).min(n), 0);
        r.read_exact(&mut b[at..]).await?;
    }
    Ok(Some((head[0], b)))
}

#[uniffi::export]
impl Tunnel {
    /// Queues text; false once the tunnel is closed. Never waits.
    pub fn send_text(&self, text: String) -> bool {
        self.put(0, text.into_bytes())
    }

    /// Queues bytes; false once the tunnel is closed. Never waits.
    pub fn send_bytes(&self, data: Vec<u8>) -> bool {
        self.put(1, data)
    }

    /// Bytes queued and not yet sent: big senders wait while this is high. 0 once closed (nothing more will go,
    /// so a sender waiting on it moves on and finds out with its next send).
    pub fn queued(&self) -> u64 {
        if self.out.lock().unwrap().is_none() {
            return 0;
        }
        self.queued.load(Ordering::Relaxed)
    }

    /// Starts delivering what arrives, in order. Once per tunnel.
    pub fn listen(&self, listener: Arc<dyn TunnelListener>) {
        if self.listening.swap(true, Ordering::SeqCst) {
            return;
        }
        let Some(mut recv) = self.recv.lock().unwrap().take() else { return };
        let mut stopped = self.stop.subscribe();
        let rt = self.rt.clone();
        let out = self.out.clone();
        let slot = self.slot.lock().unwrap().take(); // given back when this reader ends
        self.rt.spawn_blocking(move || {
            let _slot = slot;
            let failed = loop {
                let next = rt.block_on(async {
                    tokio::select! {
                        m = read_one(&mut recv) => m,
                        _ = stopped.changed() => Ok(None),
                    }
                });
                let (kind, d) = match next {
                    Ok(Some(m)) => m,
                    Ok(None) => break false,
                    Err(_) => break true,
                };
                // the app failed on it (a foreign exception arrives here as a panic): end as broken, so both sides
                // hear of it, instead of this thread dying and the app believing in a dead tunnel
                let delivered = catch_unwind(AssertUnwindSafe(|| match kind {
                    0 => listener.text(String::from_utf8_lossy(&d).into_owned()),
                    _ => listener.bytes(d),
                }));
                if delivered.is_err() {
                    break true;
                }
            };
            let _ = recv.stop(0u32.into());
            out.lock().unwrap().take(); // the other side is gone: nothing more goes out either
            let _ = catch_unwind(AssertUnwindSafe(|| listener.closed(failed)));
        });
    }

    /// Ends it: what's queued still goes, then the other side hears it closed.
    pub fn end(&self) {
        self.out.lock().unwrap().take();
        self.slot.lock().unwrap().take();
        let _ = self.stop.send(true);
    }
}

impl Drop for Tunnel {
    fn drop(&mut self) {
        let _ = self.stop.send(true);
    }
}
