//! What the phone apps (Kotlin, Swift) see of the core, via UniFFI.
use std::path::Path;
use std::sync::Arc;

#[derive(Debug, uniffi::Error)]
#[uniffi(flat_error)]
pub enum OrbitError {
    Failed(String),
}

impl std::fmt::Display for OrbitError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        let OrbitError::Failed(m) = self;
        f.write_str(m)
    }
}

impl From<anyhow::Error> for OrbitError {
    fn from(e: anyhow::Error) -> Self {
        OrbitError::Failed(format!("{e:#}"))
    }
}

#[derive(uniffi::Record)]
pub struct PingResult {
    pub connect_ms: u64,
    pub ms: u64,
    pub direct: bool,
}

#[derive(uniffi::Object)]
pub struct OrbitNode(crate::Node);

/// Starts this device's node; its key lives in `dir`.
#[uniffi::export(async_runtime = "tokio")]
pub async fn start_node(dir: String) -> Result<Arc<OrbitNode>, OrbitError> {
    Ok(Arc::new(OrbitNode(crate::Node::start(Path::new(&dir)).await?)))
}

#[uniffi::export(async_runtime = "tokio")]
impl OrbitNode {
    pub fn id(&self) -> String {
        self.0.id()
    }

    pub async fn online(&self, secs: u64) -> bool {
        self.0.online(secs).await
    }

    pub async fn ping(&self, id: String, count: u32) -> Result<Vec<PingResult>, OrbitError> {
        let r = self.0.ping(&id, count).await?;
        Ok(r.into_iter().map(|p| PingResult { connect_ms: p.connect_ms, ms: p.ms, direct: p.direct }).collect())
    }

    pub async fn stop(&self) {
        self.0.stop().await
    }
}
