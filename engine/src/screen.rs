//! This PC's screen on the phone. The phone's viewer speaks RFB (VNC) with a password inside TLS, pinned to Orbit's own
//! certificate, so that is what this serves: pictures of one monitor, changed 64x64 tiles only, and the phone's taps and
//! keys back. One viewer at a time; it stops when the phone closes it.
use crate::{input, zrle, Res};
use serde_json::json;
use std::io::{Read, Write};
use std::net::{TcpListener, TcpStream};
use std::sync::atomic::{AtomicBool, AtomicU32, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};
use windows::Win32::Foundation::{LPARAM, POINT, RECT};
use windows::Win32::Graphics::Gdi::*;
use windows::Win32::UI::Input::KeyboardAndMouse::*;
use windows::Win32::UI::WindowsAndMessaging::*;

pub const PORT: u16 = 47393;
static GEN: AtomicU32 = AtomicU32::new(0); // each start is a new number: older servers and viewers see it and end
static WATCHED: AtomicBool = AtomicBool::new(false);
static NOW: Mutex<Option<serde_json::Value>> = Mutex::new(None);

pub fn list() -> Vec<(String, RECT, bool)> {
    unsafe extern "system" fn add(m: HMONITOR, _: HDC, _: *mut RECT, l: LPARAM) -> windows::core::BOOL {
        let mut i = MONITORINFOEXW::default();
        i.monitorInfo.cbSize = size_of::<MONITORINFOEXW>() as u32;
        if GetMonitorInfoW(m, &mut i as *mut _ as _).as_bool() {
            let n = i.szDevice.iter().position(|c| *c == 0).unwrap_or(32);
            (*(l.0 as *mut Vec<(String, RECT, bool)>)).push((String::from_utf16_lossy(&i.szDevice[..n]), i.monitorInfo.rcMonitor, i.monitorInfo.dwFlags & 1 != 0));
        }
        true.into()
    }
    let mut v = vec![];
    unsafe { let _ = EnumDisplayMonitors(None, None, Some(add), LPARAM(&mut v as *mut _ as isize)); }
    v
}

/// The adapter behind a monitor, e.g. "Virtual Display Driver": how the phone's own extra screen is found.
fn adapter(name: &str) -> String {
    let mut d = DISPLAY_DEVICEW { cb: size_of::<DISPLAY_DEVICEW>() as u32, ..Default::default() };
    let mut i = 0;
    while unsafe { EnumDisplayDevicesW(None, i, &mut d, 0) }.as_bool() {
        let text = |b: &[u16]| String::from_utf16_lossy(&b[..b.iter().position(|c| *c == 0).unwrap_or(b.len())]);
        if text(&d.DeviceName) == name { return text(&d.DeviceString); }
        i += 1;
    }
    String::new()
}

pub fn monitors() -> Res {
    Ok(json!({"monitors": list().into_iter().map(|(n, r, main)| json!({"name": n.trim_start_matches("\\\\.\\"), "enabled": true, "internal": main,
        "mode": format!("{}x{}@60", r.right - r.left, r.bottom - r.top), "x": r.left, "y": r.top, "adapter": adapter(&n)})).collect::<Vec<_>>()}))
}

