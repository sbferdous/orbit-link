//! Orbit core: one device's identity and its links to other devices.
//! Every device is equal: each listens and each dials, by key, not by address.
//! Step 0 (proof): identity + "ping" to measure direct vs relayed links.

use std::path::Path;
use std::time::{Duration, Instant};

use anyhow::{Context, Result};
use iroh::endpoint::{Connection, presets};
use iroh::protocol::{AcceptError, ProtocolHandler, Router};
use iroh::{Endpoint, EndpointId, SecretKey};

pub const ALPN: &[u8] = b"orbit/0";

mod ffi;
uniffi::setup_scaffolding!();

/// This device's key: made once, kept in `dir/device.key` (only this user can read it).
pub fn load_key(dir: &Path) -> Result<SecretKey> {
    let path = dir.join("device.key");
    if let Ok(bytes) = std::fs::read(&path) {
        let arr: [u8; 32] = bytes.as_slice().try_into().context("device.key is damaged")?;
        return Ok(SecretKey::from_bytes(&arr));
    }
    let key = SecretKey::generate();
    std::fs::create_dir_all(dir)?;
    write_private(&path, &key.to_bytes())?;
    Ok(key)
}

fn write_private(path: &Path, data: &[u8]) -> Result<()> {
    use std::io::Write;
    let mut o = std::fs::OpenOptions::new();
    o.write(true).create_new(true);
    #[cfg(unix)]
    std::os::unix::fs::OpenOptionsExt::mode(&mut o, 0o600);
    o.open(path)?.write_all(data)?;
    Ok(())
}

pub struct Node {
    router: Router,
}

#[derive(Debug, Clone)]
pub struct Ping {
    /// Time to set up the link (first ping only, 0 after).
    pub connect_ms: u64,
    /// One round trip.
    pub ms: u64,
    /// True when the link goes straight between the devices, false when through a relay.
    pub direct: bool,
}

impl Node {
    pub async fn start(dir: &Path) -> Result<Node> {
        let ep = Endpoint::builder(presets::N0).secret_key(load_key(dir)?).bind().await?;
        let router = Router::builder(ep).accept(ALPN, Pong).spawn();
        Ok(Node { router })
    }

    /// The name other devices dial: this device's public key.
    pub fn id(&self) -> String {
        self.router.endpoint().id().to_string()
    }

    /// Waits until this device is reachable from outside (relay chosen), at most `secs`.
    pub async fn online(&self, secs: u64) -> bool {
        tokio::time::timeout(Duration::from_secs(secs), self.router.endpoint().online()).await.is_ok()
    }

    /// `count` pings to another device by its id; the link is kept between them, as a real session would.
    pub async fn ping(&self, id: &str, count: u32) -> Result<Vec<Ping>> {
        let id: EndpointId = id.trim().parse().context("that isn't a device id")?;
        let t = Instant::now();
        let conn = self.router.endpoint().connect(id, ALPN).await?;
        let mut connect_ms = t.elapsed().as_millis() as u64;
        let mut out = vec![];
        for _ in 0..count {
            let t = Instant::now();
            let (mut send, mut recv) = conn.open_bi().await?;
            send.write_all(b"ping").await?;
            send.finish()?;
            let back = recv.read_to_end(64).await?;
            anyhow::ensure!(back == b"pong", "unexpected answer");
            let direct = conn.paths().iter().any(|p| p.is_selected() && p.is_ip());
            out.push(Ping { connect_ms, ms: t.elapsed().as_millis() as u64, direct });
            connect_ms = 0;
            tokio::time::sleep(Duration::from_millis(500)).await;
        }
        conn.close(0u32.into(), b"bye");
        Ok(out)
    }

    pub async fn stop(&self) {
        let _ = self.router.shutdown().await;
    }
}

#[derive(Debug, Clone)]
struct Pong;

impl ProtocolHandler for Pong {
    async fn accept(&self, conn: Connection) -> Result<(), AcceptError> {
        while let Ok((mut send, mut recv)) = conn.accept_bi().await {
            let msg = recv.read_to_end(64).await.map_err(AcceptError::from_err)?;
            if msg == b"ping" {
                send.write_all(b"pong").await.map_err(AcceptError::from_err)?;
            }
            send.finish().map_err(AcceptError::from_err)?;
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn key_is_kept() {
        let d = std::env::temp_dir().join(format!("orbit-core-key-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        let a = load_key(&d).unwrap();
        let b = load_key(&d).unwrap();
        assert_eq!(a.to_bytes(), b.to_bytes());
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let mode = std::fs::metadata(d.join("device.key")).unwrap().permissions().mode();
            assert_eq!(mode & 0o777, 0o600);
        }
        std::fs::remove_dir_all(&d).unwrap();
    }

    #[tokio::test(flavor = "multi_thread")]
    async fn two_devices_ping_by_key() {
        let base = std::env::temp_dir().join(format!("orbit-core-ping-{}", std::process::id()));
        let a = Node::start(&base.join("a")).await.unwrap();
        let b = Node::start(&base.join("b")).await.unwrap();
        let r = a.ping(&b.id(), 2).await.unwrap();
        assert_eq!(r.len(), 2);
        a.stop().await;
        b.stop().await;
        std::fs::remove_dir_all(&base).unwrap();
    }
}
