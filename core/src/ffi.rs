//! What the apps (Kotlin, Swift; desktops use the Rust API directly) see of the core, via UniFFI.
use std::path::Path;
use std::sync::Arc;

use crate::Info;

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

/// One of my devices.
#[derive(Debug, Clone, uniffi::Record)]
pub struct Device {
    pub id: String,
    pub name: String,
    pub kind: String,
    pub os: String,
    pub online: bool,
    /// What it says it can do (empty until it has connected once this run).
    pub caps: Vec<String>,
}

/// What the app does for the core. Called on background threads; handle, event, ask, file and confirm may block
/// (ask and confirm up to a minute, while the owner decides); progress and changed must return at once.
#[uniffi::export(with_foreign)]
pub trait Platform: Send + Sync {
    /// Another device asks something this system does (read texts, move the pointer …): JSON in, JSON answer out.
    fn handle(&self, from: String, request: String) -> String;
    /// Another device tells something (a notification, its battery …).
    fn event(&self, from: String, event: String);
    /// May device `from` use `capability` here? Some(true/false) is remembered; None (no answer) asks again next time.
    fn ask(&self, from: String, capability: String) -> Option<bool>;
    /// Someone scanned this device's pairing code: "Add `name` (`kind`) to your devices?" (true: yes).
    fn confirm(&self, name: String, kind: String) -> bool;
    /// A file arrived from `from`, saved at `path`.
    fn file(&self, from: String, name: String, path: String);
    /// A transfer moved on.
    fn progress(&self, transfer: String, done: u64, total: u64);
    /// Device `from` opened a tunnel to this one (only if it offers "computer.use", and the owner said yes once):
    /// call `tunnel.listen` to take it, `end` to refuse. Must return at once.
    fn tunnel(&self, from: String, tunnel: Arc<crate::Tunnel>);
    /// My devices, or which of them are connected, changed: read `devices()` again.
    fn changed(&self);
}

#[derive(uniffi::Object)]
pub struct OrbitNode(crate::Node);

/// Starts this device's node: key and device list in `dir`, received files in `inbox`. `away`: reachable from other
/// networks too, through iroh's public servers; without it only the home network is used.
#[uniffi::export(async_runtime = "tokio")]
pub async fn start_node(dir: String, inbox: String, me: Info, caps: Vec<String>, away: bool, platform: Arc<dyn Platform>) -> Result<Arc<OrbitNode>, OrbitError> {
    Ok(Arc::new(OrbitNode(crate::Node::start(Path::new(&dir), Path::new(&inbox), me, caps, away, platform).await?)))
}

#[uniffi::export(async_runtime = "tokio")]
impl OrbitNode {
    pub fn id(&self) -> String {
        self.0.id()
    }

    pub async fn online(&self, secs: u64) -> bool {
        self.0.online(secs).await
    }

    pub fn pair_link(&self) -> String {
        self.0.pair_link()
    }

    /// A one-time code for a device already trusted another way (the old computer link): no question asked.
    pub fn trusted_link(&self) -> String {
        self.0.trusted_link()
    }

    pub async fn join(&self, link: String) -> Result<String, OrbitError> {
        Ok(self.0.join(&link).await?)
    }

    pub fn devices(&self) -> Vec<Device> {
        self.0.devices()
    }

    pub async fn request(&self, id: String, msg: String) -> Result<String, OrbitError> {
        Ok(self.0.request(&id, &msg).await?)
    }

    pub async fn open_tunnel(&self, id: String, listener: Arc<dyn crate::TunnelListener>) -> Result<Arc<crate::Tunnel>, OrbitError> {
        Ok(self.0.open_tunnel(&id, listener).await?)
    }

    pub async fn event(&self, id: String, msg: String) -> Result<(), OrbitError> {
        Ok(self.0.event(&id, &msg).await?)
    }

    pub async fn send_file(&self, id: String, path: String, transfer: String) -> Result<(), OrbitError> {
        Ok(self.0.send_file(&id, &path, &transfer).await?)
    }

    pub async fn send_fd(&self, id: String, fd: i32, name: String, size: u64, transfer: String) -> Result<(), OrbitError> {
        #[cfg(unix)]
        return Ok(self.0.send_fd(&id, fd, &name, size, &transfer).await?);
        #[cfg(not(unix))]
        return Err(OrbitError::Failed(format!("no open files here ({id} {fd} {name} {size} {transfer})")));
    }

    pub async fn network_changed(&self) {
        self.0.network_changed().await
    }

    pub fn set_name(&self, name: String) {
        self.0.set_name(&name)
    }

    pub fn remove(&self, id: String) {
        self.0.remove(&id)
    }

    pub fn set_permission(&self, id: String, capability: String, allowed: Option<bool>) {
        self.0.set_permission(&id, &capability, allowed)
    }

    pub fn connect_all(&self) {
        self.0.connect_all()
    }

    pub async fn stop(&self) {
        self.0.stop().await
    }
}
