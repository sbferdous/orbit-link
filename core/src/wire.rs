//! On every stream: a 4-byte length, then a JSON header; file bytes, if any, follow it raw.

use anyhow::{Result, ensure};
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

pub async fn read(r: &mut RecvStream, max: usize) -> Result<Value> {
    let mut n = [0u8; 4];
    r.read_exact(&mut n).await?;
    let n = u32::from_be_bytes(n) as usize;
    ensure!(n <= max, "message too big");
    let mut b = vec![0; n];
    r.read_exact(&mut b).await?;
    Ok(serde_json::from_slice(&b)?)
}
