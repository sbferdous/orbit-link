//! The phone as a drawing tablet: a pen Windows itself makes up (Windows 10 1809 and later), with pressure, hover and
//! the eraser end, so drawing apps treat it like a real one.
use crate::{Res, Why};
use serde_json::json;
use std::sync::Mutex;
use windows::Win32::Foundation::{HWND, POINT};
use windows::Win32::UI::Controls::*;
use windows::Win32::UI::Input::Pointer::*;
use windows::Win32::UI::WindowsAndMessaging::*;

struct Pen { dev: isize, near: bool, down: bool, at: POINT }
static PEN: Mutex<Option<Pen>> = Mutex::new(None);

pub fn write(m: &serde_json::Value) -> Res {
    let mut lock = PEN.lock().unwrap_or_else(|e| e.into_inner());
    if lock.is_none() {
        let d = unsafe { CreateSyntheticPointerDevice(PT_PEN, 1, POINTER_FEEDBACK_DEFAULT) }.why()?;
        *lock = Some(Pen { dev: d.0 as isize, near: false, down: false, at: POINT::default() });
    }
    let p = lock.as_mut().unwrap();
    let s = m["s"].as_str().unwrap_or("out");
    if s == "out" && !p.near { return Ok(json!({})); }
    let (w, h) = unsafe { (GetSystemMetrics(SM_CXSCREEN), GetSystemMetrics(SM_CYSCREEN)) }; // the main screen
    if s != "out" {
        let part = |k: &str, n: i32| ((m[k].as_f64().unwrap_or(0.0) / 32767.0).clamp(0.0, 1.0) * (n - 1) as f64).round() as i32;
        p.at = POINT { x: part("x", w), y: part("y", h) };
    }
    let down = s == "down";
    let mut f = match (p.down, down, s == "out") {
        (false, true, _) => POINTER_FLAG_DOWN | POINTER_FLAG_INRANGE | POINTER_FLAG_INCONTACT,
        (true, true, _) => POINTER_FLAG_UPDATE | POINTER_FLAG_INRANGE | POINTER_FLAG_INCONTACT,
        (true, false, true) => POINTER_FLAG_UP,
        (true, false, false) => POINTER_FLAG_UP | POINTER_FLAG_INRANGE,
        (false, false, true) => POINTER_FLAG_UPDATE,
        _ => POINTER_FLAG_UPDATE | POINTER_FLAG_INRANGE,
    };
    if !p.near && !down { f = POINTER_FLAG_UPDATE | POINTER_FLAG_INRANGE; }
    let mut flags = PEN_FLAG_NONE;
    if m["r"].as_bool().unwrap_or(m["r"].as_i64() == Some(1)) { flags |= if down { PEN_FLAG_ERASER | PEN_FLAG_INVERTED } else { PEN_FLAG_INVERTED }; }
    if m["b"].as_bool().unwrap_or(m["b"].as_i64() == Some(1)) { flags |= PEN_FLAG_BARREL; }
    let info = POINTER_TYPE_INFO { r#type: PT_PEN, Anonymous: POINTER_TYPE_INFO_0 { penInfo: POINTER_PEN_INFO {
        pointerInfo: POINTER_INFO { pointerType: PT_PEN, pointerId: 0, pointerFlags: f, ptPixelLocation: p.at, hwndTarget: HWND::default(), ..Default::default() },
        penFlags: flags, penMask: PEN_MASK_PRESSURE,
        pressure: if down { (m["p"].as_f64().unwrap_or(0.5) * 1024.0).round().clamp(1.0, 1024.0) as u32 } else { 0 },
        ..Default::default() } } };
    let ok = unsafe { InjectSyntheticPointerInput(HSYNTHETICPOINTERDEVICE(p.dev as _), &[info]) };
    p.down = down;
    p.near = s != "out";
    ok.why().map(|_| json!({}))
}
