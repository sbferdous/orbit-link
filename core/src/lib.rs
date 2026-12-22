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
mod wire;

pub use ffi::{Device, OrbitError, Platform};
pub use group::Info;
use perms::Level;

uniffi::setup_scaffolding!();

pub const ALPN: &[u8] = b"orbit/2";
/// How long a pairing code works, and how many wrong tries burn it.
const PAIR_TTL: Duration = Duration::from_secs(300);
const PAIR_TRIES: u32 = 5;
/// Devices not in my group that may be mid-pairing at once.
const STRANGERS: usize = 8;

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
    tries: u32,
}

struct Inner {
    /// Background work starts here, also when the app calls in from its own threads.
    rt: tokio::runtime::Handle,
    ep: Endpoint,
    id: String,
    me: Mutex<Info>,
    caps: Vec<String>,
    group: group::Group,
    platform: Arc<dyn Platform>,
    pairing: Mutex<Option<Pairing>>,
    conns: Mutex<HashMap<String, Connection>>,
    /// What each connected device says it can do (from its hello).
    their_caps: Mutex<HashMap<String, Vec<String>>>,
    inbox: PathBuf,
    strangers: AtomicUsize,
    /// One "may this device …?" question at a time, so a burst of requests asks once.
    asking: tokio::sync::Mutex<()>,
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
            let paired = tokio::time::timeout(Duration::from_secs(10), inner.accept_pair(&conn, &id)).await;
            inner.strangers.fetch_sub(1, Ordering::SeqCst);
            if !matches!(paired, Ok(Ok(()))) {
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

fn refused(e: impl std::fmt::Display) -> Value {
    json!({"ok": false, "error": e.to_string()})
}

fn strings(v: &Value) -> Vec<String> {
    v.as_array().map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect()).unwrap_or_default()
}

impl Inner {
    fn my_addrs(&self) -> Vec<String> {
        self.ep.addr().ip_addrs().map(|a| a.to_string()).collect()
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
        self.platform.changed();
    }

