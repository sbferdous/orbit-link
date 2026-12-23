//! Orbit core: one device's identity, its group ("My devices") and its links to them.
//! Every device is equal: each listens and each dials, by key, not by address. See DESIGN.md.

use std::collections::HashMap;
use std::net::SocketAddr;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use anyhow::{Context, Result, bail, ensure};
use iroh::endpoint::{Connection, RecvStream, SendStream, presets};
use iroh::protocol::{AcceptError, ProtocolHandler, Router};
use iroh::{Endpoint, EndpointAddr, EndpointId, SecretKey, TransportAddr};
use serde_json::{Value, json};
use tokio::io::{AsyncReadExt, AsyncWriteExt};

mod ffi;
mod group;
mod perms;
mod tunnel;
mod wire;

pub use ffi::{Device, OrbitError, Platform};
pub use tunnel::{Tunnel, TunnelListener};
pub use group::Info;
use perms::Level;

uniffi::setup_scaffolding!();

pub const ALPN: &[u8] = b"orbit/2";
/// How long a pairing code works. Wrong tries don't burn it (128 random bits can't be guessed), so nobody
/// nearby can spoil a code by trying wrong ones.
const PAIR_TTL: Duration = Duration::from_secs(300);
/// Devices not in my group that may be mid-pairing at once, and how long one gets to send its request.
const STRANGERS: usize = 32;
const STRANGER_TIME: Duration = Duration::from_secs(5);
/// How long the owner gets to answer "Add … to your devices?" or "May … ?".
const OWNER_TIME: Duration = Duration::from_secs(60);
/// Files arriving at once, from all devices.
const INCOMING: usize = 8;

/// This device's key: made once, kept in `dir/device.key` (only this user can read it).
pub fn load_key(dir: &Path) -> Result<SecretKey> {
    let path = dir.join("device.key");
    if let Ok(bytes) = std::fs::read(&path) {
        let arr: [u8; 32] = bytes.as_slice().try_into().context("device.key is damaged")?;
        return Ok(SecretKey::from_bytes(&arr));
    }
    let key = SecretKey::generate();
    std::fs::create_dir_all(dir)?;
    write_private(&path, &key.to_bytes(), false)?;
    Ok(key)
}

/// Writes a file only this user can read; `replace` overwrites one that's there.
fn write_private(path: &Path, data: &[u8], replace: bool) -> Result<()> {
    use std::io::Write;
    let mut o = std::fs::OpenOptions::new();
    o.write(true);
    if replace {
        o.create(true).truncate(true);
    } else {
        o.create_new(true);
    }
    #[cfg(unix)]
    std::os::unix::fs::OpenOptionsExt::mode(&mut o, 0o600);
    o.open(path)?.write_all(data)?;
    Ok(())
}

struct Pairing {
    secret: [u8; 16],
    until: Instant,
    /// Given only over a link this device already trusts (the old computer link): no question for the owner.
    trusted: bool,
}

/// Codes alive at once: the one on screen plus a few handed out privately.
const CODES: usize = 4;
/// Tunnels one device may have open into this one (a phone needs one; a reconnect briefly two).
const TUNNELS: usize = 2;
/// How long joining tries to reach the device that showed the code.
const JOIN_WAIT: Duration = Duration::from_secs(20);

struct Inner {
    /// Background work starts here, also when the app calls in from its own threads.
    rt: tokio::runtime::Handle,
    ep: Endpoint,
    /// Reachable from other networks too (see Node::start).
    away: bool,
    id: String,
    me: Mutex<Info>,
    caps: Vec<String>,
    group: group::Group,
    platform: Arc<dyn Platform>,
    pairing: Mutex<Vec<Pairing>>,
    conns: Mutex<HashMap<String, Connection>>,
    /// What each connected device says it can do (from its hello).
    their_caps: Mutex<HashMap<String, Vec<String>>>,
    /// Open tunnels into this device, per device: a few each (a tunnel holds a thread while it lasts).
    tunnels: Arc<Mutex<HashMap<String, usize>>>,
    inbox: PathBuf,
    strangers: AtomicUsize,
    /// Per device: one link being made at a time, one "may it …?" question at a time (a burst asks once).
    locks: Mutex<HashMap<String, Arc<tokio::sync::Mutex<()>>>>,
    /// Calls into the app at once: a busy or broken device can't use up every thread.
    calls: tokio::sync::Semaphore,
    incoming: tokio::sync::Semaphore,
}

pub struct Node {
    inner: Arc<Inner>,
    router: Router,
}