#[allow(deprecated)] // ring, not aws-lc: it builds everywhere without extra tools
/// {"name": monitor or "" for the main one, "user", "password", "cert", "key" (PEM files)}
pub fn start(m: &serde_json::Value) -> Res {
    let want = m["name"].as_str().unwrap_or("");
    let (name, r, _) = list().into_iter().find(|x| if want.is_empty() { x.2 } else { x.0.ends_with(want) }).ok_or("That screen isn't on")?;
    let read = |k: &str| std::fs::read(m[k].as_str().unwrap_or("")).map_err(|e| e.to_string());
    let certs = rustls_pemfile::certs(&mut &read("cert")?[..]).collect::<Result<Vec<_>, _>>().map_err(|e| e.to_string())?;
    let key = rustls_pemfile::private_key(&mut &read("key")?[..]).map_err(|e| e.to_string())?.ok_or("no key")?;
    let tls = rustls::ServerConfig::builder_with_provider(Arc::new(rustls::crypto::ring::default_provider())).with_safe_default_protocol_versions()
        .map_err(|e| e.to_string())?.with_no_client_auth().with_single_cert(certs, key).map_err(|e| e.to_string())?;
    let me = GEN.fetch_add(1, Ordering::SeqCst) + 1;
    let l = (0..20).find_map(|_| TcpListener::bind(("0.0.0.0", PORT)).map_err(|_| std::thread::sleep(Duration::from_millis(100))).ok()).ok_or("The screen port is busy")?;
    l.set_nonblocking(true).map_err(|e| e.to_string())?;
    let login = (m["user"].as_str().unwrap_or("").to_string(), m["password"].as_str().unwrap_or("").to_string());
    let tls = Arc::new(tls);
    *NOW.lock().unwrap() = Some(json!({"name": name.trim_start_matches("\\\\.\\"), "w": r.right - r.left, "h": r.bottom - r.top}));
    std::thread::spawn(move || {
        let t0 = Instant::now();
        let mut had = false;
        while GEN.load(Ordering::SeqCst) == me {
            match l.accept() {
                Ok((s, _)) if !WATCHED.swap(true, Ordering::SeqCst) => {
                    had = true;
                    let (tls, login, name) = (tls.clone(), login.clone(), name.clone());
                    std::thread::spawn(move || {
                        let _ = s.set_nonblocking(false);
                        let _ = viewer(s, tls, &login, &name, me);
                        WATCHED.store(false, Ordering::SeqCst);
                    });
                }
                Ok(_) => {} // one viewer at a time
                Err(_) => std::thread::sleep(Duration::from_millis(60)),
            }
            if !had && t0.elapsed() > Duration::from_secs(60) { break } // nobody came
        }
        if GEN.compare_exchange(me, me + 1, Ordering::SeqCst, Ordering::SeqCst).is_ok() { *NOW.lock().unwrap() = None; crate::say(json!({"ev": "screen_off"})); }
    });
    status()
}

pub fn stop() -> Res {
    GEN.fetch_add(1, Ordering::SeqCst);
    *NOW.lock().unwrap() = None;
    status()
}

pub fn status() -> Res {
    let n = NOW.lock().unwrap().clone();
    Ok(json!({"on": n.is_some(), "screen": n, "watched": WATCHED.load(Ordering::SeqCst), "port": PORT}))
}

type Tls = rustls::StreamOwned<rustls::ServerConnection, TcpStream>;
type Io<T> = std::io::Result<T>;
fn bad(s: &str) -> std::io::Error { std::io::Error::other(s.to_string()) }

