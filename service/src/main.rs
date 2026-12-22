//! Orbit Link's background service in Rust. Speaks protocol v1 (PROTOCOL.md) exactly like desktop/orbitd.py,
//! with the same config files, so either can serve a paired phone. Built for Windows first; on Linux the
//! Python service stays the one users run until this one does everything.
//!
//!   orbit-link-service            run (Windows: with the tray cup and windows)
//!   orbit-link-service --headless run without any UI (tests, servers)
//!   orbit-link-service --ui       Linux: show the Windows UI too (to try it here)
//!   orbit-link-service --restore  put back the lid setting Caffeine Mode changed (the uninstaller runs this)
//!   orbit-link-service --info     {"host", "port", "fp", "name"} as JSON (what the pairing QR needs)
//!   orbit-link-service --pair     make a one-time pairing code and print the orbit:// link for the QR
//!
//! ORBIT_CONFIG and ORBIT_PORT move it aside (tests run next to the real service).
#![cfg_attr(windows, windows_subsystem = "windows")] // no console window; --info/--pair still print to a pipe
mod app;
mod awake;
mod corelink;
mod files;
mod input;
mod store;
#[cfg(feature = "ui")]
mod ui;

use futures_util::{SinkExt, StreamExt};
use serde_json::{json, Value};
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use tokio::io::AsyncReadExt;
use tokio::sync::mpsc;
use tokio_tungstenite::tungstenite::{protocol::WebSocketConfig, Message};

const CHUNK: usize = 256 * 1024;
const MAX_FILE: u64 = 4 << 30;

struct Incoming {
    path: PathBuf,
    file: std::fs::File,
    size: u64,
    got: u64,
    quiet: bool,
    backup: bool, // the phone's photo backup: kept out of the window's "received" list
}

struct Phone {
    conn: u64,
    tx: mpsc::Sender<Message>,
    bin: bool, // takes file chunks as binary frames
}

#[derive(Default)]
struct Hub {
    phone: Option<Phone>,
    incoming: HashMap<String, Incoming>,
    saved: std::collections::VecDeque<String>, // the last files safely on disk: the photo backup asks before counting one
    sys: Option<sysinfo::System>,
}

type Shared = Arc<Mutex<Hub>>;

/// Each phone connection's number: a newer one replaces an older one from the same phone.
fn next_conn() -> u64 {
    static N: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
    N.fetch_add(1, std::sync::atomic::Ordering::Relaxed) + 1
}

pub fn port() -> u16 {
    std::env::var("ORBIT_PORT").ok().and_then(|p| p.parse().ok()).unwrap_or(47391)
}

pub fn lan_ip() -> String {
    let s = std::net::UdpSocket::bind("0.0.0.0:0").and_then(|s| s.connect("10.255.255.255:1").map(|_| s));
    s.and_then(|s| s.local_addr()).map(|a| a.ip().to_string()).unwrap_or_else(|_| "127.0.0.1".into())
}

fn text(v: &Value) -> Message {
    Message::Text(v.to_string().into())
}