#[derive(Clone)]
struct Handler(Arc<Inner>);

impl std::fmt::Debug for Handler {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str("orbit")
    }
}

impl ProtocolHandler for Handler {
    async fn accept(&self, conn: Connection) -> Result<(), AcceptError> {
        let inner = self.0.clone();
        let id = conn.remote_id().to_string();
        if inner.group.get(&id).is_none() {
            // not one of my devices: it may only pair, in one stream, quickly, and only a few at once
            if inner.strangers.fetch_add(1, Ordering::SeqCst) >= STRANGERS {
                inner.strangers.fetch_sub(1, Ordering::SeqCst);
                conn.close(1u32.into(), b"busy");
                return Ok(());
            }
            let paired = inner.accept_pair(&conn, &id).await;
            inner.strangers.fetch_sub(1, Ordering::SeqCst);
            if paired.is_err() {
                conn.close(2u32.into(), b"not paired");
                return Ok(());
            }
        }
        inner.serve(conn, id).await;
        Ok(())
    }
}

fn hex(b: &[u8]) -> String {
    data_encoding::HEXLOWER.encode(b)
}

fn same(a: &[u8], b: &[u8]) -> bool {
    a.len() == b.len() && a.iter().zip(b).fold(0u8, |acc, (x, y)| acc | (x ^ y)) == 0 // constant time
}

/// An address as kept in the group and pairing codes: "ip:port", or the device's relay ("https://…"), which is
/// how a phone behind a mobile network or home router is reached without looking it up anywhere.
fn transport(a: &str) -> Option<TransportAddr> {
    if a.starts_with("https://") || a.starts_with("http://") {
        return a.parse::<iroh::RelayUrl>().ok().map(TransportAddr::Relay);
    }
    a.parse::<SocketAddr>().ok().map(TransportAddr::Ip)
}

fn refused(e: impl std::fmt::Display) -> Value {
    json!({"ok": false, "error": e.to_string()})
}

fn strings(v: &Value) -> Vec<String> {
    v.as_array().map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect()).unwrap_or_default()
}

