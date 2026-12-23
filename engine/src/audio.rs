//! Volume, microphone and where sound comes out (Core Audio).
use crate::{Res, Why};
use serde_json::json;
use windows::core::{interface, IUnknown, IUnknown_Vtbl, GUID, HRESULT, PCWSTR};
use windows::Win32::Foundation::PROPERTYKEY;
use windows::Win32::Media::Audio::Endpoints::IAudioEndpointVolume;
use windows::Win32::Media::Audio::*;
use windows::Win32::System::Com::{CoCreateInstance, CoTaskMemFree, CLSCTX_ALL, STGM_READ};

const NAME: PROPERTYKEY = PROPERTYKEY { fmtid: GUID::from_u128(0xa45c254e_df1c_4efd_8020_67d146a850e0), pid: 14 }; // friendly name
const SHORT: PROPERTYKEY = PROPERTYKEY { fmtid: GUID::from_u128(0xa45c254e_df1c_4efd_8020_67d146a850e0), pid: 2 }; // "Speakers"

fn devices() -> windows::core::Result<IMMDeviceEnumerator> {
    unsafe { CoCreateInstance(&MMDeviceEnumerator, None, CLSCTX_ALL) }
}

fn endpoint(mic: bool) -> windows::core::Result<IAudioEndpointVolume> {
    unsafe {
        let d = devices()?.GetDefaultAudioEndpoint(if mic { eCapture } else { eRender }, if mic { eCommunications } else { eMultimedia })?;
        d.Activate(CLSCTX_ALL, None)
    }
}

fn level(mic: bool) -> serde_json::Value {
    let read = || -> windows::core::Result<(i32, bool)> {
        let e = endpoint(mic)?;
        unsafe { Ok(((e.GetMasterVolumeLevelScalar()? * 100.0).round() as i32, e.GetMute()?.as_bool())) }
    };
    match read() { Ok((pct, muted)) => json!({"pct": pct, "muted": muted}), Err(_) => serde_json::Value::Null } // no such device
}

unsafe fn id(d: &IMMDevice) -> windows::core::Result<String> {
    let p = d.GetId()?;
    let s = p.to_string().unwrap_or_default();
    CoTaskMemFree(Some(p.0 as _));
    Ok(s)
}

unsafe fn prop(d: &IMMDevice, k: &PROPERTYKEY) -> Option<String> {
    let v = d.OpenPropertyStore(STGM_READ).ok()?.GetValue(k).ok()?;
    let s = v.to_string();
    (!s.is_empty()).then_some(s)
}

pub fn state() -> Res {
    let outs = || -> windows::core::Result<Vec<serde_json::Value>> {
        unsafe {
            let e = devices()?;
            let now = e.GetDefaultAudioEndpoint(eRender, eMultimedia).and_then(|d| id(&d)).unwrap_or_default();
            let list = e.EnumAudioEndpoints(eRender, DEVICE_STATE_ACTIVE)?;
            let mut v = vec![];
            for i in 0..list.GetCount()? {
                let d = list.Item(i)?;
                let n = prop(&d, &SHORT).or_else(|| prop(&d, &NAME)).unwrap_or("Speaker".into());
                let me = id(&d)?;
                v.push(json!({"id": me, "name": n, "on": me == now, "full": prop(&d, &NAME)}));
            }
            // two with the same short name ("Speakers"): the full names tell them apart
            for i in 0..v.len() {
                if v.iter().filter(|o| o["name"] == v[i]["name"]).count() > 1 && v[i]["full"].is_string() { v[i]["name"] = v[i]["full"].clone(); }
            }
            Ok(v)
        }
    };
    Ok(json!({"volume": level(false), "mic": level(true), "outputs": outs().unwrap_or_default()}))
}

pub fn set(mic: bool, pct: f32) -> Res {
    let e = endpoint(mic).why()?;
    unsafe { e.SetMasterVolumeLevelScalar((pct / 100.0).clamp(0.0, 1.0), std::ptr::null()).why()? };
    Ok(json!({}))
}

/// `on`: mute or not; without it, the other way round.
pub fn mute(mic: bool, on: Option<bool>) -> Res {
    let e = endpoint(mic).why()?;
    unsafe {
        let want = on.unwrap_or(!e.GetMute().why()?.as_bool());
        e.SetMute(want, std::ptr::null()).why()?;
        Ok(json!({"muted": want}))
    }
}

// Windows has no public call to change the default output; this is the one its own Settings uses, unchanged since Windows 7.
#[interface("f8679f50-850a-41cf-9c72-430f290290c8")]
unsafe trait IPolicyConfig: IUnknown {
    fn a(&self) -> HRESULT;
    fn b(&self) -> HRESULT;
    fn c(&self) -> HRESULT;
    fn d(&self) -> HRESULT;
    fn e(&self) -> HRESULT;
    fn f(&self) -> HRESULT;
    fn g(&self) -> HRESULT;
    fn h(&self) -> HRESULT;
    fn i(&self) -> HRESULT;
    fn j(&self) -> HRESULT;
    fn set_default(&self, id: PCWSTR, role: ERole) -> HRESULT;
}

pub fn output(sink: &str) -> Res {
    let w: Vec<u16> = sink.encode_utf16().chain([0]).collect();
    unsafe {
        let p: IPolicyConfig = CoCreateInstance(&GUID::from_u128(0x870af99c_171d_4f9e_af0d_e63df40c2bc9), None, CLSCTX_ALL).why()?;
        for role in [eConsole, eMultimedia, eCommunications] { p.set_default(PCWSTR(w.as_ptr()), role).ok().why()?; }
    }
    Ok(json!({}))
}
