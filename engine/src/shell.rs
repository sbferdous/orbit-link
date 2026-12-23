//! Apps in the Start menu, their icons, the wallpaper, locking, notifications and the clipboard.
use crate::{Res, Why};
use base64::Engine;
use serde_json::json;
use windows::core::{w, HSTRING, PCWSTR};
use windows::Win32::Foundation::{HANDLE, SIZE};
use windows::Win32::Graphics::Gdi::*;
use windows::Win32::System::Com::{CoTaskMemFree, IBindCtx};
use windows::Win32::System::DataExchange::*;
use windows::Win32::System::Memory::*;
use windows::Win32::System::RemoteDesktop::*;
use windows::Win32::System::Shutdown::LockWorkStation;
use windows::Win32::UI::Shell::*;
use windows::Win32::UI::WindowsAndMessaging::*;

pub fn lock() -> Res {
    unsafe { LockWorkStation() }.why().map(|_| json!({}))
}

pub fn locked() -> Res {
    unsafe {
        let (mut p, mut n) = (windows::core::PWSTR::null(), 0u32);
        WTSQuerySessionInformationW(None, WTS_CURRENT_SESSION, WTSSessionInfoEx, &mut p, &mut n).why()?;
        let i = &*(p.0 as *const WTSINFOEXW);
        let flags = i.Data.WTSInfoExLevel1.SessionFlags;
        WTSFreeMemory(p.0 as _);
        Ok(json!({"locked": flags == 0})) // 0 = WTS_SESSIONSTATE_LOCK
    }
}

pub fn toast(title: &str, body: &str) -> Res {
    use tauri_winrt_notification::Toast;
    let own = Toast::new("io.github.sbferdous.OrbitLink").title(title).text1(body).show();
    // run from a folder, without the installer's Start menu entry: Windows only shows it under a name it knows
    own.or_else(|_| Toast::new(Toast::POWERSHELL_APP_ID).title(title).text1(body).show()).map(|_| json!({})).map_err(|e| e.to_string())
}

pub fn set_clipboard(text: &str) -> Res {
    let w: Vec<u16> = text.replace("\r\n", "\n").replace('\n', "\r\n").encode_utf16().chain([0]).collect();
    unsafe {
        for _ in 0..10 { // another app may hold it for a moment
            if OpenClipboard(None).is_ok() {
                let _ = EmptyClipboard();
                let h = GlobalAlloc(GMEM_MOVEABLE, w.len() * 2).why()?;
                let p = GlobalLock(h) as *mut u16;
                std::ptr::copy_nonoverlapping(w.as_ptr(), p, w.len());
                let _ = GlobalUnlock(h);
                let r = SetClipboardData(13, Some(HANDLE(h.0))); // CF_UNICODETEXT
                let _ = CloseClipboard();
                return r.why().map(|_| json!({}));
            }
            std::thread::sleep(std::time::Duration::from_millis(30));
        }
    }
    Err("Another app is using the clipboard".into())
}

pub fn wallpaper() -> Res {
    let mut b = [0u16; 520];
    unsafe { SystemParametersInfoW(SPI_GETDESKWALLPAPER, b.len() as u32, Some(b.as_mut_ptr() as _), Default::default()).why()? };
    let n = b.iter().position(|c| *c == 0).unwrap_or(0);
    Ok(json!({"path": String::from_utf16_lossy(&b[..n])}))
}

unsafe fn name(i: &IShellItem, kind: SIGDN) -> Option<String> {
    let p = i.GetDisplayName(kind).ok()?;
    let s = p.to_string().ok();
    CoTaskMemFree(Some(p.0 as _));
    s
}

/// Everything in the Start menu, store apps too: {"id" to open it with, "name"}.
pub fn apps() -> Res {
    unsafe {
        let folder: IShellItem = SHCreateItemFromParsingName(w!("shell:AppsFolder"), None::<&IBindCtx>).why()?;
        let e: IEnumShellItems = folder.BindToHandler(None::<&IBindCtx>, &BHID_EnumItems).why()?;
        let mut out = vec![];
        loop {
            let mut one = [None];
            let mut n = 0;
            if e.Next(&mut one, Some(&mut n)).is_err() || n == 0 { break }
            let Some(i) = one[0].take() else { break };
            if let (Some(id), Some(nm)) = (name(&i, SIGDN_PARENTRELATIVEPARSING), name(&i, SIGDN_NORMALDISPLAY)) {
                let low = nm.to_lowercase();
                // Start menu folders are full of these; nobody opens them from a phone
                if id.starts_with("http") || ["uninstall", "readme", "help", "manual", "documentation", "website", "release notes"].iter().any(|x| low.contains(x)) { continue }
                out.push(json!({"id": id, "name": nm}));
            }
        }
        out.sort_by_key(|a| a["name"].as_str().unwrap_or("").to_lowercase());
        out.dedup_by(|a, b| a["name"] == b["name"]);
        Ok(json!({"apps": out}))
    }
}

pub fn launch(app: &str) -> Res {
    open(&format!("shell:AppsFolder\\{app}"))
}

/// A file, a folder, a web address or an app, the way a double click would.
pub fn open(path: &str) -> Res {
    let r = unsafe { ShellExecuteW(None, w!("open"), &HSTRING::from(path), PCWSTR::null(), PCWSTR::null(), SW_SHOWNORMAL) };
    if r.0 as usize > 32 { Ok(json!({})) } else { Err("Windows couldn't open it".into()) }
}

pub fn icon(app: &str, size: i32) -> Res {
    unsafe {
        let f: IShellItemImageFactory = SHCreateItemFromParsingName(&HSTRING::from(format!("shell:AppsFolder\\{app}")), None::<&IBindCtx>).why()?;
        let bmp = f.GetImage(SIZE { cx: size, cy: size }, SIIGBF_ICONONLY | SIIGBF_BIGGERSIZEOK).why()?;
        let mut b = BITMAP::default();
        GetObjectW(bmp.into(), size_of::<BITMAP>() as i32, Some(&mut b as *mut _ as _));
        let (w, h) = (b.bmWidth, b.bmHeight.abs());
        let mut px = vec![0u8; (w * h * 4) as usize];
        let mut i = BITMAPINFO { bmiHeader: BITMAPINFOHEADER { biSize: size_of::<BITMAPINFOHEADER>() as u32, biWidth: w, biHeight: -h, biPlanes: 1, biBitCount: 32, ..Default::default() }, ..Default::default() };
        let dc = GetDC(None);
        let got = GetDIBits(dc, bmp, 0, h as u32, Some(px.as_mut_ptr() as _), &mut i, DIB_RGB_COLORS);
        ReleaseDC(None, dc);
        let _ = DeleteObject(bmp.into());
        if got == 0 { return Err("no picture".into()); }
        for p in px.chunks_exact_mut(4) { // BGRA, colours already multiplied by the alpha -> plain RGBA
            p.swap(0, 2);
            let a = p[3] as u32;
            if a > 0 && a < 255 { for c in &mut p[..3] { *c = (*c as u32 * 255 / a).min(255) as u8; } }
        }
        if px.chunks_exact(4).all(|p| p[3] == 0) { px.chunks_exact_mut(4).for_each(|p| p[3] = 255); } // an old icon without alpha
        let mut png = std::io::Cursor::new(vec![]);
        image::RgbaImage::from_raw(w as u32, h as u32, px).ok_or("size")?.write_to(&mut png, image::ImageFormat::Png).map_err(|e| e.to_string())?;
        Ok(json!({"png": base64::engine::general_purpose::STANDARD.encode(png.into_inner())}))
    }
}