impl Inner {
    /// Tells the app the list changed. Its error must not end the link that noticed (nor poison a lock).
    fn changed(&self) {
        let _ = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| self.platform.changed()));
    }

    fn lock_for(&self, key: String) -> Arc<tokio::sync::Mutex<()>> {
        self.locks.lock().unwrap().entry(key).or_default().clone()
    }

    /// Runs `f` with the app, on a thread that may block, a limited number at a time.
    async fn call<T: Send + 'static>(&self, f: impl FnOnce(&dyn Platform) -> T + Send + 'static) -> Result<T> {
        let _turn = self.calls.acquire().await?;
        let p = self.platform.clone();
        Ok(tokio::task::spawn_blocking(move || f(&*p)).await?)
    }

    /// A few of this device's addresses, likeliest to be reachable first (home Wi-Fi, then Tailscale, then the
    /// rest): a laptop's container bridges would otherwise crowd the pairing code.
    fn my_addrs(&self) -> Vec<String> {
        let rank = |a: &SocketAddr| match a.ip() {
            std::net::IpAddr::V4(v) if v.octets()[0] == 192 && v.octets()[1] == 168 => 0,
            std::net::IpAddr::V4(v) if v.octets()[0] == 10 => 1,
            std::net::IpAddr::V4(v) if v.octets()[0] == 100 && (64..128).contains(&v.octets()[1]) => 2,
            std::net::IpAddr::V4(v) if !v.is_private() => 3,
            std::net::IpAddr::V4(_) => 5,
            std::net::IpAddr::V6(_) => 4,
        };
        let addr = self.ep.addr();
        let mut all: Vec<SocketAddr> = addr.ip_addrs().copied().collect();
        all.sort_by_key(rank);
        let relays = addr.relay_urls().take(2).map(|u| u.to_string());
        relays.chain(all.into_iter().take(5).map(|a| a.to_string())).collect()
    }

    fn hello_msg(&self) -> Value {
        json!({"t": "hello", "v": 2, "info": *self.me.lock().unwrap(), "caps": self.caps,
               "addrs": self.my_addrs(), "group": self.group.digest()})
    }

    /// A device said hello (or answered ours): who it is, what it can do, who it knows.
    fn took_hello(self: &Arc<Self>, id: &str, m: &Value) {
        if let Ok(info) = serde_json::from_value::<Info>(m["info"].clone()) {
            self.group.update(id, info, strings(&m["addrs"]));
        }
        self.their_caps.lock().unwrap().insert(id.to_string(), strings(&m["caps"]));
        self.took_group(id, &m["group"]);
        self.changed();
    }

    fn took_group(self: &Arc<Self>, from: &str, g: &Value) {
        let Ok(d) = serde_json::from_value(g.clone()) else { return };
        if self.group.merge(&self.id, d) {
            self.drop_strangers();
            self.changed();
            self.spread(Some(from));
        }
    }

    /// Closes links to devices no longer in my group.
    fn drop_strangers(&self) {
        self.conns.lock().unwrap().retain(|id, c| {
            let keep = self.group.get(id).is_some();
            if !keep {
                c.close(3u32.into(), b"removed");
            }
            keep
        });
    }

    /// Tells every connected device (but `skip`) the group as I know it now; they pass on what's new to them.
    fn spread(self: &Arc<Self>, skip: Option<&str>) {
        let msg = json!({"t": "sync", "group": self.group.digest()});
        for (id, c) in self.conns.lock().unwrap().clone() {
            if Some(id.as_str()) == skip {
                continue;
            }
            let msg = msg.clone();
            self.rt.spawn(async move {
                if let Ok(mut s) = c.open_uni().await {
                    let _ = wire::write(&mut s, &msg).await;
                    let _ = s.finish();
                }
            });
        }
    }

    /// Whether `s` is a live code (used up by this); Ok(true) when it was a trusted one.
    fn check_secret(&self, s: &[u8]) -> Result<bool> {
        let mut p = self.pairing.lock().unwrap();
        p.retain(|c| c.until >= Instant::now());
        ensure!(!p.is_empty(), "this device isn't showing a pairing code (they work for 5 minutes)");
        // every code is compared, so the time taken says nothing about which one nearly matched
        let hits: Vec<bool> = p.iter().map(|c| same(&c.secret, s)).collect();
        let Some(i) = hits.iter().position(|&h| h) else { bail!("wrong pairing code") };
        Ok(p.remove(i).trusted) // one use
    }

    async fn accept_pair(self: &Arc<Self>, conn: &Connection, id: &str) -> Result<()> {
        let (mut send, mut recv, m) = tokio::time::timeout(STRANGER_TIME, async {
            let (send, mut recv) = conn.accept_bi().await?;
            let m = wire::read(&mut recv, wire::MAX_STRANGER).await?;
            anyhow::Ok((send, recv, m))
        })
        .await??;
        let _ = &mut recv;
        let ok = async {
            ensure!(m["t"] == "pair", "not a pairing request");
            let s = data_encoding::HEXLOWER.decode(m["s"].as_str().unwrap_or("").as_bytes()).unwrap_or_default();
            let trusted = self.check_secret(&s)?;
            let info = serde_json::from_value::<Info>(m["info"].clone())?.tidy();
            if !trusted {
                // someone may have photographed the code: the owner says yes to this device by name
                let (n, k) = (info.name.clone(), info.kind.clone());
                let yes = tokio::time::timeout(OWNER_TIME, self.call(move |p| p.confirm(n, k))).await;
                ensure!(matches!(yes, Ok(Ok(true))), "the other device said no");
            }
            Ok(info)
        }
        .await;
        let info = match ok {
            Ok(i) => i,
            Err(e) => {
                let _ = wire::write(&mut send, &refused(&e)).await;
                let _ = send.finish();
                let _ = tokio::time::timeout(Duration::from_secs(1), send.stopped()).await;
                return Err(e);
            }
        };
        self.group.add(id, info);
        // its devices join mine; but a newcomer doesn't get to remove anyone
        if let Ok(mut d) = serde_json::from_value::<group::Digest>(m["group"].clone()) {
            d.removed.clear();
            self.group.merge(&self.id, d);
        }
        let me = self.me.lock().unwrap().clone();
        wire::write(&mut send, &json!({"ok": true, "info": me, "group": self.group.digest()})).await?;
        send.finish()?;
        self.changed();
        self.spread(Some(id));
        Ok(())
    }

    /// Runs one link with a device in my group: answers whatever it asks, until it closes.
    async fn serve(self: Arc<Self>, conn: Connection, id: String) {
        self.conns.lock().unwrap().insert(id.clone(), conn.clone());
        self.changed();
        loop {
            tokio::select! {
                s = conn.accept_bi() => match s {
                    Ok((send, recv)) => { self.rt.spawn(self.clone().on_request(id.clone(), send, recv)); }
                    Err(_) => break,
                },
                s = conn.accept_uni() => match s {
                    Ok(recv) => { self.rt.spawn(self.clone().on_event(id.clone(), recv)); }
                    Err(_) => break,
                },
            }
        }
        {
            let mut conns = self.conns.lock().unwrap();
            if conns.get(&id).is_some_and(|c| c.stable_id() == conn.stable_id()) {
                conns.remove(&id);
            }
        }
        self.changed();
    }

    /// May device `id` use this capability? Asks this device's owner the first time for "ask" ones.
    async fn allowed(&self, id: &str, cap: Option<(&'static str, Level)>) -> Result<()> {
        // checked on every request: a device removed while linked (or linked twice) can't do anything more
        ensure!(self.group.get(id).is_some(), "not allowed");
        let Some((cap, level)) = cap else { bail!("not allowed") };
        if level == Level::Open {
            return Ok(());
        }
        let one = self.lock_for(format!("ask {id}"));
        let _one = one.lock().await;
        let answer = match self.group.get(id).and_then(|m| m.perms.get(cap).copied()) {
            Some(a) => Some(a),
            None => {
                let (i, c) = (id.to_string(), cap.to_string());
                // no answer in time counts as "not now", and asks again next time
                let a = tokio::time::timeout(OWNER_TIME, self.call(move |p| p.ask(i, c))).await.ok().and_then(Result::ok).flatten();
                if a.is_some() {
                    self.group.set_perm(id, cap, a);
                }
                a
            }
        };
        ensure!(answer == Some(true), "not allowed");
        Ok(())
    }

    async fn on_request(self: Arc<Self>, id: String, mut send: SendStream, mut recv: RecvStream) {
        let r: Result<()> = async {
            let m = wire::read(&mut recv, wire::MAX).await?;
            let t = m["t"].as_str().unwrap_or("").to_string();
            ensure!(self.group.get(&id).is_some(), "not one of my devices any more");
            let answer = match t.as_str() {
                "hello" => {
                    self.took_hello(&id, &m);
                    self.hello_msg()
                }
                "ping" => json!({"t": "pong"}),
                "file" => return self.receive_file(&id, &m, send, recv).await,
                // the computer link, only into a device offering computer.use; the app inside still checks the
                // phone's token, the computer's own proof it was paired to control it
                "tunnel" if !self.caps.iter().any(|c| c == "computer.use") => refused("this device has no computer to use"),
                "tunnel" => {
                    let slot = {
                        let mut open = self.tunnels.lock().unwrap();
                        let n = open.entry(id.clone()).or_default();
                        if *n >= TUNNELS {
                            None
                        } else {
                            *n += 1;
                            Some(tunnel::Slot(self.tunnels.clone(), id.clone()))
                        }
                    };
                    let Some(slot) = slot else {
                        wire::write(&mut send, &refused("too many open links from that device")).await?;
                        send.finish()?;
                        return Ok(());
                    };
                    wire::write(&mut send, &json!({"t": "tunnel", "ok": true})).await?;
                    let tunnel = Tunnel::new(self.rt.clone(), send, recv, Some(slot));
                    let from = id.clone();
                    self.call(move |p| p.tunnel(from, tunnel)).await?;
                    return Ok(());
                }
                _ => match self.allowed(&id, perms::request(&t)).await {
                    Ok(()) => {
                        let from = id.clone();
                        let s = self.call(move |p| p.handle(from, m.to_string())).await?;
                        serde_json::from_str(&s).unwrap_or_else(|_| refused("the app gave a broken answer"))
                    }
                    Err(e) => refused(e),
                },
            };
            wire::write(&mut send, &answer).await?;
            send.finish()?;
            Ok(())
        }
        .await;
        if let Err(e) = r {
            tracing::debug!("request from {id}: {e:#}");
        }
    }

    async fn on_event(self: Arc<Self>, id: String, mut recv: RecvStream) {
        let Ok(m) = wire::read(&mut recv, wire::MAX).await else { return };
        let t = m["t"].as_str().unwrap_or("");
        if t == "sync" {
            if self.group.get(&id).is_some() {
                self.took_group(&id, &m["group"]);
            }
            return;
        }
        if self.allowed(&id, perms::event(t)).await.is_ok() {
            let _ = self.call(move |p| p.event(id, m.to_string())).await;
        }
    }

    async fn receive_file(&self, id: &str, m: &Value, mut send: SendStream, mut recv: RecvStream) -> Result<()> {
        let size = m["size"].as_u64().context("no size")?;
        let name = safe_name(m["name"].as_str().unwrap_or(""));
        let turn = self.incoming.try_acquire();
        let ok = self.allowed(id, Some(("files.receive", Level::Open))).await.and_then(|()| {
            ensure!(turn.is_ok(), "busy: too many files arriving at once, try again soon");
            Ok(())
        });
        if let Err(e) = ok {
            wire::write(&mut send, &refused(e)).await?;
            return Ok(send.finish()?);
        }
        // shortcut: no free-space check (needs a per-OS call); a full disk fails the write and drops the part file
        std::fs::create_dir_all(&self.inbox)?;
        let (path, part, f) = claim(&self.inbox, &name)?;
        let transfer = format!("{id}/{name}");
        let got: Result<()> = async {
            let mut f = tokio::fs::File::from_std(f);
            let (mut done, mut told) = (0u64, 0u64);
            let mut buf = vec![0u8; 256 << 10];
            loop {
                // a sender that stalls for a minute has gone
                let Some(n) = tokio::time::timeout(Duration::from_secs(60), recv.read(&mut buf)).await.context("the sender went quiet")?? else { break };
                done += n as u64;
                ensure!(done <= size, "more bytes than announced");
                f.write_all(&buf[..n]).await?;
                if done - told >= 1 << 20 {
                    told = done;
                    self.platform.progress(transfer.clone(), done, size);
                }
            }
            ensure!(done == size, "the file was cut off");
            f.flush().await?;
            Ok(())
        }
        .await;
        if let Err(e) = got {
            let _ = std::fs::remove_file(&part);
            let _ = std::fs::remove_file(&path);
            let _ = wire::write(&mut send, &refused(&e)).await;
            let _ = send.finish();
            return Err(e);
        }
        std::fs::rename(&part, &path)?; // onto its own empty placeholder
        wire::write(&mut send, &json!({"ok": true})).await?;
        send.finish()?;
        self.platform.progress(transfer, size, size);
        let (from, at) = (id.to_string(), path.to_string_lossy().into_owned());
        self.call(move |p| p.file(from, name, at)).await?;
        Ok(())
    }

    /// The open link to a device in my group, or a new one (then we say hello first).
    async fn link(self: &Arc<Self>, id: &str) -> Result<Connection> {
        let open = || self.conns.lock().unwrap().get(id).filter(|c| c.close_reason().is_none()).cloned();
        if let Some(c) = open() {
            return Ok(c);
        }
        let one = self.lock_for(format!("link {id}"));
        let _one = one.lock().await;
        if let Some(c) = open() {
            return Ok(c); // made while we waited
        }
        let m = self.group.get(id).context("that isn't one of my devices")?;
        let key: EndpointId = id.parse().context("that isn't a device id")?;
        let addrs = m.addrs.iter().filter_map(|a| transport(a));
        let conn = self.ep.connect(EndpointAddr::from_parts(key, addrs), ALPN).await?;
        self.conns.lock().unwrap().insert(id.to_string(), conn.clone());
        self.rt.spawn(self.clone().serve(conn.clone(), id.to_string()));
        let answer = self.ask(&conn, &self.hello_msg()).await;
        match answer {
            Ok(a) if a["t"] == "hello" => {
                self.took_hello(id, &a);
                Ok(conn)
            }
            other => {
                conn.close(4u32.into(), b"no hello");
                other?;
                bail!("that device doesn't know this one any more")
            }
        }
    }

    async fn ask(&self, conn: &Connection, m: &Value) -> Result<Value> {
        let (mut send, mut recv) = conn.open_bi().await?;
        wire::write(&mut send, m).await?;
        send.finish()?;
        wire::read(&mut recv, wire::MAX).await
    }
}