fn main() {
    let arg = std::env::args().nth(1).unwrap_or_default();
    let (cert, key, fp) = match store::ensure_cert() {
        Ok(c) => c,
        Err(e) => {
            eprintln!("orbit-link-service: no certificate: {e}");
            std::process::exit(1);
        }
    };
    let info = json!({"host": lan_ip(), "port": port(), "fp": fp, "name": store::host()});
    match arg.as_str() {
        "--info" => return println!("{info}"),
        "--pair" => {
            let code = store::new_pairing_code();
            return println!("orbit://pair?h={}&p={}&f={}&c={}&n={}", info["host"].as_str().unwrap_or(""), port(), fp, code,
                store::host().replace(|c: char| !c.is_ascii_alphanumeric() && c != '-', ""));
        }
        "--version" => return println!("{}", env!("CARGO_PKG_VERSION")),
        "--restore" => return awake::recover(), // the uninstaller: put the lid setting back
        "" | "--headless" | "--ui" => {}
        other => {
            eprintln!("orbit-link-service: unknown option {other}");
            std::process::exit(2);
        }
    }
    if std::net::TcpListener::bind(("0.0.0.0", port())).is_err() {
        // already running (opened again from the Start menu): bring that one's window up instead
        if let Ok(u) = std::net::UdpSocket::bind("127.0.0.1:0") {
            let _ = u.send_to(b"ORBIT-SHOW", ("127.0.0.1", port() + 1));
        }
        eprintln!("orbit-link-service: Orbit Link is already running");
        return;
    }
    awake::recover(); // a lid setting left changed by a crash goes back first
    // one thread is plenty: the work is waiting on the network, and it keeps the service small
    let service = move || {
        let rt = tokio::runtime::Builder::new_current_thread().enable_all().build().expect("no runtime");
        rt.block_on(serve(cert, key, fp));
    };
    #[cfg(feature = "ui")]
    if (cfg!(windows) && arg != "--headless") || arg == "--ui" {
        std::thread::spawn(service);
        ui::run(arg == "--ui"); // windows and the tray live on the main thread
        awake::set(false);
        return;
    }
    service();
}

async fn serve(cert: Vec<u8>, key: Vec<u8>, fp: String) {
    use tokio_rustls::rustls;
    #[allow(deprecated)] // ring: no post-quantum key exchange, but builds anywhere with no C toolchain (Windows CI)
    let _ = rustls::crypto::ring::default_provider().install_default();
    let key = rustls::pki_types::PrivateKeyDer::try_from(key).expect("bad key");
    #[allow(deprecated)]
    let tls = rustls::ServerConfig::builder().with_no_client_auth()
        .with_single_cert(vec![rustls::pki_types::CertificateDer::from(cert)], key).expect("bad certificate");
    let acceptor = tokio_rustls::TlsAcceptor::from(Arc::new(tls));
    let hub: Shared = Arc::default();
    corelink::start(hub.clone()).await;
    let listener = match tokio::net::TcpListener::bind(("0.0.0.0", port())).await {
        Ok(l) => l,
        Err(e) => {
            eprintln!("orbit-link-service: port {} is taken ({e}); is Orbit Link already running?", port());
            std::process::exit(1);
        }
    };
    tokio::spawn(discovery(fp.clone()));
    println!("orbit-link-service {} on {}:{} fp={}…", env!("CARGO_PKG_VERSION"), lan_ip(), port(), &fp[..16]);
    loop {
        let Ok((tcp, _)) = listener.accept().await else { continue };
        let (acceptor, hub, conn) = (acceptor.clone(), hub.clone(), next_conn());
        tokio::spawn(async move {
            let _ = tcp.set_nodelay(true);
            if let Ok(tls) = acceptor.accept(tcp).await {
                let cfg = WebSocketConfig::default().max_message_size(Some(32 << 20)).max_frame_size(Some(32 << 20));
                if let Ok(ws) = tokio_tungstenite::accept_async_with_config(tls, Some(cfg)).await {
                    let (sink, stream) = ws.split();
                    // the phone pings every 30 s: silence for 75 s means it's gone (Wi-Fi dropped, phone asleep)
                    link(sink, stream, hub, conn, Some(std::time::Duration::from_secs(75)), None).await;
                }
            }
        });
    }
}

/// Answers "ORBIT?" broadcasts so the phone finds this computer after its IP changes.
async fn discovery(fp: String) {
    let Ok(sock) = tokio::net::UdpSocket::bind(("0.0.0.0", port() + 1)).await else { return };
    let reply = json!({"orbit": 1, "port": port(), "fp": fp, "host": store::host()}).to_string();
    let mut buf = [0u8; 64];
    while let Ok((n, from)) = sock.recv_from(&mut buf).await {
        if buf[..n].trim_ascii() == b"ORBIT?" {
            let _ = sock.send_to(reply.as_bytes(), from).await;
        } else if &buf[..n] == b"ORBIT-SHOW" && from.ip().is_loopback() {
            app::emit(app::Event::Show); // a second copy was started on this computer
        }
    }
}