    fn took_group(self: &Arc<Self>, from: &str, g: &Value) {
        let Ok(d) = serde_json::from_value(g.clone()) else { return };
        if self.group.merge(&self.id, d) {
            self.drop_strangers();
            self.platform.changed();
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

    fn check_secret(&self, s: &[u8]) -> Result<()> {
        let mut p = self.pairing.lock().unwrap();
        let Some(cur) = p.as_mut() else { bail!("this device isn't showing a pairing code") };
        if cur.until < Instant::now() {
            *p = None;
            bail!("the pairing code expired");
        }
        if same(&cur.secret, s) {
            *p = None; // one use
            return Ok(());
        }
        cur.tries += 1;
        if cur.tries >= PAIR_TRIES {
            *p = None;
        }
        bail!("wrong pairing code")
    }

    async fn accept_pair(self: &Arc<Self>, conn: &Connection, id: &str) -> Result<()> {
        let (mut send, mut recv) = conn.accept_bi().await?;
        let m = wire::read(&mut recv, wire::MAX_STRANGER).await?;
        let ok = (|| {
            ensure!(m["t"] == "pair", "not a pairing request");
            let s = data_encoding::HEXLOWER.decode(m["s"].as_str().unwrap_or("").as_bytes()).unwrap_or_default();
            self.check_secret(&s)?;
            Ok(serde_json::from_value::<Info>(m["info"].clone())?)
        })();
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
        if let Ok(d) = serde_json::from_value(m["group"].clone()) {
            self.group.merge(&self.id, d);
        }
        let me = self.me.lock().unwrap().clone();
        wire::write(&mut send, &json!({"ok": true, "info": me, "group": self.group.digest()})).await?;
        send.finish()?;
        self.platform.changed();
        self.spread(Some(id));
        Ok(())
    }

    /// Runs one link with a device in my group: answers whatever it asks, until it closes.
    async fn serve(self: Arc<Self>, conn: Connection, id: String) {
        self.conns.lock().unwrap().insert(id.clone(), conn.clone());
        self.platform.changed();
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
        self.platform.changed();
    }

    /// May device `id` use this capability? Asks this device's owner the first time for "ask" ones.
    async fn allowed(&self, id: &str, cap: Option<(&'static str, Level)>) -> Result<()> {
        let Some((cap, level)) = cap else { bail!("not allowed") };
        if level == Level::Open {
            return Ok(());
        }
        let _one = self.asking.lock().await;
        let answer = match self.group.get(id).and_then(|m| m.perms.get(cap).copied()) {
            Some(a) => Some(a),
            None => {
                let (p, i, c) = (self.platform.clone(), id.to_string(), cap.to_string());
                let a = tokio::task::spawn_blocking(move || p.ask(i, c)).await.ok().flatten();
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
            let answer = match t.as_str() {
                "hello" => {
                    self.took_hello(&id, &m);
                    self.hello_msg()
                }
                "ping" => json!({"t": "pong"}),
                "file" => return self.receive_file(&id, &m, send, recv).await,
                _ => match self.allowed(&id, perms::request(&t)).await {
                    Ok(()) => {
                        let (p, from) = (self.platform.clone(), id.clone());
                        let s = tokio::task::spawn_blocking(move || p.handle(from, m.to_string())).await?;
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
            return self.took_group(&id, &m["group"]);
        }
        if self.allowed(&id, perms::event(t)).await.is_ok() {
            let p = self.platform.clone();
            let _ = tokio::task::spawn_blocking(move || p.event(id, m.to_string())).await;
        }
    }

    async fn receive_file(&self, id: &str, m: &Value, mut send: SendStream, mut recv: RecvStream) -> Result<()> {
        let size = m["size"].as_u64().context("no size")?;
        let name = safe_name(m["name"].as_str().unwrap_or(""));
        if let Err(e) = self.allowed(id, Some(("files.receive", Level::Open))).await {
            wire::write(&mut send, &refused(e)).await?;
            return Ok(send.finish()?);
        }
        tokio::fs::create_dir_all(&self.inbox).await?;
        let path = free_path(&self.inbox, &name);
        let mut part = path.clone().into_os_string();
        part.push(".part");
        let part = PathBuf::from(part);
        let transfer = format!("{id}/{name}");
        let got: Result<()> = async {
            let mut f = tokio::fs::File::create(&part).await?;
            let (mut done, mut told) = (0u64, 0u64);
            let mut buf = vec![0u8; 256 << 10];
            while let Some(n) = recv.read(&mut buf).await? {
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
            let _ = tokio::fs::remove_file(&part).await;
            let _ = wire::write(&mut send, &refused(&e)).await;
            let _ = send.finish();
            return Err(e);
        }
        tokio::fs::rename(&part, &path).await?;
        self.platform.progress(transfer, size, size);
        let (p, from, n, at) = (self.platform.clone(), id.to_string(), name, path.to_string_lossy().into_owned());
        tokio::task::spawn_blocking(move || p.file(from, n, at)).await?;
        wire::write(&mut send, &json!({"ok": true})).await?;
        Ok(send.finish()?)
    }

    /// The open link to a device in my group, or a new one (then we say hello first).
    async fn link(self: &Arc<Self>, id: &str) -> Result<Connection> {
        if let Some(c) = self.conns.lock().unwrap().get(id).filter(|c| c.close_reason().is_none()).cloned() {
            return Ok(c);
        }
        let m = self.group.get(id).context("that isn't one of my devices")?;
        let key: EndpointId = id.parse().context("that isn't a device id")?;
        let addrs = m.addrs.iter().filter_map(|a| a.parse::<SocketAddr>().ok()).map(TransportAddr::Ip);
        let conn = self.ep.connect(EndpointAddr::from_parts(key, addrs), ALPN).await?;
        self.conns.lock().unwrap().insert(id.to_string(), conn.clone());
        self.rt.spawn(self.clone().serve(conn.clone(), id.to_string()));
        let answer = self.ask(&conn, &self.hello_msg()).await?;
        ensure!(answer["t"] == "hello", "that device doesn't know this one any more");
        self.took_hello(id, &answer);
        Ok(conn)
    }

    async fn ask(&self, conn: &Connection, m: &Value) -> Result<Value> {
        let (mut send, mut recv) = conn.open_bi().await?;
        wire::write(&mut send, m).await?;
        send.finish()?;
        wire::read(&mut recv, wire::MAX).await
    }
}

/// Only a file's own name: no folders, nothing hidden, nothing a file system refuses.
fn safe_name(n: &str) -> String {
    let base = n.rsplit(['/', '\\']).next().unwrap_or("");
    let clean: String = base.chars().map(|c| if c.is_control() || "<>:\"|?*".contains(c) { '_' } else { c }).collect();
    let clean = clean.trim().trim_start_matches('.').to_string();
    if clean.is_empty() { "file".into() } else { clean.chars().take(200).collect() }
}

/// `dir/name`, or `name (1)`, `name (2)` … when taken.
fn free_path(dir: &Path, name: &str) -> PathBuf {
    let p = dir.join(name);
    if !p.exists() {
        return p;
    }
    let (stem, ext) = match name.rsplit_once('.') {
        Some((s, e)) if !s.is_empty() => (s.to_string(), format!(".{e}")),
        _ => (name.to_string(), String::new()),
    };
    (1..).map(|i| dir.join(format!("{stem} ({i}){ext}"))).find(|p| !p.exists()).unwrap()
}

impl Node {
    /// Starts this device: its key and group live in `dir`, received files land in `inbox`.
    /// `caps` are the capability names this device offers (core/CAPABILITIES.md).
    pub async fn start(dir: &Path, inbox: &Path, me: Info, caps: Vec<String>, platform: Arc<dyn Platform>) -> Result<Node> {
        let key = load_key(dir)?;
        let id = key.public().to_string();
        let mdns = iroh_mdns_address_lookup::MdnsAddressLookup::builder()
            .service_name("orbit")
            .discovery_cadence(Duration::from_secs(5)); // the 0.7 s default would keep a phone's Wi-Fi awake
        let ep = Endpoint::builder(presets::N0).secret_key(key).address_lookup(mdns).bind().await?;
        let inner = Arc::new(Inner {
            rt: tokio::runtime::Handle::current(),
            ep: ep.clone(),
            id,
            me: Mutex::new(me),
            caps,
            group: group::Group::load(dir.join("group.json"))?,
            platform,
            pairing: Mutex::new(None),
            conns: Mutex::new(HashMap::new()),
            their_caps: Mutex::new(HashMap::new()),
            inbox: inbox.to_path_buf(),
            strangers: AtomicUsize::new(0),
            asking: tokio::sync::Mutex::new(()),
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
        let mut secret = [0u8; 16];
        getrandom::fill(&mut secret).expect("no randomness");
        *self.inner.pairing.lock().unwrap() = Some(Pairing { secret, until: Instant::now() + PAIR_TTL, tries: 0 });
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
        let addrs: Vec<SocketAddr> = q.get("a").map(|a| a.split(',').filter_map(|s| s.parse().ok()).collect()).unwrap_or_default();
        let conn = inner.ep.connect(EndpointAddr::from_parts(key, addrs.iter().copied().map(TransportAddr::Ip)), ALPN).await?;
        let me = inner.me.lock().unwrap().clone();
        let a = inner.ask(&conn, &json!({"t": "pair", "s": q.get("s"), "info": me, "group": inner.group.digest()})).await?;
        ensure!(a["ok"] == true, "{}", a["error"].as_str().unwrap_or("the other device said no"));
        let info: Info = serde_json::from_value(a["info"].clone())?;
        inner.group.add(&id, info.clone());
        inner.group.update(&id, info, addrs.iter().map(|a| a.to_string()).collect());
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
        let inner = &self.inner;
        let mut f = tokio::fs::File::open(path).await?;
        let size = f.metadata().await?.len();
        let name = Path::new(path).file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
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
        send.finish()?;
        let a = wire::read(&mut recv, wire::MAX).await?;
        ensure!(a["ok"] == true, "{}", a["error"].as_str().unwrap_or("the other device said no"));
        inner.platform.progress(transfer.to_string(), size, size);
        Ok(())
    }

    /// Removes a device from my group, here and on every member it reaches (now or when they next connect).
    pub fn remove(&self, id: &str) {
        self.inner.group.remove(id);
        self.inner.drop_strangers();
        self.inner.platform.changed();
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