/// Only a file's own name: no folders, nothing hidden, nothing Windows, Android or Linux refuse.
fn safe_name(n: &str) -> String {
    let base = n.rsplit(['/', '\\']).next().unwrap_or("");
    let clean: String = base.chars().map(|c| if c.is_control() || "<>:\"|?*".contains(c) { '_' } else { c }).collect();
    let mut clean = clean.trim().trim_start_matches('.').trim_end_matches(['.', ' ']).to_string();
    // names Windows keeps for devices, also with an extension (con.txt)
    let stem = clean.split('.').next().unwrap_or("").to_ascii_uppercase();
    let reserved = ["CON", "PRN", "AUX", "NUL"].contains(&stem.as_str())
        || (stem.len() == 4 && (stem.starts_with("COM") || stem.starts_with("LPT")) && stem.as_bytes()[3].is_ascii_digit());
    if reserved {
        clean.insert(0, '_');
    }
    // at most 180 bytes (file systems allow 255, and " (12).part" is added), cut between letters
    while clean.len() > 180 {
        clean.pop();
    }
    if clean.is_empty() { "file".into() } else { clean }
}

/// `name`, then `name (1)`, `name (2)` …
fn numbered(name: &str, i: u32) -> String {
    if i == 0 {
        return name.to_string();
    }
    match name.rsplit_once('.') {
        Some((s, e)) if !s.is_empty() => format!("{s} ({i}).{e}"),
        _ => format!("{name} ({i})"),
    }
}

