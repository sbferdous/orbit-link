//! Orbit Link's engine for Windows. The Python service starts it and writes one JSON request per line; answers and
//! events come back the same way. {"id":1,"do":"volume"} -> {"id":1,"ok":true,...}; events have "ev" and no id.
//! It ends when its input closes, so it never outlives the service.
#![cfg_attr(windows, windows_subsystem = "windows")]
#[cfg(windows)]
mod audio;
#[cfg(windows)]
mod awake;
#[cfg(windows)]
mod bright;
mod input;
#[cfg(windows)]
mod media;
#[cfg(windows)]
mod pen;
#[cfg(windows)]
mod power;
#[cfg(windows)]
mod screen;
#[cfg(windows)]
mod second;
#[cfg(windows)]
mod shell;
#[cfg(windows)]
mod tray;
mod zrle;

#[cfg(not(windows))]
fn main() {
    println!("Orbit Link's engine is for Windows");
}

#[cfg(windows)]
pub fn say(v: serde_json::Value) {
    use std::io::Write;
    let mut o = std::io::stdout().lock();
    let _ = writeln!(o, "{v}");
    let _ = o.flush();
}

#[cfg(windows)]
pub type Res = Result<serde_json::Value, String>;

#[cfg(windows)]
pub trait Why<T> {
    fn why(self) -> Result<T, String>;
}
#[cfg(windows)]
impl<T> Why<T> for windows::core::Result<T> {
    fn why(self) -> Result<T, String> {
        self.map_err(|e| e.message().to_string())
    }
}

#[cfg(windows)]
fn main() {
    use serde_json::{json, Value};
    use std::io::BufRead;
    use std::sync::mpsc;
    use windows::Win32::System::Com::{CoInitializeEx, COINIT_MULTITHREADED};

    if std::env::args().nth(1).as_deref() == Some("--second-screen") {  // run once, as administrator (system.py)
        let r = second::install(&std::env::args().nth(2).unwrap_or_default());
        std::process::exit(match r { Ok(_) => 0, Err(e) => { eprintln!("{e}"); 1 } });
    }
    if std::env::args().nth(1).as_deref() == Some("--second-off") { let _ = second::off(); return }
    if std::env::args().nth(1).as_deref() == Some("--restore") {
        let _ = second::off();
        return awake::recover(); // the uninstaller: put the lid setting back
    }
    awake::recover();
    let _ = second::off(); // left on when the PC or Orbit Link stopped: windows would open where nobody sees them
    // quick things (mouse, pen, volume) keep their order on one thread; slow ones (app list, covers) get another
    let lane = |name: &str| {
        let (tx, rx) = mpsc::channel::<Value>();
        std::thread::Builder::new().name(name.into()).spawn(move || {
            unsafe { let _ = CoInitializeEx(None, COINIT_MULTITHREADED); }
            for m in rx {
                let r = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| answer(&m))).unwrap_or(Err("crashed".into()));
                if let Some(id) = m.get("id") {
                    let mut v = match r { Ok(Value::Object(o)) => Value::Object(o), Ok(_) => json!({}), Err(e) => json!({"ok": false, "msg": e}) };
                    v["id"] = id.clone();
                    if v.get("ok").is_none() { v["ok"] = json!(true); }
                    say(v);
                }
            }
        }).unwrap();
        tx
    };
    let (fast, info, slow) = (lane("fast"), lane("info"), lane("slow"));
    std::thread::spawn(move || {
        for line in std::io::stdin().lock().lines() {
            let Ok(line) = line else { break };
            let Ok(m) = serde_json::from_str::<Value>(&line) else { continue };
            let to = match m["do"].as_str().unwrap_or("") {
                "move" | "scroll" | "button" | "key" | "text" | "pen" | "set_volume" | "set_mic" | "mute" | "set_brightness" => &fast,
                "apps" | "icon" | "art" | "toast" | "monitors" | "second" | "second_on" | "second_off" => &slow,
                _ => &info,
            };
            let _ = to.send(m);
        }
        awake::set(false); // the service is gone: leave nothing changed behind
        std::process::exit(0);
    });
    if std::env::args().any(|a| a == "--tray") { tray::start(); }
    say(json!({"ev": "ready"}));
    tray::pump();
}

#[cfg(windows)]
fn answer(m: &serde_json::Value) -> Res {
    use serde_json::json;
    let int = |k: &str| m[k].as_f64().unwrap_or(0.0) as i32;
    let s = |k: &str| m[k].as_str().unwrap_or("");
    let ok = |b: bool| -> Res { Ok(json!({"ok": b})) };
    match s("do") {
        "move" => ok(input::move_by(int("dx"), int("dy"))),
        "scroll" => ok(input::scroll(int("dy"), int("dx"))),
        "button" => ok(input::button(s("b"), s("a"))),
        "key" => {
            let mods: Vec<String> = m["mods"].as_array().map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect()).unwrap_or_default();
            ok(input::key(s("k"), &mods))
        }
        "text" => ok(input::text(s("s"))),
        "pen" => pen::write(m),
        "sound" => audio::state(),
        "set_volume" => audio::set(false, m["v"].as_f64().unwrap_or(0.0) as f32),
        "set_mic" => audio::set(true, m["v"].as_f64().unwrap_or(0.0) as f32),
        "mute" => audio::mute(m["mic"].as_bool().unwrap_or(false), m["on"].as_bool()),
        "output" => audio::output(s("sink")),
        "brightness" => bright::get(),
        "set_brightness" => bright::set(int("v").clamp(1, 100) as u32),
        "media" => media::now(),
        "media_do" => media::act(s("player"), s("a"), m["ms"].as_i64().unwrap_or(0)),
        "art" => media::art(s("player")),
        "power" => power::state(),
        "power_mode" => power::set_mode(s("mode")),
        "sleep" => power::sleep(),
        "lock" => shell::lock(),
        "locked" => shell::locked(),
        "awake" => ok(awake::set(m["on"].as_bool().unwrap_or(false))),
        "tray" => { tray::cup(m["on"].as_bool().unwrap_or(false)); ok(true) }
        "toast" => shell::toast(s("title"), s("body")),
        "clip" => shell::set_clipboard(s("text")),
        "wallpaper" => shell::wallpaper(),
        "apps" => shell::apps(),
        "icon" => shell::icon(s("app"), int("size").clamp(16, 256)),
        "launch" => shell::launch(s("app")),
        "open" => shell::open(s("path")),
        "monitors" => screen::monitors(),
        "second" => second::state(),
        "second_on" => second::on(m["w"].as_u64().unwrap_or(1920) as u32, m["h"].as_u64().unwrap_or(1080) as u32, m["side"].as_str().unwrap_or("right")),
        "second_off" => second::off(),
        "screen_on" => screen::start(m),
        "screen_off" => screen::stop(),
        "screen" => screen::status(),
        x => Err(format!("unknown: {x}")),
    }
}
