//! This computer on the Rust core (core/), like desktop/corelink.py on Linux: phones reach it by its key from
//! anywhere. A phone's tunnel carries protocol 1 unchanged and is served by `link` like a WebSocket (the token is
//! still checked inside). An already-paired phone moves over by itself: see `hello`.
use std::collections::HashMap;
use std::sync::{Arc, Mutex, OnceLock};
use std::time::{Duration, Instant};

use futures_util::StreamExt;
use orbit_core::{Info, Node, Platform, Tunnel, TunnelListener};
use serde_json::{json, Value};
use tokio::runtime::Handle;
use tokio::sync::mpsc;
use tokio_tungstenite::tungstenite::Message;

use crate::{files, store, Shared};

static NODE: OnceLock<Node> = OnceLock::new();
const LINKED: &str = "core-phones.json"; // core id → the token hash of the phone that proved it holds that token
/// What a device in my group that isn't a paired phone may ask this computer (a tablet that joined via a phone).
const HARMLESS: [&str; 3] = ["ping", "stats", "media"];
/// Open tunnels, by the device they came from: ended when that phone is removed in the window.
static OPEN: Mutex<Vec<(String, Arc<Tunnel>)>> = Mutex::new(Vec::new());
/// When each token last got a private code: one per 5 minutes (they'd otherwise crowd out the code on screen).
static GIVEN: Mutex<Option<HashMap<String, Instant>>> = Mutex::new(None);

/// What this computer offers other devices (core/CAPABILITIES.md).
const CAPS: [&str; 9] = ["computer.use", "stats.read", "media.control", "volume.set", "awake.keep", "files.browse",
    "notes.sync", "process.manage", "look"];

pub async fn start(hub: Shared) {
    let dir = store::config_dir().join("core");
    let kind = if crate::battery()["battery"].as_i64().unwrap_or(-1) >= 0 { "laptop" } else { "computer" };
    let me = Info { name: store::host(), kind: kind.into(), os: std::env::consts::OS.into() };
    let bridge = Arc::new(Bridge { rt: Handle::current(), hub });
    match Node::start(&dir, &dir.join("inbox"), me, CAPS.map(String::from).to_vec(), false, bridge).await {
        Ok(n) => {
            println!("orbit-link-service: core {}…", &n.id()[..16]);
            n.connect_all();
            let _ = NODE.set(n);
            tokio::spawn(sweep());
        }
        Err(e) => eprintln!("orbit-link-service: no core: {e:#}"), // phones still connect the old way
    }
}

/// The pairing QR's second half, `&j=<this computer's core link>`: a phone that can't reach this computer on the
/// network joins through the core with it, then pairs with the QR's code inside a tunnel. Empty without the core.
pub fn qr_part() -> String {
    NODE.get().map(|n| format!("&j={}", escape(&n.pair_link()))).unwrap_or_default()
}

fn escape(s: &str) -> String {
    s.bytes().map(|b| match b {
        b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'.' | b'_' | b'~' => (b as char).to_string(),
        _ => format!("%{b:02X}"),
    }).collect()
}

#[test]
fn a_link_fits_inside_another() {
    assert_eq!(escape("orbit://join?i=ab&a=https://r.x/,1.2.3.4:5 é"),
        "orbit%3A%2F%2Fjoin%3Fi%3Dab%26a%3Dhttps%3A%2F%2Fr.x%2F%2C1.2.3.4%3A5%20%C3%A9");
}

/// What a paired phone's hello gets back when it says it has the core: this computer's id and, if the phone
/// isn't one of its devices yet, a private one-time code to join with (no question: its token proves it).
/// Nothing is recorded here: the id it claims is only believed once a tunnel from that id shows the token (`proved`).
pub fn hello(m: &Value, token: &str) -> Value {
    let cid = m["core"].as_str().unwrap_or("");
    let Some(node) = NODE.get() else { return json!({}) };
    if cid.len() != 64 || !cid.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase()) {
        return json!({});
    }
    let mut out = json!({"core_id": node.id()});
    if !node.devices().iter().any(|d| d.id == cid) {
        let h = store::sha256_hex(token.as_bytes());
        let mut given = GIVEN.lock().unwrap();
        let given = given.get_or_insert_with(HashMap::new);
        given.retain(|_, at| at.elapsed() < Duration::from_secs(300));
        if !given.contains_key(&h) {
            given.insert(h, Instant::now());
            out["core"] = json!(node.trusted_link());
        }
    }
    out
}

/// A tunnel from device `id` said hello with a valid token: that device is the paired phone.
pub fn proved(id: &str, token: &str) {
    let path = store::config_dir().join(LINKED);
    let mut linked = store::read_json(&path, json!({}));
    linked[id] = json!(store::sha256_hex(token.as_bytes()));
    let _ = store::write_json(&path, &linked);
}

/// Phones removed in the window: out of the core group too, and their open tunnels end.
async fn sweep() {
    let devices = store::config_dir().join("devices.json");
    let mut seen = None;
    loop {
        tokio::time::sleep(Duration::from_secs(5)).await;
        let now = std::fs::metadata(&devices).and_then(|m| m.modified()).ok();
        if now == seen {
            continue;
        }
        seen = now;
        let linked = store::read_json(&store::config_dir().join(LINKED), json!({}));
        for id in linked.as_object().map(|o| o.keys().cloned().collect::<Vec<_>>()).unwrap_or_default() {
            if still_paired(&id) == Some(false) {
                OPEN.lock().unwrap().retain(|(from, t)| if *from == id { t.end(); false } else { true });
            }
        }
    }
}

