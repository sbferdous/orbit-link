//! Try the core by hand: `orbit-node listen DIR`, then on another device `orbit-node ping DIR ID`.
use std::path::PathBuf;

#[tokio::main]
async fn main() -> anyhow::Result<()> {
    let a: Vec<String> = std::env::args().collect();
    let (cmd, dir) = (a.get(1).map(String::as_str), PathBuf::from(a.get(2).cloned().unwrap_or_else(|| ".orbit-node".into())));
    let node = orbit_core::Node::start(&dir).await?;
    match cmd {
        Some("listen") => {
            println!("{}", node.id());
            println!("online: {}", node.online(15).await);
            tokio::signal::ctrl_c().await?;
        }
        Some("ping") => {
            for p in node.ping(a.get(3).map(String::as_str).unwrap_or(""), 5).await? {
                println!("connect {} ms, ping {} ms, {}", p.connect_ms, p.ms, if p.direct { "direct" } else { "relay" });
            }
        }
        _ => eprintln!("usage: orbit-node listen|ping DIR [ID]"),
    }
    node.stop().await;
    Ok(())
}