/// Claims a free name in `dir`: an empty placeholder under the final name, and the part file being written,
/// both created only if absent, so two files with one name arriving at once never mix.
/// shortcut: part files left by a crash stay in the inbox; sweep old ones at start if they ever pile up.
fn claim(dir: &Path, name: &str) -> Result<(PathBuf, PathBuf, std::fs::File)> {
    let new = |p: &Path| std::fs::OpenOptions::new().write(true).create_new(true).open(p);
    for i in 0..10_000 {
        let path = dir.join(numbered(name, i));
        let part = dir.join(format!("{}.part", numbered(name, i)));
        match new(&path) {
            Ok(_) => {}
            Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => continue,
            Err(e) => return Err(e.into()),
        }
        match new(&part) {
            Ok(f) => return Ok((path, part, f)),
            Err(e) => {
                let _ = std::fs::remove_file(&path);
                if e.kind() != std::io::ErrorKind::AlreadyExists {
                    return Err(e.into());
                }
            }
        }
    }
    bail!("no free name for {name}")
}

impl Node {
    /// Starts this device: its key and group live in `dir`, received files land in `inbox`.
    /// `caps` are the capability names this device offers (core/CAPABILITIES.md).
    /// `away`: also reachable from other networks, which needs iroh's public servers. Without it nothing outside the
    /// home network is ever contacted: no relay, no public directory of addresses, no port opened on the router.
    pub async fn start(dir: &Path, inbox: &Path, me: Info, caps: Vec<String>, away: bool, platform: Arc<dyn Platform>) -> Result<Node> {
        let key = load_key(dir)?;
        let id = key.public().to_string();
        let mdns = iroh_mdns_address_lookup::MdnsAddressLookup::builder()
            .service_name("orbit")
            .discovery_cadence(Duration::from_secs(5)); // the 0.7 s default would keep a phone's Wi-Fi awake
        // a few dozen requests at once per device is plenty; more would only let a broken one use up memory
        let quic = iroh::endpoint::QuicTransportConfig::builder()
            .max_concurrent_bidi_streams(32u32.into())
            .max_concurrent_uni_streams(32u32.into())
            .build();
        let ep = if away {
            Endpoint::builder(presets::N0)
        } else {
            Endpoint::builder(presets::Minimal)
                .relay_mode(iroh::RelayMode::Disabled)
                .portmapper_config(iroh::endpoint::PortmapperConfig::Disabled)
        };
        let ep = ep.secret_key(key).address_lookup(mdns).transport_config(quic).bind().await?;
        let inner = Arc::new(Inner {
            rt: tokio::runtime::Handle::current(),
            ep: ep.clone(),
            away,
            id,
            me: Mutex::new(me),
            caps,
            group: group::Group::load(dir.join("group.json"))?,
            platform,
            pairing: Mutex::new(Vec::new()),
            conns: Mutex::new(HashMap::new()),
            their_caps: Mutex::new(HashMap::new()),
            tunnels: Arc::default(),
            inbox: inbox.to_path_buf(),
            strangers: AtomicUsize::new(0),
            locks: Mutex::new(HashMap::new()),
            calls: tokio::sync::Semaphore::new(16),
            incoming: tokio::sync::Semaphore::new(INCOMING),
        });
        let router = Router::builder(ep).accept(ALPN, Handler(inner.clone())).spawn();
        Ok(Node { inner, router })
    }