/// One phone connection, a WebSocket or a core tunnel: hello or pair first, then everything else. `quiet`: how long
/// silence means the phone is gone (a tunnel's connection notices that itself). `via`: the core device a tunnel
/// came from (proved to be the paired phone once its hello shows the token).
async fn link<K, S, E>(mut sink: K, mut stream: S, hub: Shared, conn: u64, quiet: Option<std::time::Duration>, via: Option<String>)
where
    K: futures_util::Sink<Message> + Unpin + Send + 'static,
    S: futures_util::Stream<Item = Result<Message, E>> + Unpin,
{
    let (tx, mut rx) = mpsc::channel::<Message>(64); // ~16 MB of file chunks at most in flight
    let writer = tokio::spawn(async move {
        while let Some(m) = rx.recv().await {
            if sink.send(m).await.is_err() {
                break;
            }
        }
        let _ = sink.close().await;
    });
    let mut authed = false;
    let mut stats: Option<tokio::task::JoinHandle<()>> = None;
    loop {
        let next = match quiet {
            Some(q) => tokio::time::timeout(q, stream.next()).await.ok().flatten(),
            None => stream.next().await,
        };
        let Some(Ok(msg)) = next else { break };
        let m: Value = match msg {
            Message::Binary(b) => {
                if authed && b.len() > 12 {
                    chunk(&hub, &String::from_utf8_lossy(&b[..12]), &b[12..]);
                }
                continue;
            }
            Message::Text(t) => match serde_json::from_str(&t) {
                Ok(v) => v,
                Err(_) => continue,
            },
            Message::Close(_) => break,
            _ => continue,
        };
        let t = m["t"].as_str().unwrap_or("");
        if !authed {
            match t {
                "hello" => {
                    authed = m["token"].as_str().and_then(store::authorize).is_some();
                    let mut hello = json!({"t": "hello", "ok": authed, "host": store::host(), "bin": true});
                    if let (true, Value::Object(c)) = (authed, corelink::hello(&m, m["token"].as_str().unwrap_or(""))) {
                        hello.as_object_mut().unwrap().extend(c);
                    }
                    let _ = tx.send(text(&hello)).await;
                    if let (true, Some(id)) = (authed, via.as_deref()) {
                        corelink::proved(id, m["token"].as_str().unwrap_or(""));
                    }
                    if !authed {
                        break;
                    }
                    let name = m["token"].as_str().and_then(store::authorize).and_then(|d| d["name"].as_str().map(str::to_owned));
                    app::emit(app::Event::Phone(Some(name.unwrap_or_else(|| "your phone".into()))));
                    let old = hub.lock().unwrap().phone.replace(Phone { conn, tx: tx.clone(), bin: m["bin"].as_bool().unwrap_or(false) });
                    if let Some(old) = old {
                        let _ = old.tx.try_send(Message::Close(None)); // one phone at a time: the newest wins
                    }
                }
                "pair" => {
                    let token = store::pair(m["code"].as_str().unwrap_or(""), m["name"].as_str().unwrap_or("Phone"));
                    let _ = tx.send(text(&json!({"t": "paired", "ok": token.is_some(), "token": token.clone().unwrap_or_default(), "host": store::host()}))).await;
                    if token.is_none() {
                        break;
                    }
                    let name = m["name"].as_str().unwrap_or("Your phone");
                    app::emit(app::Event::Paired(name.into()));
                    app::notify("Phone paired", &format!("{name} is connected to this PC"));
                }
                _ => {}
            }
            continue;
        }
        if t == "subscribe" && stats.is_none() {
            let (hub, tx) = (hub.clone(), tx.clone());
            stats = Some(tokio::spawn(async move {
                loop {
                    let s = stats_now(&hub);
                    if tx.send(text(&s)).await.is_err() {
                        break;
                    }
                    tokio::time::sleep(std::time::Duration::from_secs(2)).await;
                }
            }));
            continue;
        }
        if t == "unsubscribe" {
            // the phone's app went to the background: no stats every 2 s, for both batteries
            if let Some(s) = stats.take() {
                s.abort();
            }
            continue;
        }
        if let Some(mut reply) = dispatch(t, &m, &hub).await {
            if let Some(id) = m.get("id") {
                reply["id"] = id.clone();
            }
            if tx.send(text(&reply)).await.is_err() {
                break;
            }
        }
    }
    if let Some(s) = stats {
        s.abort();
    }
    {
        let mut h = hub.lock().unwrap();
        if h.phone.as_ref().is_some_and(|p| p.conn == conn) {
            h.phone = None;
            app::emit(app::Event::Phone(None));
            for (_, f) in h.incoming.drain() {
                drop(f.file);
                let _ = std::fs::remove_file(files::part(&f.path));
            }
        }
    }
    drop(tx);
    let _ = writer.await;
}