fn viewer(mut s: TcpStream, tls: Arc<rustls::ServerConfig>, login: &(String, String), mon: &str, me: u32) -> Io<()> {
    s.set_nodelay(true)?;
    s.set_read_timeout(Some(Duration::from_secs(10)))?;
    s.write_all(b"RFB 003.008\n")?;
    s.read_exact(&mut [0; 12])?;
    s.write_all(&[1, 19])?; // VeNCrypt only
    let mut b = [0u8; 4];
    s.read_exact(&mut b[..1])?;
    s.write_all(&[0, 2])?;
    s.read_exact(&mut b[..2])?;
    s.write_all(&[0, 1])?;
    s.write_all(&262u32.to_be_bytes())?; // X509Plain: our certificate, then a name and password inside TLS
    s.read_exact(&mut b)?;
    if u32::from_be_bytes(b) != 262 { return Err(bad("other login")); }
    s.write_all(&[1])?;
    let mut c: Tls = rustls::StreamOwned::new(rustls::ServerConnection::new(tls).map_err(|e| bad(&e.to_string()))?, s);
    let mut n = [0u8; 8];
    c.read_exact(&mut n)?;
    let (u, p) = (u32::from_be_bytes(n[..4].try_into().unwrap()) as usize, u32::from_be_bytes(n[4..].try_into().unwrap()) as usize);
    if u > 200 || p > 200 { return Err(bad("long login")); }
    let mut both = vec![0u8; u + p];
    c.read_exact(&mut both)?;
    // compared in full whatever differs, so the time taken says nothing about the password
    let want = [login.0.as_bytes(), login.1.as_bytes()].concat();
    if want.len() != both.len() || login.1.is_empty() || want.iter().zip(&both).fold(0, |a, (x, y)| a | (x ^ y)) != 0 {
        c.write_all(&1u32.to_be_bytes())?;
        c.write_all(&0u32.to_be_bytes())?;
        return c.flush();
    }
    c.write_all(&0u32.to_be_bytes())?;
    c.flush()?;
    c.read_exact(&mut b[..1])?; // shared or not: there is only one
    let area = || list().into_iter().find(|x| x.0 == mon).map(|x| x.1);
    let mut r = area().ok_or(bad("gone"))?;
    let mut grab = Grab::new(r).ok_or(bad("no picture"))?;
    let mut hi = vec![];
    hi.extend((grab.w as u16).to_be_bytes());
    hi.extend((grab.h as u16).to_be_bytes());
    hi.extend([32, 24, 0, 1, 0, 255, 0, 255, 0, 255, 16, 8, 0, 0, 0, 0]);
    let title = b"Orbit Link";
    hi.extend((title.len() as u32).to_be_bytes());
    hi.extend(title);
    c.write_all(&hi)?;
    c.flush()?;
    c.sock.set_read_timeout(Some(Duration::from_millis(15)))?;

    let mut inbox: Vec<u8> = vec![];
    let mut z = flate2::Compress::new(flate2::Compression::new(3), true);
    let mut old: Vec<u32> = vec![];
    let (mut asked, mut whole, mut buttons) = (false, true, 0u8);
    let mut next = Instant::now();
    let mut looked = Instant::now();
    let mut held: Vec<u32> = vec![];
    let done = loop {
        if GEN.load(Ordering::SeqCst) != me { break Ok(()) }
        // what the phone sent
        let mut buf = [0u8; 4096];
        match c.read(&mut buf) {
            Ok(0) => break Ok(()),
            Ok(n) => inbox.extend_from_slice(&buf[..n]),
            Err(e) if matches!(e.kind(), std::io::ErrorKind::WouldBlock | std::io::ErrorKind::TimedOut) => {}
            Err(e) => break Err(e),
        }
        while let Some(&k) = inbox.first() {
            let need = match k {
                0 => 20, 2 => if inbox.len() < 4 { break } else { 4 + 4 * u16::from_be_bytes([inbox[2], inbox[3]]) as usize }, 3 => 10, 4 => 8, 5 => 6,
                6 => if inbox.len() < 8 { break } else { 8 + u32::from_be_bytes(inbox[4..8].try_into().unwrap()).min(1 << 20) as usize },
                _ => return Err(bad("odd message")),
            };
            if inbox.len() < need { break }
            let m: Vec<u8> = inbox.drain(..need).collect();
            match k {
                3 => { asked = true; whole |= m[1] == 0; }
                4 => {
                    let (sym, down) = (u32::from_be_bytes(m[4..8].try_into().unwrap()), m[1] != 0);
                    if down { held.push(sym) } else { held.retain(|h| *h != sym) }
                    key(sym, down);
                }
                5 => { pointer(r, m[1], buttons, u16::from_be_bytes([m[2], m[3]]), u16::from_be_bytes([m[4], m[5]])); buttons = m[1]; }
                _ => {}
            }
        }
        if !asked || Instant::now() < next { continue }
        if looked.elapsed() > Duration::from_secs(1) { // turned, resized or unplugged
            looked = Instant::now();
            match area() {
                None => break Ok(()),
                Some(a) if (a.right - a.left, a.bottom - a.top) != (r.right - r.left, r.bottom - r.top) => {
                    r = a;
                    grab = match Grab::new(r) { Some(g) => g, None => break Ok(()) };
                    old.clear();
                    whole = true;
                    let mut o = vec![0, 0, 0, 1, 0, 0, 0, 0];
                    o.extend((grab.w as u16).to_be_bytes());
                    o.extend((grab.h as u16).to_be_bytes());
                    o.extend((-223i32).to_be_bytes());
                    c.write_all(&o)?;
                    c.flush()?;
                    asked = false;
                    continue;
                }
                Some(a) => { r = a; grab.at = (a.left, a.top); }
            }
        }
        let t = Instant::now();
        let (w, h) = (grab.w, grab.h);
        let px = grab.take();
        if old.len() != px.len() { old = vec![0xff00_0000; px.len()]; whole = true; }
        // bands of changed tiles, joined along a row: fewer headers, better packing
        let mut rects: Vec<(usize, usize, usize, usize)> = vec![];
        for y in (0..h).step_by(64) {
            let th = 64.min(h - y);
            let mut from = None;
            for x in (0..w + 64).step_by(64) {
                let tw = if x < w { 64.min(w - x) } else { 0 };
                let diff = x < w && (whole || (y..y + th).any(|j| px[j * w + x..j * w + x + tw] != old[j * w + x..j * w + x + tw]));
                match (diff, from) {
                    (true, None) => from = Some(x),
                    (false, Some(f)) => { rects.push((f, y, x.min(w) - f, th)); from = None; }
                    _ => {}
                }
            }
        }
        if rects.is_empty() { next = t + Duration::from_millis(33); continue } // nothing moved: the phone waits
        let mut o = vec![0, 0];
        o.extend((rects.len() as u16).to_be_bytes());
        for &(x, y, rw, rh) in &rects {
            let mut raw = vec![];
            for ty in (y..y + rh).step_by(64) {
                for tx in (x..x + rw).step_by(64) { zrle::tile(&px[ty * w + tx..], w, 64.min(x + rw - tx), 64.min(y + rh - ty), &mut raw); }
            }
            let mut packed: Vec<u8> = Vec::with_capacity(raw.len() / 2 + 256);
            let (start_in, mut used) = (z.total_in(), 0);
            loop { // one stream for the whole connection, flushed after each rectangle
                packed.reserve(raw.len() / 2 + 256);
                let _ = z.compress_vec(&raw[used..], &mut packed, flate2::FlushCompress::Sync);
                used = (z.total_in() - start_in) as usize;
                if used >= raw.len() && packed.len() < packed.capacity() { break }
            }
            for v in [x, y, rw, rh] { o.extend((v as u16).to_be_bytes()); }
            o.extend(16u32.to_be_bytes());
            o.extend((packed.len() as u32).to_be_bytes());
            o.extend(packed);
        }
        c.sock.set_write_timeout(Some(Duration::from_secs(15)))?;
        if let Err(e) = c.write_all(&o).and_then(|_| c.flush()) { break Err(e) }
        old.copy_from_slice(px);
        (asked, whole) = (false, false);
        next = t + Duration::from_millis(33).max(t.elapsed() / 2); // up to 30 a second, and never the whole processor
    };
    // a phone that drops off mid-press must not leave a key or button down
    pointer_up(buttons);
    held.into_iter().for_each(|k| key(k, false));
    done
}

