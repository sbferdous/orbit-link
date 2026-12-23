//! OrbitLink.exe: the app's own name and icon in the taskbar and Task Manager, around the Python it carries.
//!   OrbitLink.exe             the window (and the background service, if it isn't running)
//!   OrbitLink.exe --service   the background service; started again if it stops by itself
//!   OrbitLink.exe -I x.py …   what the app itself uses to start its parts (sys.executable)
#![cfg_attr(windows, windows_subsystem = "windows")]

#[cfg(not(windows))]
fn main() {}

#[cfg(windows)]
fn main() {
    use std::os::windows::process::CommandExt;
    use std::path::Path;
    use windows::core::{s, w, HSTRING, PCWSTR};
    use windows::Win32::Foundation::{GetLastError, ERROR_ALREADY_EXISTS};
    use windows::Win32::System::LibraryLoader::{GetProcAddress, LoadLibraryW};
    use windows::Win32::System::Threading::CreateMutexW;
    use windows::Win32::UI::WindowsAndMessaging::{MessageBoxW, MB_ICONERROR};

    let exe = std::env::current_exe().unwrap();
    let bin = exe.parent().unwrap().to_path_buf();
    let code = bin.parent().unwrap().join("desktop");
    let mut args: Vec<String> = std::env::args().skip(1).collect();
    // one service per person; the mutex goes with the process, however it ends
    let mutex = || unsafe { let m = CreateMutexW(None, false, w!("Local\\OrbitLinkService")); (m, GetLastError() == ERROR_ALREADY_EXISTS) };
    let run = |a: &[&str]| std::process::Command::new(&exe).args(a).creation_flags(0x0800_0008).spawn(); // no console, detached
    match args.first().map(String::as_str) {
        Some("--service") => {
            let (_held, taken) = mutex();
            if taken { return }
            let py = code.join("orbitd.py");
            // what the service prints, for when something doesn't work: %APPDATA%\Orbit Link\service.log, a megabyte at most
            let dir = std::env::var_os("ORBIT_CONFIG").map(std::path::PathBuf::from).or_else(|| std::env::var_os("APPDATA").map(|a| Path::new(&a).join("Orbit Link"))).unwrap_or_default();
            let _ = std::fs::create_dir_all(&dir);
            let log = dir.join("service.log");
            if std::fs::metadata(&log).is_ok_and(|m| m.len() > 1 << 20) { let _ = std::fs::rename(&log, dir.join("service.old.log")); }
            let to = || std::fs::OpenOptions::new().append(true).create(true).open(&log).map(std::process::Stdio::from).unwrap_or(std::process::Stdio::null());
            loop {
                let t = std::time::Instant::now();
                let r = std::process::Command::new(&exe).args(["-I", py.to_str().unwrap()]).stdout(to()).stderr(to()).creation_flags(0x0800_0000).status();
                match r { Ok(s) if s.code() == Some(0) => return, _ => {} } // 0: quit from the tray
                std::thread::sleep(std::time::Duration::from_secs(if t.elapsed().as_secs() < 10 { 10 } else { 1 }));
            }
        }
        Some("-I") => {}
        _ => {
            if front(&exe) { return }
            { let (m, taken) = mutex(); if !taken { // a fresh start: no window may open on a phone screen left over from before
                let _ = std::process::Command::new(bin.join("orbit-engine.exe")).arg("--second-off").creation_flags(0x0800_0000).status(); }
              if !taken { drop(m.map(|h| unsafe { let _ = windows::Win32::Foundation::CloseHandle(h); })); let _ = run(&["--service"]); } }
            let mut v = vec!["-I".to_string(), code.join("orbit.py").to_string_lossy().into_owned()];
            v.append(&mut args);
            args = v;
        }
    }
    let dll = std::fs::read_dir(&bin).ok().and_then(|d| d.flatten().map(|f| f.file_name().to_string_lossy().into_owned())
        .find(|n| n.starts_with("libpython3.") && n.ends_with(".dll") && n != "libpython3.dll"));
    args.splice(0..0, ["-X".to_string(), "utf8".to_string()]); // text files are UTF-8 here too: Bangla, emoji, anything
    let go = || -> Option<i32> {
        let lib = unsafe { LoadLibraryW(&HSTRING::from(Path::new(&bin).join(dll?).as_os_str())) }.ok()?;
        let f = unsafe { GetProcAddress(lib, s!("Py_Main")) }?;
        let f: unsafe extern "C" fn(i32, *mut *mut u16) -> i32 = unsafe { std::mem::transmute(f) };
        let all: Vec<Vec<u16>> = std::iter::once(exe.to_string_lossy().into_owned()).chain(args.iter().cloned()).map(|a| a.encode_utf16().chain([0]).collect()).collect();
        let mut p: Vec<*mut u16> = all.iter().map(|a| a.as_ptr() as *mut u16).chain([std::ptr::null_mut()]).collect();
        Some(unsafe { f(all.len() as i32, p.as_mut_ptr()) })
    };
    match go() {
        Some(c) => std::process::exit(c),
        None => unsafe { MessageBoxW(None, w!("Some of Orbit Link's files are missing. Install it again to repair it."), PCWSTR(w!("Orbit Link").as_ptr()), MB_ICONERROR); },
    }
}

/// Already open? Then that window comes forward instead of a second one (Linux does this by itself).
#[cfg(windows)]
fn front(exe: &std::path::Path) -> bool {
    use windows::core::{w, PWSTR};
    use windows::Win32::Foundation::{CloseHandle, HWND};
    use windows::Win32::System::Threading::{OpenProcess, QueryFullProcessImageNameW, PROCESS_NAME_WIN32, PROCESS_QUERY_LIMITED_INFORMATION};
    use windows::Win32::UI::WindowsAndMessaging::{FindWindowExW, GetWindowThreadProcessId, IsIconic, IsWindowVisible, SetForegroundWindow, ShowWindow, SW_RESTORE};
    let mut at: Option<HWND> = None;
    unsafe {
        while let Ok(h) = FindWindowExW(None, at, None, w!("Orbit Link")) {
            if h.is_invalid() { break }
            at = Some(h);
            let mut pid = 0;
            GetWindowThreadProcessId(h, Some(&mut pid));
            let Ok(p) = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, pid) else { continue };
            let (mut path, mut n) = ([0u16; 1024], 1024u32);
            let ours = QueryFullProcessImageNameW(p, PROCESS_NAME_WIN32, PWSTR(path.as_mut_ptr()), &mut n).is_ok()
                && String::from_utf16_lossy(&path[..n as usize]).eq_ignore_ascii_case(&exe.to_string_lossy());
            let _ = CloseHandle(p);
            if ours && IsWindowVisible(h).as_bool() {
                if IsIconic(h).as_bool() { let _ = ShowWindow(h, SW_RESTORE); }
                let _ = SetForegroundWindow(h);
                return true;
            }
        }
    }
    false
}