fn chunk(hub: &Shared, fid: &str, data: &[u8]) {
    use std::io::Write;
    let mut h = hub.lock().unwrap();
    let Some(f) = h.incoming.get_mut(fid) else { return };
    f.got += data.len() as u64;
    if f.got > f.size || f.file.write_all(data).is_err() {
        if let Some(f) = h.incoming.remove(fid) {
            drop(f.file);
            let _ = std::fs::remove_file(files::part(&f.path));
        }
    }
}

fn ack(ok: bool, msg: &str) -> Option<Value> {
    Some(json!({"t": "ack", "ok": ok, "msg": msg}))
}

async fn dispatch(t: &str, m: &Value, hub: &Shared) -> Option<Value> {
    let s = |k: &str| m[k].as_str().unwrap_or("");
    let n = |k: &str| m[k].as_f64().unwrap_or(0.0) as i32;
    match t {
        "ping" => Some(json!({"t": "pong"})),
        // answered in order, so a file ended just before is in by now (or was thrown away)
        "file_saved" => Some(json!({"t": "file_saved", "ok": hub.lock().unwrap().saved.contains(&s("fid").chars().take(40).collect())})),
        "move" => { input::move_by(n("dx"), n("dy")); None }
        "scroll" => { input::scroll(n("dy"), n("dx")); None }
        "button" => { input::button(m["b"].as_str().unwrap_or("left"), m["a"].as_str().unwrap_or("click")); None }
        "key" => {
            let mods: Vec<String> = m["mods"].as_array().map(|a| a.iter().filter_map(|v| v.as_str().map(str::to_owned)).collect()).unwrap_or_default();
            ack(input::key(s("k"), &mods), "")
        }
        "text" => ack(input::text(&s("s").chars().take(2000).collect::<String>()), ""),
        "stats" => Some(stats_now(hub)),
        "top" => Some(monitor(hub)),
        "kill" => {
            let pid = m["pid"].as_u64().unwrap_or(0) as usize;
            if pid == std::process::id() as usize {
                return ack(false, "That's Orbit Link itself");
            }
            let mut h = hub.lock().unwrap();
            let sys = h.sys.get_or_insert_with(sysinfo::System::new);
            sys.refresh_processes(sysinfo::ProcessesToUpdate::Some(&[sysinfo::Pid::from(pid)]), true);
            ack(sys.process(sysinfo::Pid::from(pid)).is_some_and(|p| p.kill()), "")
        }
        "notes" | "note_save" | "note_delete" => Some(notes(t, m, hub).await),
        "commands" => Some(json!({"t": "commands", "ok": true, "commands": []})),
        "apps" => Some(json!({"t": "apps", "apps": []})),
        "lfiles" => Some(match files::list_dir(s("path")) {
            Ok(v) => { let mut v = v; v["t"] = json!("lfiles"); v["ok"] = json!(true); v }
            Err(e) => json!({"t": "lfiles", "ok": false, "msg": e.to_string()}),
        }),
        "lpull" => {
            let home = files::real(&store::home()).ok()?;
            let paths: Vec<PathBuf> = m["paths"].as_array().map(|a| a.iter().take(200).filter_map(|p| p.as_str())
                .filter_map(|p| files::real(Path::new(p)).ok()).filter(|p| p.starts_with(&home)).collect()).unwrap_or_default();
            if paths.is_empty() {
                return ack(false, "Nothing to send");
            }
            let count: usize = paths.iter().map(|p| files::walk_files(p, 5000).len()).sum();
            let hub = hub.clone();
            tokio::spawn(async move { // the link keeps answering while the files stream
                for p in paths {
                    for (f, rel) in files::walk_files(&p, 5000) {
                        if send_file(&hub, &f, &rel, true).await.is_err() {
                            return;
                        }
                    }
                }
            });
            Some(json!({"t": "ack", "ok": true, "n": count}))
        }
        "file_begin" => {
            let size = m["size"].as_u64().unwrap_or(0);
            let mut h = hub.lock().unwrap();
            if size > MAX_FILE || h.incoming.len() > 4 {
                return None;
            }
            let backup = m["backup"] == true; // the phone's photo backup: into Pictures, no word about each one
            let to = if backup { files::pictures_dir().to_string_lossy().into_owned() } else { s("to").to_string() };
            let folder = files::save_folder(&to, s("dir")).ok()?;
            let name = files::safe_name(s("name"));
            let same = folder.join(&name);
            // a photo the backup sends again (favourited, say): it replaces itself rather than making "name (1)"
            let path = if backup && std::fs::metadata(&same).is_ok_and(|f| f.is_file() && f.len() == size) { same } else { files::unique_path(&folder, &name) };
            let file = std::fs::File::create(files::part(&path)).ok()?;
            let quiet = backup || !s("dir").is_empty();
            h.incoming.insert(s("fid").chars().take(40).collect(), Incoming { path, file, size, got: 0, quiet, backup });
            None
        }
        "file_chunk" => {
            use base64::Engine;
            let data = base64::engine::general_purpose::STANDARD.decode(s("data")).unwrap_or_default();
            chunk(hub, &s("fid").chars().take(40).collect::<String>(), &data);
            None
        }
        "file_end" => {
            let fid: String = s("fid").chars().take(40).collect();
            let f = hub.lock().unwrap().incoming.remove(&fid)?;
            drop(f.file);
            if std::fs::rename(files::part(&f.path), &f.path).is_ok() {
                let mut h = hub.lock().unwrap();
                h.saved.push_back(fid);
                if h.saved.len() > 500 {
                    h.saved.pop_front();
                }
                drop(h);
                if !f.quiet { // files of a folder: one notification at the end (files_done) instead of hundreds
                    app::notify("Received from phone", &f.path.file_name().unwrap_or_default().to_string_lossy());
                }
                if !f.backup {
                    app::emit(app::Event::Received(f.path));
                }
            }
            None
        }
        "files_done" => {
            app::notify("Received from phone", &format!("{} · {} files", s("name"), m["n"].as_u64().unwrap_or(0)));
            None
        }
        "screen" => Some(json!({"t": "screen", "ok": false, "error": "Screen sharing isn't on this computer yet"})),
        "insomnia" | "awake" if m.get("on").is_some() => {
            let on = m["on"].as_bool().unwrap_or(false);
            ack(app::set_awake(on), if on { "Couldn't keep this PC awake" } else { "" })
        }
        "awake" => Some(json!({"ok": true, "on": awake::on()})),
        "launch" | "run" | "hotspot" | "volume" | "brightness" | "media" | "monitor" =>
            ack(false, "Not on this computer yet"),
        _ if m.get("id").is_some() => ack(false, "Not on this computer yet"), // never leave the phone waiting
        _ => None, // phone events this service doesn't use yet (notifications, media, battery…)
    }
}