    /// The name other devices dial: this device's public key.
    pub fn id(&self) -> String {
        self.inner.id.clone()
    }

    /// Waits until this device is reachable from outside (relay chosen), at most `secs`.
    pub async fn online(&self, secs: u64) -> bool {
        tokio::time::timeout(Duration::from_secs(secs), self.inner.ep.online()).await.is_ok()
    }

    /// A new one-time pairing code, as the link a QR code shows. It works for 5 minutes, once.
    pub fn pair_link(&self) -> String {
        self.code(false)
    }

    /// A one-time code for a device this one already trusts by other means (the old computer link): joining
    /// with it asks nobody. Hand it only over such a link, never show it.
    pub fn trusted_link(&self) -> String {
        self.code(true)
    }

    fn code(&self, trusted: bool) -> String {
        let mut secret = [0u8; 16];
        getrandom::fill(&mut secret).expect("no randomness");
        {
            let mut p = self.inner.pairing.lock().unwrap();
            if !trusted {
                p.retain(|c| c.trusted); // a new code on screen replaces the last one shown
            }
            if p.len() >= CODES {
                // the oldest private one goes; the code on screen stays usable
                let i = p.iter().position(|c| c.trusted).unwrap_or(0);
                p.remove(i);
            }
            p.push(Pairing { secret, until: Instant::now() + PAIR_TTL, trusted });
        }
        let me = self.inner.me.lock().unwrap().clone();
        let mut u = url::Url::parse("orbit://join").unwrap();
        u.query_pairs_mut()
            .append_pair("i", &self.inner.id)
            .append_pair("s", &hex(&secret))
            .append_pair("n", &me.name)
            .append_pair("k", &me.kind)
            .append_pair("a", &self.inner.my_addrs().join(","));
        u.to_string()
    }

