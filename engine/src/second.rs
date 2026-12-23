//! The phone as a second monitor. Windows only shows windows on a screen it believes in, so a small signed driver (the
//! open-source Virtual Display Driver) pretends there is one. It's attached to the desktop only while the phone shows it.
use crate::{Res, Why};
use serde_json::json;
use windows::core::{w, HSTRING, PCWSTR};
use windows::Win32::Devices::DeviceAndDriverInstallation::*;
use windows::Win32::Foundation::POINTL;
use windows::Win32::Graphics::Gdi::*;

/// The pretend screen's name (\\.\DISPLAY7) and whether it's part of the desktop now.
fn find() -> Option<(String, bool)> {
    for i in 0.. {
        let mut d = DISPLAY_DEVICEW { cb: size_of::<DISPLAY_DEVICEW>() as u32, ..Default::default() };
        if !unsafe { EnumDisplayDevicesW(None, i, &mut d, 0) }.as_bool() { return None }
        let text = |s: &[u16]| String::from_utf16_lossy(&s[..s.iter().position(|c| *c == 0).unwrap_or(s.len())]);
        if text(&d.DeviceString).contains("Virtual Display Driver") { return Some((text(&d.DeviceName), d.StateFlags.contains(DISPLAY_DEVICE_ATTACHED_TO_DESKTOP))) }
    }
    None
}

fn mode(name: &HSTRING, i: ENUM_DISPLAY_SETTINGS_MODE) -> Option<DEVMODEW> {
    let mut m = DEVMODEW { dmSize: size_of::<DEVMODEW>() as u16, ..Default::default() };
    unsafe { EnumDisplaySettingsW(name, i, &mut m) }.as_bool().then_some(m)
}

pub fn state() -> Res { Ok(match find() { Some((n, on)) => json!({"there": true, "on": on, "name": n.trim_start_matches("\\\\.\\")}), None => json!({"there": false, "on": false}) }) }

/// The size the pretend screen can do that suits a phone of w × h best: its shape first, then how sharp it is.
fn best(modes: &[(u32, u32)], w: u32, h: u32) -> Option<(u32, u32)> {
    let want = w as f32 / h as f32;
    modes.iter().copied().min_by_key(|(a, b)| (((*a as f32 / *b as f32 / want).ln().abs() * 100.0).round() as i64, (*a as i64 - w as i64).abs()))
}

pub fn on(w: u32, h: u32, side: &str) -> Res {
    let (name, _) = find().ok_or("The extra screen isn't set up yet")?;
    let n = HSTRING::from(&name);
    let all: Vec<_> = (0..).map_while(|i| mode(&n, ENUM_DISPLAY_SETTINGS_MODE(i))).collect();
    let (w, h) = best(&all.iter().map(|m| (m.dmPelsWidth, m.dmPelsHeight)).collect::<Vec<_>>(), w.max(1), h.max(1)).ok_or("The extra screen has no sizes")?;
    let main = crate::screen::list().into_iter().find(|x| x.2).map(|x| x.1).unwrap_or_default();
    let mut m = all.into_iter().filter(|m| (m.dmPelsWidth, m.dmPelsHeight) == (w, h)).min_by_key(|m| m.dmDisplayFrequency.abs_diff(60)).unwrap();
    m.Anonymous1.Anonymous2.dmPosition = match side {
        "left" => POINTL { x: -(w as i32), y: 0 }, "top" => POINTL { x: 0, y: -(h as i32) }, "bottom" => POINTL { x: 0, y: main.bottom }, _ => POINTL { x: main.right, y: 0 } };
    m.dmFields |= DM_POSITION | DM_PELSWIDTH | DM_PELSHEIGHT | DM_DISPLAYFREQUENCY;
    set(&n, &m)?;
    for _ in 0..40 {  // Windows takes a moment to make room
        if find().is_some_and(|x| x.1) && crate::screen::list().iter().any(|x| x.0 == name) { break }
        std::thread::sleep(std::time::Duration::from_millis(100));
    }
    state()
}

fn set(n: &HSTRING, m: &DEVMODEW) -> Result<(), String> {
    let r = unsafe { ChangeDisplaySettingsExW(n, Some(m), None, CDS_UPDATEREGISTRY | CDS_NORESET, None) };
    if r != DISP_CHANGE_SUCCESSFUL { return Err(format!("Windows didn't take the extra screen ({})", r.0)) }
    unsafe { ChangeDisplaySettingsExW(PCWSTR::null(), None, None, CDS_TYPE(0), None) };
    Ok(())
}

pub fn off() -> Res {
    if let Some((name, true)) = find() {
        let n = HSTRING::from(name);
        set(&n, &DEVMODEW { dmSize: size_of::<DEVMODEW>() as u16, dmFields: DM_POSITION | DM_PELSWIDTH | DM_PELSHEIGHT, ..Default::default() })?;
    }
    state()
}

/// With administrator rights, once: adds the driver at `inf` and the device it drives. Then the screen waits, switched off.
pub fn install(inf: &str) -> Res {
    let id: Vec<u16> = "Root\\MttVDD\0\0".encode_utf16().collect();
    let path = HSTRING::from(inf);
    unsafe {
        if find().is_none() {
            let (mut class, mut name) = (windows::core::GUID::zeroed(), [0u16; 64]);
            SetupDiGetINFClassW(&path, &mut class, &mut name, None).why()?;
            let set = SetupDiCreateDeviceInfoList(Some(&class), None).why()?;
            let mut dev = SP_DEVINFO_DATA { cbSize: size_of::<SP_DEVINFO_DATA>() as u32, ..Default::default() };
            let made = (|| {
                SetupDiCreateDeviceInfoW(set, PCWSTR(name.as_ptr()), &class, None, None, DICD_GENERATE_ID, Some(&mut dev))?;
                SetupDiSetDeviceRegistryPropertyW(set, &mut dev, SPDRP_HARDWAREID, Some(std::slice::from_raw_parts(id.as_ptr() as *const u8, id.len() * 2)))?;
                SetupDiCallClassInstaller(DIF_REGISTERDEVICE, set, Some(&dev))
            })();
            let _ = SetupDiDestroyDeviceInfoList(set);
            made.why()?;
        }
        UpdateDriverForPlugAndPlayDevicesW(None, w!("Root\\MttVDD"), &path, INSTALLFLAG_FORCE, None).why()?;
    }
    for _ in 0..100 { if find().is_some() { break } std::thread::sleep(std::time::Duration::from_millis(100)); }
    std::thread::sleep(std::time::Duration::from_secs(2));  // it comes up attached
    off()
}

#[cfg(test)]
mod tests {
    #[test]
    fn suits_the_phone() {
        let m = [(1920, 1080), (2400, 1080), (1080, 2400), (1600, 720), (2000, 1200)];
        assert_eq!(super::best(&m, 2400, 1080), Some((2400, 1080)));
        assert_eq!(super::best(&m, 2340, 1080), Some((2400, 1080)));
        assert_eq!(super::best(&m, 1080, 2340), Some((1080, 2400)));
        assert_eq!(super::best(&m, 1280, 800), Some((2000, 1200)));
        assert_eq!(super::best(&[], 1, 1), None);
    }
}