/// One file to the phone: begin, chunks (binary when the phone can), end.
async fn send_file(hub: &Shared, path: &Path, rel: &str, quiet: bool) -> Result<(), ()> {
    let (tx, bin) = hub.lock().unwrap().phone.as_ref().map(|p| (p.tx.clone(), p.bin)).ok_or(())?;
    let mut f = tokio::fs::File::open(path).await.map_err(|_| ())?;
    let size = f.metadata().await.map_err(|_| ())?.len();
    let fid = store::random_hex(6);
    let name = path.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    tx.send(text(&json!({"t": "file_begin", "fid": fid, "name": name, "size": size, "dir": rel, "quiet": quiet}))).await.map_err(|_| ())?;
    loop {
        let mut buf = Vec::with_capacity(12 + CHUNK);
        buf.extend_from_slice(fid.as_bytes());
        let got = (&mut f).take(CHUNK as u64).read_to_end(&mut buf).await.map_err(|_| ())?;
        if got == 0 {
            break;
        }
        let msg = if bin {
            Message::Binary(buf.into())
        } else {
            use base64::Engine;
            text(&json!({"t": "file_chunk", "fid": fid, "data": base64::engine::general_purpose::STANDARD.encode(&buf[12..])}))
        };
        tx.send(msg).await.map_err(|_| ())?;
    }
    tx.send(text(&json!({"t": "file_end", "fid": fid}))).await.map_err(|_| ())
}

