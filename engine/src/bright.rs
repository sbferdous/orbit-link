//! Screen brightness: the laptop's own panel through WMI, an outside monitor through its cable (DDC/CI).
use crate::Res;
use serde_json::json;
use windows::core::BSTR;
use windows::Win32::System::Variant::VARIANT;
use windows::Win32::Devices::Display::*;
use windows::Win32::Foundation::{LPARAM, RECT};
use windows::Win32::Graphics::Gdi::{EnumDisplayMonitors, HDC, HMONITOR};
use windows::Win32::System::Com::*;
use windows::Win32::System::Rpc::{RPC_C_AUTHN_WINNT, RPC_C_AUTHZ_NONE};
use windows::Win32::System::Wmi::*;

fn wmi() -> windows::core::Result<IWbemServices> {
    unsafe {
        let loc: IWbemLocator = CoCreateInstance(&WbemLocator, None, CLSCTX_INPROC_SERVER)?;
        let s = loc.ConnectServer(&BSTR::from("root\\WMI"), &BSTR::new(), &BSTR::new(), &BSTR::new(), 0, &BSTR::new(), None)?;
        CoSetProxyBlanket(&s, RPC_C_AUTHN_WINNT, RPC_C_AUTHZ_NONE, None, RPC_C_AUTHN_LEVEL_CALL, RPC_C_IMP_LEVEL_IMPERSONATE, None, EOAC_NONE)?;
        Ok(s)
    }
}

fn first(s: &IWbemServices, q: &str) -> windows::core::Result<Option<IWbemClassObject>> {
    unsafe {
        let e = s.ExecQuery(&BSTR::from("WQL"), &BSTR::from(q), WBEM_FLAG_FORWARD_ONLY | WBEM_FLAG_RETURN_IMMEDIATELY, None)?;
        let mut row = [None];
        let mut n = 0;
        let _ = e.Next(3000, &mut row, &mut n);
        Ok(row[0].take())
    }
}

fn field(o: &IWbemClassObject, name: &str) -> windows::core::Result<VARIANT> {
    let w: Vec<u16> = name.encode_utf16().chain([0]).collect();
    let mut v = VARIANT::default();
    unsafe { o.Get(windows::core::PCWSTR(w.as_ptr()), 0, &mut v, None, None)? };
    Ok(v)
}

fn panel() -> Option<u32> {
    let o = first(&wmi().ok()?, "SELECT CurrentBrightness FROM WmiMonitorBrightness WHERE Active=TRUE").ok()??;
    u32::try_from(&field(&o, "CurrentBrightness").ok()?).ok().or_else(|| field(&o, "CurrentBrightness").ok()?.to_string().parse().ok())
}

fn set_panel(v: u32) -> windows::core::Result<()> {
    unsafe {
        let s = wmi()?;
        let o = first(&s, "SELECT * FROM WmiMonitorBrightnessMethods WHERE Active=TRUE")?.ok_or(windows::core::Error::empty())?;
        let path = BSTR::try_from(&field(&o, "__PATH")?)?;
        let mut class = None;
        s.GetObject(&BSTR::from("WmiMonitorBrightnessMethods"), WBEM_GENERIC_FLAG_TYPE(0), None, Some(&mut class), None)?;
        let mut sig = None;
        class.unwrap().GetMethod(windows::core::w!("WmiSetBrightness"), 0, &mut sig, std::ptr::null_mut())?;
        let args = sig.unwrap().SpawnInstance(0)?;
        args.Put(windows::core::w!("Timeout"), 0, &VARIANT::from(0i32), 0)?;
        args.Put(windows::core::w!("Brightness"), 0, &VARIANT::from(v as u8), 0)?;
        s.ExecMethod(&path, &BSTR::from("WmiSetBrightness"), WBEM_GENERIC_FLAG_TYPE(0), None, &args, None, None)
    }
}

/// Every outside monitor that answers on its cable.
fn wired(mut f: impl FnMut(&PHYSICAL_MONITOR)) {
    unsafe extern "system" fn add(m: HMONITOR, _: HDC, _: *mut RECT, l: LPARAM) -> windows::core::BOOL {
        (*(l.0 as *mut Vec<HMONITOR>)).push(m);
        true.into()
    }
    let mut all: Vec<HMONITOR> = vec![];
    unsafe {
        let _ = EnumDisplayMonitors(None, None, Some(add), LPARAM(&mut all as *mut _ as isize));
        for m in all {
            let mut n = 0;
            if GetNumberOfPhysicalMonitorsFromHMONITOR(m, &mut n).is_err() || n == 0 { continue }
            let mut v = vec![PHYSICAL_MONITOR::default(); n as usize];
            if GetPhysicalMonitorsFromHMONITOR(m, &mut v).is_err() { continue }
            v.iter().for_each(&mut f);
            let _ = DestroyPhysicalMonitors(&v);
        }
    }
}

pub fn get() -> Res {
    if let Some(v) = panel() { return Ok(json!({"pct": v})); }
    let mut got = None;
    wired(|m| unsafe {
        let (mut lo, mut now, mut hi) = (0, 0, 0);
        if got.is_none() && GetMonitorBrightness(m.hPhysicalMonitor, &mut lo, &mut now, &mut hi) != 0 && hi > lo {
            got = Some((now - lo) * 100 / (hi - lo));
        }
    });
    Ok(json!({"pct": got}))
}

pub fn set(v: u32) -> Res {
    if set_panel(v).is_ok() { return Ok(json!({})); }
    let mut any = false;
    wired(|m| unsafe {
        let (mut lo, mut now, mut hi) = (0, 0, 0);
        if GetMonitorBrightness(m.hPhysicalMonitor, &mut lo, &mut now, &mut hi) != 0 && hi > lo {
            any |= SetMonitorBrightness(m.hPhysicalMonitor, lo + (hi - lo) * v / 100) != 0;
        }
    });
    if any { Ok(json!({})) } else { Err("This screen doesn't let apps change its brightness".into()) }
}

