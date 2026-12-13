//! What the service tells the windows and tray, and the few things they ask of it.
use std::path::PathBuf;
use std::sync::OnceLock;

pub enum Event {
    Phone(Option<String>), // connected (its name) or gone
    Paired(String),
    Awake(bool),
    Received(PathBuf),
    #[cfg_attr(not(windows), allow(dead_code))]
    Show,
    #[cfg_attr(not(windows), allow(dead_code))]
    Pair,
}

type Sink = Box<dyn Fn(Event) + Send + Sync>;
static SINK: OnceLock<Sink> = OnceLock::new();

/// The UI listens once; without a UI (headless, tests) events go nowhere.
#[cfg_attr(not(feature = "ui"), allow(dead_code))]
pub fn listen(f: impl Fn(Event) + Send + Sync + 'static) {
    let _ = SINK.set(Box::new(f));
}

pub fn emit(e: Event) {
    if let Some(f) = SINK.get() {
        f(e)
    }
}

/// Caffeine Mode from anywhere (phone, tray, window): switch it, then tell everyone.
pub fn set_awake(on: bool) -> bool {
    let ok = crate::awake::set(on);
    emit(Event::Awake(crate::awake::on()));
    ok
}

/// A Windows notification (toast). Needs the Start menu shortcut the installer makes (it carries the app id).
pub fn notify(title: &str, text: &str) {
    #[cfg(windows)]
    {
        use tauri_winrt_notification::Toast;
        let _ = Toast::new("io.github.sbferdous.OrbitLink").title(title).text1(text).show();
    }
    #[cfg(not(windows))]
    let _ = (title, text);
}