    /// Pairs with the device that shows `link`; both groups become one. Returns its id.
    pub async fn join(&self, link: &str) -> Result<String> {
        let inner = &self.inner;
        let u = url::Url::parse(link.trim()).context("that isn't an Orbit pairing code")?;
        ensure!(u.scheme() == "orbit" && u.host_str() == Some("join"), "that isn't an Orbit pairing code");
        let q: HashMap<String, String> = u.query_pairs().into_owned().collect();
        let id = q.get("i").context("the code has no device id")?.clone();
        ensure!(id != inner.id, "that's this device's own code");
        let key: EndpointId = id.parse().context("the code's device id is broken")?;
        let addrs: Vec<String> = q.get("a").map(|a| a.split(',').filter(|s| transport(s).is_some()).map(String::from).collect()).unwrap_or_default();
        let to = EndpointAddr::from_parts(key, addrs.iter().filter_map(|a| transport(a)));
        let conn = match tokio::time::timeout(JOIN_WAIT, inner.ep.connect(to, ALPN)).await {
            Ok(Ok(c)) => c,
            _ if inner.away => bail!("Couldn't reach that device. Is Orbit Link open on it, and “Away from home” on there too?"),
            _ => bail!("That device isn't on this Wi-Fi. For another network, turn on “Away from home” in Settings on both."),
        };
        let me = inner.me.lock().unwrap().clone();
        let a = inner.ask(&conn, &json!({"t": "pair", "s": q.get("s"), "info": me, "group": inner.group.digest()})).await?;
        ensure!(a["ok"] == true, "{}", a["error"].as_str().unwrap_or("the other device said no"));
        let info: Info = serde_json::from_value(a["info"].clone())?;
        inner.group.add(&id, info.clone());
        inner.group.update(&id, info, addrs);
        inner.group.merge(&inner.id, serde_json::from_value(a["group"].clone()).unwrap_or_default());
        inner.conns.lock().unwrap().insert(id.clone(), conn.clone());
        inner.rt.spawn(inner.clone().serve(conn.clone(), id.clone()));
        let hello = inner.ask(&conn, &inner.hello_msg()).await?;
        inner.took_hello(&id, &hello);
        inner.spread(Some(&id));
        Ok(id)
    }

    /// My devices (not this one), with whether each is connected now and what it can do.
    pub fn devices(&self) -> Vec<Device> {
        let conns = self.inner.conns.lock().unwrap();
        let caps = self.inner.their_caps.lock().unwrap();
        self.inner
            .group
            .members()
            .into_iter()
            .map(|(id, m)| Device {
                online: conns.get(&id).is_some_and(|c| c.close_reason().is_none()),
                caps: caps.get(&id).cloned().unwrap_or_default(),
                name: m.info.name,
                kind: m.info.kind,
                os: m.info.os,
                id,
            })
            .collect()
    }

    /// Asks device `id` something (a JSON message with "t") and returns its JSON answer.
    pub async fn request(&self, id: &str, msg: &str) -> Result<String> {
        let m: Value = serde_json::from_str(msg).context("not JSON")?;
        let conn = self.inner.link(id).await?;
        Ok(self.inner.ask(&conn, &m).await?.to_string())
    }