async fn notes(t: &str, m: &Value, hub: &Shared) -> Value {
    let path = store::config_dir().join("notes.json");
    let mut notes = store::read_json(&path, json!([])).as_array().cloned().unwrap_or_default();
    match t {
        "note_save" => {
            let got = &m["note"];
            let at = notes.iter().position(|x| got.get("id").is_some_and(|id| x["id"] == *id));
            // what a sender leaves out keeps its value: phone apps from before checklists send only id, text, done
            let mut merged = at.map(|i| notes[i].clone()).unwrap_or_else(|| json!({}));
            if let (Some(o), Some(g)) = (merged.as_object_mut(), got.as_object()) {
                o.extend(g.iter().map(|(k, v)| (k.clone(), v.clone())));
            }
            let Some(mut n) = store::clean_note(if got.is_object() { &merged } else { got }, store::now()) else {
                return json!({"ok": false, "msg": "Write something first"});
            };
            match at {
                Some(i) => {
                    if n["remind"] != notes[i]["remind"] {
                        n["reminded"] = json!(false); // a new time rings again
                    }
                    notes[i] = n
                }
                None => notes.insert(0, n),
            }
        }
        "note_delete" => {
            let id = m.get("nid").unwrap_or(&m["id"]).clone();
            notes.retain(|x| x["id"] != id);
        }
        _ => return json!({"ok": true, "notes": notes}),
    }
    let _ = store::write_json(&path, &json!(notes));
    let tx = hub.lock().unwrap().phone.as_ref().map(|p| p.tx.clone());
    if let Some(tx) = tx {
        let _ = tx.send(text(&json!({"t": "notes", "notes": notes, "fresh": ""}))).await;
    }
    json!({"ok": true, "notes": notes})
}

fn stats_now(hub: &Shared) -> Value {
    let mut h = hub.lock().unwrap();
    let sys = h.sys.get_or_insert_with(sysinfo::System::new);
    sys.refresh_cpu_usage();
    sys.refresh_memory();
    let (used, total) = (sys.used_memory() as f64, sys.total_memory() as f64);
    let gb = |b: f64| (b / 1e8).round() / 10.0;
    json!({"t": "stats", "host": store::host(), "model": model(), "wall": "", "cpu": sys.global_cpu_usage().round() as i64,
           "mem": {"used_gb": gb(used), "total_gb": gb(total), "pct": if total > 0.0 { (100.0 * used / total).round() } else { 0.0 }},
           "battery": battery(), "uptime": sysinfo::System::uptime(), "insomnia": awake::on(), "volume": null,
           "locked": false, "brightness": null, "monitors": [], "media": null, "screen": false})
}