struct Grab { w: usize, h: usize, at: (i32, i32), dc: HDC, bmp: HBITMAP, px: *mut u32 }
impl Grab {
    fn new(r: RECT) -> Option<Grab> {
        let (w, h) = (r.right - r.left, r.bottom - r.top);
        if w <= 0 || h <= 0 { return None }
        unsafe {
            let dc = CreateCompatibleDC(None);
            let i = BITMAPINFO { bmiHeader: BITMAPINFOHEADER { biSize: size_of::<BITMAPINFOHEADER>() as u32, biWidth: w, biHeight: -h, biPlanes: 1, biBitCount: 32, ..Default::default() }, ..Default::default() };
            let mut p = std::ptr::null_mut();
            let bmp = CreateDIBSection(Some(dc), &i, DIB_RGB_COLORS, &mut p, None, 0).ok()?;
            SelectObject(dc, bmp.into());
            Some(Grab { w: w as usize, h: h as usize, at: (r.left, r.top), dc, bmp, px: p as _ })
        }
    }

    fn take(&mut self) -> &[u32] {
        unsafe {
            let s = GetDC(None);
            let _ = BitBlt(self.dc, 0, 0, self.w as i32, self.h as i32, Some(s), self.at.0, self.at.1, SRCCOPY | CAPTUREBLT);
            ReleaseDC(None, s);
            let mut c = CURSORINFO { cbSize: size_of::<CURSORINFO>() as u32, ..Default::default() };
            if GetCursorInfo(&mut c).is_ok() && c.flags == CURSOR_SHOWING {
                let mut i = ICONINFO::default();
                if GetIconInfo(c.hCursor.into(), &mut i).is_ok() {
                    let _ = DrawIconEx(self.dc, c.ptScreenPos.x - self.at.0 - i.xHotspot as i32, c.ptScreenPos.y - self.at.1 - i.yHotspot as i32, c.hCursor.into(), 0, 0, 0, None, DI_NORMAL);
                    let _ = DeleteObject(i.hbmMask.into());
                    let _ = DeleteObject(i.hbmColor.into());
                }
            }
            let _ = GdiFlush();
            std::slice::from_raw_parts(self.px, self.w * self.h)
        }
    }
}
impl Drop for Grab {
    fn drop(&mut self) { unsafe { let _ = DeleteDC(self.dc); let _ = DeleteObject(self.bmp.into()); } }
}