    /// A tunnel to device `id` (a computer offering "computer.use"): what arrives goes to `listener`.
    pub async fn open_tunnel(&self, id: &str, listener: Arc<dyn TunnelListener>) -> Result<Arc<Tunnel>> {
        let conn = self.inner.link(id).await?;
        let (mut send, mut recv) = conn.open_bi().await?;
        wire::write(&mut send, &json!({"t": "tunnel"})).await?;
        let a = wire::read(&mut recv, wire::MAX).await?;
        ensure!(a["ok"] == true, "{}", a["error"].as_str().unwrap_or("refused"));
        let t = Tunnel::new(self.inner.rt.clone(), send, recv, None);
        t.listen(listener);
        Ok(t)
    }

    /// Tells device `id` something; no answer.
    pub async fn event(&self, id: &str, msg: &str) -> Result<()> {
        let m: Value = serde_json::from_str(msg).context("not JSON")?;
        let conn = self.inner.link(id).await?;
        let mut s = conn.open_uni().await?;
        wire::write(&mut s, &m).await?;
        s.finish()?;
        Ok(())
    }

    /// Sends the file at `path` to device `id`; progress is reported under `transfer`.
    pub async fn send_file(&self, id: &str, path: &str, transfer: &str) -> Result<()> {
        let f = tokio::fs::File::open(path).await?;
        let size = f.metadata().await?.len();
        let name = Path::new(path).file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
        self.send(id, f, &name, size, transfer).await
    }

    /// Sends `size` bytes from an open file descriptor, which this takes over and closes (on Android a photo or
    /// a shared file is an open file, not a path).
    #[cfg(unix)]
    pub async fn send_fd(&self, id: &str, fd: i32, name: &str, size: u64, transfer: &str) -> Result<()> {
        use std::os::fd::FromRawFd;
        ensure!(fd >= 0, "no file");
        // SAFETY: the app hands over an open descriptor it no longer uses (ParcelFileDescriptor.detachFd)
        let f = unsafe { std::fs::File::from_raw_fd(fd) };
        self.send(id, tokio::fs::File::from_std(f), name, size, transfer).await
    }

    async fn send(&self, id: &str, f: tokio::fs::File, name: &str, size: u64, transfer: &str) -> Result<()> {
        let inner = &self.inner;
        let mut f = f.take(size); // a file that grows while sent still sends what was announced
        let conn = inner.link(id).await?;
        let (mut send, mut recv) = conn.open_bi().await?;
        wire::write(&mut send, &json!({"t": "file", "name": name, "size": size})).await?;
        let (mut done, mut told) = (0u64, 0u64);
        let mut buf = vec![0u8; 256 << 10];
        loop {
            let n = f.read(&mut buf).await?;
            if n == 0 {
                break;
            }
            send.write_all(&buf[..n]).await?;
            done += n as u64;
            if done - told >= 1 << 20 {
                told = done;
                inner.platform.progress(transfer.to_string(), done, size);
            }
        }
        ensure!(done == size, "the file got shorter while it was sent");
        send.finish()?;
        let a = wire::read(&mut recv, wire::MAX).await?;
        ensure!(a["ok"] == true, "{}", a["error"].as_str().unwrap_or("the other device said no"));
        inner.platform.progress(transfer.to_string(), size, size);
        Ok(())
    }

    /// The phone moved to another network (Wi-Fi to mobile data, …): look for better routes now. Apps call
    /// this from the system's network callback; Android doesn't let apps watch the network list themselves.
    pub async fn network_changed(&self) {
        self.inner.ep.network_change().await
    }

    /// Renames this device; others see it the next time they connect.
    pub fn set_name(&self, name: &str) {
        self.inner.me.lock().unwrap().name = name.chars().take(64).collect();
    }

    /// Removes a device from my group, here and on every member it reaches (now or when they next connect).
    pub fn remove(&self, id: &str) {
        self.inner.group.remove(id);
        self.inner.drop_strangers();
        self.inner.changed();
        self.inner.spread(None);
    }

    /// Sets (Some) or forgets (None: ask again) this device's answer for another device and a capability.
    pub fn set_permission(&self, id: &str, cap: &str, allowed: Option<bool>) {
        self.inner.group.set_perm(id, cap, allowed);
    }

    /// Connects to every device in my group that can be reached, in the background.
    pub fn connect_all(&self) {
        for (id, _) in self.inner.group.members() {
            let inner = self.inner.clone();
            self.inner.rt.spawn(async move {
                let _ = inner.link(&id).await;
            });
        }
    }

    pub async fn stop(&self) {
        let _ = self.router.shutdown().await;
    }
}

#[cfg(test)]
mod tests;
