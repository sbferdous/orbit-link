//! Battery, the power mode slider and sleep.
use crate::Res;
use serde_json::json;
use windows::core::{GUID, s};
use windows::Win32::System::LibraryLoader::{GetProcAddress, LoadLibraryA};
use windows::Win32::System::Power::*;

const MODES: [(&str, GUID); 4] = [
    ("power-saver", GUID::from_u128(0x961cc777_2547_4f9d_8174_7d86181b8a7a)),
    ("balanced", GUID::from_u128(0)),
    ("performance", GUID::from_u128(0xded574b5_45a0_4f42_8737_46345c09c238)),
    ("performance", GUID::from_u128(0x3af9b8d9_7c97_431d_ad78_34a8bfea439f)), // "better performance", an older step
];

/// The older way, whole power plans: for a Windows (or a maker's setup) where the slider does nothing.
const PLANS: [(&str, GUID); 3] = [
    ("power-saver", GUID::from_u128(0xa1841308_3541_4fab_bc81_f71556f20b4a)),
    ("balanced", GUID::from_u128(0x381b4222_f694_41f0_9685_ff5bb260df2e)),
    ("performance", GUID::from_u128(0x8c5e7fda_e8bf_4a96_9a85_a6e23a8c635c)),
];

fn plan() -> Option<&'static str> {
    unsafe {
        let mut p: *mut GUID = std::ptr::null_mut();
        if PowerGetActiveScheme(None, &mut p).0 != 0 || p.is_null() { return None }
        let g = *p;
        let _ = windows::Win32::Foundation::LocalFree(Some(windows::Win32::Foundation::HLOCAL(p as _)));
        PLANS.iter().find(|x| x.1 == g).map(|x| x.0)
    }
}

fn overlay() -> Option<&'static str> {
    let mut g = GUID::zeroed();
    let get: Option<unsafe extern "system" fn(*mut GUID) -> u32> = slider(s!("PowerGetActualOverlayScheme"));
    get.filter(|f| unsafe { f(&mut g) } == 0).and_then(|_| MODES.iter().find(|m| m.1 == g)).map(|m| m.0)
}

/// The slider's own calls. They're in every Windows 10 and 11, but not in the headers.
fn slider<T>(name: windows::core::PCSTR) -> Option<T> {
    unsafe {
        let f = GetProcAddress(LoadLibraryA(s!("powrprof.dll")).ok()?, name)?;
        Some(std::mem::transmute_copy(&f))
    }
}

pub fn state() -> Res {
    let mut p = SYSTEM_POWER_STATUS::default();
    let have = unsafe { GetSystemPowerStatus(&mut p) }.is_ok() && p.BatteryFlag != 255 && p.BatteryFlag & 128 == 0 && p.BatteryLifePercent <= 100;
    let charging = p.BatteryFlag & 8 != 0;
    let battery = have.then(|| json!({"pct": p.BatteryLifePercent,
        "status": if charging { "Charging" } else if p.ACLineStatus == 1 { if p.BatteryLifePercent >= 99 { "Full" } else { "Not charging" } } else { "Discharging" }}));
    let mut b = SYSTEM_BATTERY_STATE::default();
    let watts = unsafe {
        CallNtPowerInformation(SystemBatteryState, None, 0, Some(&mut b as *mut _ as _), size_of::<SYSTEM_BATTERY_STATE>() as u32).is_ok()
            .then(|| (b.Rate as i32).unsigned_abs() as f64 / 1000.0).filter(|w| *w < 500.0).unwrap_or(0.0)
    };
    let left = if p.ACLineStatus != 1 && p.BatteryLifeTime != u32::MAX { p.BatteryLifeTime / 60 }
        else if charging && watts > 0.5 && b.MaxCapacity > b.RemainingCapacity { ((b.MaxCapacity - b.RemainingCapacity) as f64 / 1000.0 / watts * 60.0) as u32 } else { 0 };
    let mode = plan().filter(|p| *p != "balanced").or_else(overlay).or_else(plan); // the slider only counts on the balanced plan
    let modes = if mode.is_some() { vec!["power-saver", "balanced", "performance"] } else { vec![] };
    Ok(json!({"battery": battery, "watts": (watts * 10.0).round() / 10.0, "left": left, "mode": mode.unwrap_or(""), "modes": modes}))
}

pub fn set_mode(mode: &str) -> Res {
    let g = MODES.iter().find(|m| m.0 == mode).ok_or("No such mode")?.1;
    let to = |name: &str| unsafe { PowerSetActiveScheme(None, PLANS.iter().find(|p| p.0 == name).map(|p| &p.1 as *const GUID)).0 };
    if plan().is_some_and(|p| p != "balanced") { to("balanced"); }
    let f: Option<unsafe extern "system" fn(GUID) -> u32> = slider(s!("PowerSetActiveOverlayScheme"));
    if f.is_some_and(|f| unsafe { f(g) } == 0) && overlay() == Some(MODES.iter().find(|m| m.1 == g).unwrap().0) { return Ok(json!({})) }
    match to(mode) { 0 => Ok(json!({})), e => Err(format!("Windows said no ({e})")) }
}

pub fn sleep() -> Res {
    // the answer goes out first, then the PC sleeps
    std::thread::spawn(|| { std::thread::sleep(std::time::Duration::from_millis(400)); unsafe { SetSuspendState(false, false, false) } });
    Ok(json!({}))
}