fn mouse(flags: MOUSE_EVENT_FLAGS, x: i32, y: i32, data: i32) {
    let i = INPUT { r#type: INPUT_MOUSE, Anonymous: INPUT_0 { mi: MOUSEINPUT { dx: x, dy: y, mouseData: data as u32, dwFlags: flags, ..Default::default() } } };
    unsafe { SendInput(&[i], size_of::<INPUT>() as i32); }
}

const BUTTONS: [(u8, MOUSE_EVENT_FLAGS, MOUSE_EVENT_FLAGS); 3] = [(1, MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP), (2, MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP), (4, MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP)];

fn pointer(r: RECT, now: u8, was: u8, x: u16, y: u16) {
    let (vx, vy, vw, vh) = unsafe { (GetSystemMetrics(SM_XVIRTUALSCREEN), GetSystemMetrics(SM_YVIRTUALSCREEN), GetSystemMetrics(SM_CXVIRTUALSCREEN), GetSystemMetrics(SM_CYVIRTUALSCREEN)) };
    let p = POINT { x: r.left + x as i32, y: r.top + y as i32 };
    let part = |v: i32, n: i32| ((v as i64 * 65536 + n as i64 / 2) / n.max(1) as i64) as i32;
    mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, part(p.x - vx, vw), part(p.y - vy, vh), 0);
    for (b, down, up) in BUTTONS {
        if now & b != 0 && was & b == 0 { mouse(down, 0, 0, 0) }
        if now & b == 0 && was & b != 0 { mouse(up, 0, 0, 0) }
    }
    if now & 8 != 0 && was & 8 == 0 { mouse(MOUSEEVENTF_WHEEL, 0, 0, 120) }
    if now & 16 != 0 && was & 16 == 0 { mouse(MOUSEEVENTF_WHEEL, 0, 0, -120) }
}

fn pointer_up(was: u8) {
    for (b, _, up) in BUTTONS { if was & b != 0 { mouse(up, 0, 0, 0) } }
}

/// X11 key names, as VNC sends them, to Windows ones.
fn key(sym: u32, down: bool) {
    let vk: u16 = match sym {
        0xff08 => 0x08, 0xff09 => 0x09, 0xff0d => 0x0d, 0xff1b => 0x1b, 0xffff => 0x2e, 0xff50 => 0x24, 0xff51 => 0x25, 0xff52 => 0x26, 0xff53 => 0x27, 0xff54 => 0x28,
        0xff55 => 0x21, 0xff56 => 0x22, 0xff57 => 0x23, 0xffe1 | 0xffe2 => 0x10, 0xffe3 | 0xffe4 => 0x11, 0xffe9 | 0xffea => 0x12, 0xffeb | 0xffec => 0x5b,
        0xffbe..=0xffc9 => 0x70 + (sym - 0xffbe) as u16,
        _ => 0,
    };
    let ctrl = unsafe { GetAsyncKeyState(0x11) < 0 || GetAsyncKeyState(0x12) < 0 || GetAsyncKeyState(0x5b) < 0 };
    let ch = if sym >= 0x0100_0000 { char::from_u32(sym - 0x0100_0000) } else if (0x20..0x100).contains(&sym) { char::from_u32(sym) } else { None };
    let send = |vk: u16, scan: u16, f: KEYBD_EVENT_FLAGS| unsafe {
        let up = if down { KEYBD_EVENT_FLAGS(0) } else { KEYEVENTF_KEYUP };
        let i = INPUT { r#type: INPUT_KEYBOARD, Anonymous: INPUT_0 { ki: KEYBDINPUT { wVk: VIRTUAL_KEY(vk), wScan: scan, dwFlags: f | up, ..Default::default() } } };
        SendInput(&[i], size_of::<INPUT>() as i32);
    };
    if vk != 0 { return send(vk, 0, if input::extended(vk) { KEYEVENTF_EXTENDEDKEY } else { KEYBD_EVENT_FLAGS(0) }); }
    let Some(c) = ch else { return };
    if ctrl && c.is_ascii_alphanumeric() { return send(c.to_ascii_uppercase() as u16, 0, KEYBD_EVENT_FLAGS(0)); } // a shortcut, not a letter
    let mut b = [0u16; 2];
    for u in c.encode_utf16(&mut b) { send(0, *u, KEYEVENTF_UNICODE); }
}
