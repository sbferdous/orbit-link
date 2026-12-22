//! On every stream: a 4-byte length, then a JSON header; file bytes, if any, follow it raw.

use std::time::Duration;

use anyhow::{Context, Result, ensure};
use tokio::time::timeout;
use iroh::endpoint::{RecvStream, SendStream};
use serde_json::Value;

/// Biggest header from a device in my group (a long list of texts or photos).
pub const MAX: usize = 16 << 20;
/// Biggest header from a device that isn't (yet): a pairing request.
pub const MAX_STRANGER: usize = 64 << 10;

pub async fn write(s: &mut SendStream, head: &Value) -> Result<()> {
    let body = serde_json::to_vec(head)?;
    let mut b = Vec::with_capacity(4 + body.len());
    b.extend_from_slice(&(body.len() as u32).to_be_bytes());
    b.extend_from_slice(&body);
    s.write_all(&b).await?;
    Ok(())
}

/// The other side may think (or ask its owner) this long before answering, or pause this long mid-message.
const QUIET: Duration = Duration::from_secs(90);

pub async fn read(r: &mut RecvStream, max: usize) -> Result<Value> {
    let mut n = [0u8; 4];
    timeout(QUIET, r.read_exact(&mut n)).await.context("no answer")??;
    let n = u32::from_be_bytes(n) as usize;
    ensure!(n <= max, "message too big");
    // grown as the bytes arrive: announcing a big message costs the sender as much as us
    let mut b = Vec::with_capacity(n.min(64 << 10));
    while b.len() < n {
        let at = b.len();
        b.resize((at + (64 << 10)).min(n), 0);
        timeout(QUIET, r.read_exact(&mut b[at..])).await.context("the message stopped")??;
    }
    Ok(serde_json::from_slice(&b)?)
}
