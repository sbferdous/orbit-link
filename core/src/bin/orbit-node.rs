//! Try the core by hand. `orbit-node DIR` shows a pairing code and waits; `orbit-node DIR join CODE` pairs;
//! `orbit-node DIR send ID FILE` sends a file; `orbit-node DIR ask ID JSON` asks something. Answers every
//! request with {"ok":true,"echo":…} and says yes to every permission. ORBIT_NAME / ORBIT_KIND set who it says it is.
use std::path::PathBuf;
use std::sync::Arc;

struct Cli;
impl orbit_core::Platform for Cli {
    fn handle(&self, from: String, request: String) -> String {
        println!("{} asks {request}", &from[..8]);
        serde_json::json!({"ok": true, "echo": request}).to_string()
    }
    fn event(&self, from: String, event: String) {
        println!("{} says {event}", &from[..8]);
    }
    fn ask(&self, from: String, capability: String) -> Option<bool> {
        println!("{} may use {capability}: yes", &from[..8]);
        Some(true)
    }
    fn confirm(&self, name: String, kind: String) -> bool {
        println!("{name} ({kind}) joins: yes");
        true
    }
    fn file(&self, from: String, name: String, path: String) {
        println!("{} sent {name} → {path}", &from[..8]);
    }
    fn progress(&self, _: String, _: u64, _: u64) {}
    fn changed(&self) {}
    fn tunnel(&self, from: String, tunnel: Arc<orbit_core::Tunnel>) {
        println!("{} opened a tunnel: echoing it", &from[..8]);
        tunnel.clone().listen(Arc::new(Echo(tunnel)));
    }
}

/// A tunnel that sends back whatever comes in.
struct Echo(Arc<orbit_core::Tunnel>);
impl orbit_core::TunnelListener for Echo {
    fn text(&self, text: String) {
        self.0.send_text(text);
    }
    fn bytes(&self, data: Vec<u8>) {
        self.0.send_bytes(data);
    }
    fn closed(&self, _failed: bool) {
        self.0.end();
    }
}

#[tokio::main]
async fn main() -> anyhow::Result<()> {
    let a: Vec<String> = std::env::args().collect();
    let dir = PathBuf::from(a.get(1).cloned().unwrap_or_else(|| ".orbit-node".into()));
    let host = std::fs::read_to_string("/etc/hostname").unwrap_or_default();
    let env = |k: &str, d: &str| std::env::var(k).unwrap_or_else(|_| d.to_string());
    // ORBIT_NAME / ORBIT_KIND let it pretend to be another phone in tests
    let me = orbit_core::Info { name: env("ORBIT_NAME", host.trim()), kind: env("ORBIT_KIND", "laptop"), os: std::env::consts::OS.into() };
    let away = env("ORBIT_AWAY", "") == "1";
    let node = orbit_core::Node::start(&dir, &dir.join("inbox"), me, vec!["files.receive".into()], away, Arc::new(Cli)).await?;
    println!("id {}", node.id());
    match a.get(2).map(String::as_str) {
        None => {
            if away {
                node.online(10).await;
            }
            println!("{}", node.pair_link());
            node.connect_all();
            tokio::signal::ctrl_c().await?;
        }
        Some("join") => println!("paired with {}", node.join(&a[3]).await?),
        Some("send") => node.send_file(&a[3], &a[4], "cli").await?,
        Some("ask") => println!("{}", node.request(&a[3], &a[4]).await?),
        Some("tell") => {
            node.event(&a[3], &a[4]).await?;
            // shortcut: the event is sent but not yet acknowledged, and stopping at once can drop it; a second is plenty here
            tokio::time::sleep(std::time::Duration::from_secs(1)).await;
        }
        Some(x) => anyhow::bail!("unknown command {x}"),
    }
    for d in node.devices() {
        println!("device {} {} ({} {}) online={}", &d.id[..8], d.name, d.kind, d.os, d.online);
    }
    node.stop().await;
    Ok(())
}
