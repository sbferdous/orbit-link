//! Caffeine Mode: the computer stays awake, lid closed included.
//! Windows: a thread holds SetThreadExecutionState (no idle sleep) and the power plan's lid action is set to
//! "do nothing" while on; your own lid setting is saved first and put back when it goes off, or at the next
//! start if the service was stopped while on.
use std::sync::atomic::{AtomicBool, Ordering};

static ON: AtomicBool = AtomicBool::new(false);

pub fn on() -> bool {
    ON.load(Ordering::SeqCst)
}

/// The last two "0x…" values in `powercfg /q` output: the AC and DC setting (labels are translated, numbers aren't).
#[cfg_attr(not(windows), allow(dead_code))]
pub fn ac_dc(out: &str) -> Option<(u32, u32)> {
    let v: Vec<u32> = out.split_whitespace().filter_map(|w| w.strip_prefix("0x")).filter_map(|h| u32::from_str_radix(h, 16).ok()).collect();
    (v.len() >= 2).then(|| (v[v.len() - 2], v[v.len() - 1]))
}

#[cfg(windows)]
mod imp {
    use super::*;
    use serde_json::json;
    use std::os::windows::process::CommandExt;
    use std::sync::Mutex;

    const NO_WINDOW: u32 = 0x0800_0000;
    static KEEPER: Mutex<Option<std::thread::JoinHandle<()>>> = Mutex::new(None);

    fn powercfg(args: &[&str]) -> Option<String> {
        let o = std::process::Command::new("powercfg").args(args).creation_flags(NO_WINDOW).output().ok()?;
        o.status.success().then(|| String::from_utf8_lossy(&o.stdout).into_owned())
    }

    fn lid(ac: u32, dc: u32) -> bool {
        powercfg(&["/setacvalueindex", "SCHEME_CURRENT", "SUB_BUTTONS", "LIDACTION", &ac.to_string()]).is_some()
            && powercfg(&["/setdcvalueindex", "SCHEME_CURRENT", "SUB_BUTTONS", "LIDACTION", &dc.to_string()]).is_some()
            && powercfg(&["/setactive", "SCHEME_CURRENT"]).is_some()
    }

    fn saved() -> std::path::PathBuf {
        std::path::PathBuf::from(std::env::var_os("APPDATA").unwrap_or_default()).join("Orbit Link").join("lid.json")
    }

    /// Put the user's lid setting back if a previous run left it changed.
    pub fn recover() {
        let v: serde_json::Value = std::fs::read(saved()).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or_default();
        if let (Some(ac), Some(dc)) = (v["ac"].as_u64(), v["dc"].as_u64()) {
            if lid(ac as u32, dc as u32) {
                let _ = std::fs::remove_file(saved());
            }
        }
    }

    pub fn set(want: bool) -> bool {
        use windows_sys::Win32::System::Power::{SetThreadExecutionState, ES_CONTINUOUS, ES_SYSTEM_REQUIRED};
        if want == on() {
            return true;
        }
        if want {
            if !saved().exists() {
                // a desktop PC may have no lid setting at all: staying awake still works there
                if let Some((ac, dc)) = powercfg(&["/q", "SCHEME_CURRENT", "SUB_BUTTONS", "LIDACTION"]).as_deref().and_then(ac_dc) {
                    let _ = std::fs::create_dir_all(saved().parent().unwrap());
                    let _ = std::fs::write(saved(), json!({"ac": ac, "dc": dc}).to_string());
                }
            }
            if saved().exists() { lid(0, 0); } // 0 = do nothing
            ON.store(true, Ordering::SeqCst);
            // the request belongs to the thread that made it, so one thread holds it for as long as it's on
            *KEEPER.lock().unwrap() = Some(std::thread::spawn(|| {
                unsafe { SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED) };
                while on() {
                    std::thread::park();
                }
                unsafe { SetThreadExecutionState(ES_CONTINUOUS) };
            }));
            true
        } else {
            ON.store(false, Ordering::SeqCst);
            if let Some(t) = KEEPER.lock().unwrap().take() {
                t.thread().unpark();
                let _ = t.join();
            }
            recover();
            true
        }
    }
}

pub use imp::*;

#[cfg(test)]
mod tests {
    #[test]
    fn parses_powercfg() {
        let out = "Power Setting GUID: 5ca8...  (Lid close action)\n  Possible Setting Index: 000\n  Possible Setting Friendly Name: Do nothing\n    Current AC Power Setting Index: 0x00000001\n    Current DC Power Setting Index: 0x00000001\n";
        assert_eq!(super::ac_dc(out), Some((1, 1)));
        assert_eq!(super::ac_dc("nothing"), None);
    }
}