/// What the phone's Monitor tab shows (the same shape as orbitd's).
fn monitor(hub: &Shared) -> Value {
    let mut h = hub.lock().unwrap();
    let sys = h.sys.get_or_insert_with(sysinfo::System::new);
    sys.refresh_cpu_usage();
    sys.refresh_memory();
    sys.refresh_processes(sysinfo::ProcessesToUpdate::All, true);
    let cores: Vec<i64> = sys.cpus().iter().map(|c| c.cpu_usage().round() as i64).collect();
    let mut procs: Vec<Value> = sys.processes().values().map(|p| json!({
        "pid": p.pid().as_u32(), "name": p.name().to_string_lossy(), "cpu": (p.cpu_usage() * 10.0).round() / 10.0,
        "mem": p.memory(), "own": true, "state": "S"})).collect();
    procs.sort_by(|a, b| b["cpu"].as_f64().partial_cmp(&a["cpu"].as_f64()).unwrap_or(std::cmp::Ordering::Equal));
    let tasks = procs.len();
    procs.truncate(40);
    let load = sysinfo::System::load_average();
    let disks: Vec<Value> = sysinfo::Disks::new_with_refreshed_list().iter().map(|d| json!({
        "mount": d.mount_point().to_string_lossy(), "used": d.total_space() - d.available_space(), "total": d.total_space()})).collect();
    json!({"t": "monitor", "host": store::host(), "cpu": (sys.global_cpu_usage() * 10.0).round() / 10.0, "cores": cores,
           "load": [format!("{:.2}", load.one), format!("{:.2}", load.five), format!("{:.2}", load.fifteen)],
           "temp": {}, "mem": {"total": sys.total_memory(), "used": sys.used_memory(), "cache": 0,
           "swap_total": sys.total_swap(), "swap_used": sys.used_swap()}, "net": {"rx": 0, "tx": 0},
           "disk": {"read": 0, "write": 0}, "disks": disks, "battery": battery(), "uptime": sysinfo::System::uptime(),
           "tasks": tasks, "procs": procs})
}

fn model() -> String {
    sysinfo::System::name().map(|os| format!("{} ({})", store::host(), os)).unwrap_or_else(store::host)
}

#[cfg(windows)]
fn battery() -> Value {
    use windows_sys::Win32::System::Power::{GetSystemPowerStatus, SYSTEM_POWER_STATUS};
    let mut s: SYSTEM_POWER_STATUS = unsafe { std::mem::zeroed() };
    if unsafe { GetSystemPowerStatus(&mut s) } == 0 || s.BatteryLifePercent == 255 || s.BatteryFlag & 128 != 0 {
        return Value::Null; // no battery (a desktop)
    }
    let status = if s.ACLineStatus == 1 { if s.BatteryLifePercent >= 100 { "Full" } else { "Charging" } } else { "Discharging" };
    json!({"pct": s.BatteryLifePercent, "status": status})
}

#[cfg(not(windows))]
fn battery() -> Value {
    let Ok(rd) = std::fs::read_dir("/sys/class/power_supply") else { return Value::Null };
    for e in rd.flatten() {
        let p = e.path();
        if std::fs::read_to_string(p.join("type")).is_ok_and(|t| t.trim() == "Battery") {
            let cap = std::fs::read_to_string(p.join("capacity")).ok().and_then(|c| c.trim().parse::<u8>().ok());
            let st = std::fs::read_to_string(p.join("status")).unwrap_or_default();
            return cap.map(|c| json!({"pct": c, "status": st.trim()})).unwrap_or(Value::Null);
        }
    }
    Value::Null
}