/// A phone that moved over keeps its rights while its pairing lasts; removed in the window, it's removed from the
/// core too. None: not a phone that moved over.
fn still_paired(id: &str) -> Option<bool> {
    let linked = store::read_json(&store::config_dir().join(LINKED), json!({}));
    let h = linked[id].as_str()?;
    let devices = store::read_json(&store::config_dir().join("devices.json"), json!({}));
    if devices.as_object().is_some_and(|d| d.contains_key(h)) {
        return Some(true);
    }
    if let Some(n) = NODE.get() {
        n.remove(id);
    }
    Some(false)
}

fn name_of(id: &str) -> String {
    NODE.get().and_then(|n| n.devices().into_iter().find(|d| d.id == id)).map(|d| d.name).unwrap_or_else(|| "A device".into())
}

struct Bridge {
    rt: Handle,
    hub: Shared,
}

impl Platform for Bridge {
    fn handle(&self, from: String, request: String) -> String {
        let refuse = |e: &str| json!({"ok": false, "error": e}).to_string();
        if still_paired(&from) == Some(false) {
            return refuse("not paired any more");
        }
        let Ok(m) = serde_json::from_str::<Value>(&request) else { return refuse("not JSON") };
        let t = m["t"].as_str().unwrap_or("").to_string();
        if still_paired(&from).is_none() && !HARMLESS.contains(&t.as_str()) {
            return refuse("only a phone paired with this computer may do that"); // shortcut: per-device choices come in step 4
        }
        if matches!(t.as_str(), "lpull" | "subscribe" | "unsubscribe") {
            return refuse("use the computer link for that"); // these answer over the tunnel only
        }
        // called on the core's own thread, never the runtime's: it may wait for the answer
        match self.rt.block_on(crate::dispatch(&t, &m, &self.hub)) {
            Some(r) => r.to_string(),
            None => refuse("not on this computer"),
        }
    }

    fn event(&self, _from: String, _event: String) {} // shortcut: phones' events still come over the tunnel (step 4)

    fn ask(&self, from: String, _capability: String) -> Option<bool> {
        still_paired(&from) // shortcut: no question box on this computer yet; only phones that moved over get in
    }

    fn confirm(&self, _name: String, _kind: String) -> bool {
        false // shortcut: this computer's window shows the old pairing code only; core codes come with its new window
    }

    fn file(&self, from: String, name: String, path: String) {
        if still_paired(&from) == Some(false) {
            let _ = std::fs::remove_file(&path);
            return;
        }
        let folder = files::downloads_dir();
        let _ = std::fs::create_dir_all(&folder);
        let to = files::unique_path(&folder, &files::safe_name(&name));
        if std::fs::rename(&path, &to).is_ok() {
            crate::app::notify(&format!("Received from {}", name_of(&from)), &files::shown(&to));
            crate::app::emit(crate::app::Event::Received(to));
        }
    }

    fn progress(&self, _: String, _: u64, _: u64) {}
    fn changed(&self) {}

    fn tunnel(&self, from: String, tunnel: Arc<Tunnel>) {
        if still_paired(&from) == Some(false) {
            return tunnel.end();
        }
        let (tx, rx) = mpsc::channel(64); // full: the tunnel's reader waits, and so does the phone
        tunnel.listen(Arc::new(Feed(tx)));
        OPEN.lock().unwrap().push((from.clone(), tunnel.clone()));
        let out = tunnel.clone();
        let sink = futures_util::sink::unfold(out, |t, m: Message| async move {
            match m {
                Message::Text(s) => { t.send_text(s.to_string()); }
                Message::Binary(b) => { t.send_bytes(b.to_vec()); }
                Message::Close(_) => t.end(),
                _ => {}
            }
            while t.queued() > 4 << 20 { // a big sender waits, like with a WebSocket's buffer
                tokio::time::sleep(std::time::Duration::from_millis(10)).await;
            }
            Ok::<_, std::convert::Infallible>(t)
        });
        let stream = tokio_stream_from(rx);
        let hub = self.hub.clone();
        println!("orbit-link-service: {} came over the core", name_of(&from));
        self.rt.spawn(async move {
            crate::link(Box::pin(sink), stream, hub, crate::next_conn(), None, Some(from)).await;
            tunnel.end(); // a WebSocket closes when `link` returns; a tunnel has to be told
            OPEN.lock().unwrap().retain(|(_, t)| !Arc::ptr_eq(t, &tunnel));
        });
    }
}

fn tokio_stream_from(rx: mpsc::Receiver<Message>) -> impl futures_util::Stream<Item = Result<Message, ()>> + Unpin {
    Box::pin(futures_util::stream::unfold(rx, |mut rx| async move { rx.recv().await.map(|m| (Ok(m), rx)) }).fuse())
}

/// What arrives in a tunnel, handed to `link` as WebSocket messages.
/// Called on the tunnel's own reader thread, so waiting here is fine.
struct Feed(mpsc::Sender<Message>);

impl TunnelListener for Feed {
    fn text(&self, text: String) {
        let _ = self.0.blocking_send(Message::Text(text.into()));
    }
    fn bytes(&self, data: Vec<u8>) {
        let _ = self.0.blocking_send(Message::Binary(data.into()));
    }
    fn closed(&self, _failed: bool) {
        let _ = self.0.blocking_send(Message::Close(None));
    }
}
