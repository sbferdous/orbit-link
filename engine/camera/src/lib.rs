//! Orbit Link Camera: one filter with one output pin, 1280×720 at 30 pictures a second.
#![cfg(windows)]
#![allow(non_snake_case)]
use std::sync::atomic::{AtomicBool, AtomicPtr, Ordering::SeqCst};
use std::sync::{Arc, Mutex};
use std::{ffi::c_void, mem::ManuallyDrop, ptr::null_mut};
use windows::Win32::Foundation::*;
use windows::Win32::Graphics::Gdi::BITMAPINFOHEADER;
use windows::Win32::Media::DirectShow::*;
use windows::Win32::Media::KernelStreaming::{IKsPropertySet, IKsPropertySet_Impl};
use windows::Win32::Media::MediaFoundation::*;
use windows::Win32::Media::IReferenceClock;
use windows::Win32::System::Com::*;
use windows::Win32::System::LibraryLoader::*;
use windows::Win32::System::Memory::*;
use windows::Win32::System::Registry::*;
use windows_core::*;

const CLSID: GUID = GUID::from_u128(0x6b0e4c1d_2f4a_4c58_9a1e_0b7d31c5a9f2);
const NAME: PCWSTR = w!("Orbit Link Camera");
const CAPTURE: GUID = GUID::from_u128(0xfb6c4281_0353_11d1_905f_0000c0cc16ba);
const PIN_SET: GUID = GUID::from_u128(0x9b00f101_1567_11d1_b3f1_00aa003761c5);
const INPUT_DEVICES: GUID = GUID::from_u128(0x860bb310_5d01_11d0_bd3b_00a0c911ce86);
const VIDEO: GUID = GUID::from_u128(0x73646976_0000_0010_8000_00aa00389b71);
const VIDEO_INFO: GUID = GUID::from_u128(0x05589f80_c356_11ce_bf01_00aa0055595a);
const fn fourcc(c: &[u8; 4]) -> u32 { u32::from_le_bytes(*c) }
const KINDS: [u32; 3] = [fourcc(b"NV12"), fourcc(b"YUY2"), fourcc(b"I420")];
const fn subtype(f: u32) -> GUID { GUID::from_values(f, 0, 0x10, [0x80, 0, 0, 0xaa, 0, 0x38, 0x9b, 0x71]) }
const W: usize = 1280;
const H: usize = 720;
const FRAME: i64 = 333_333; // 100 ns
const fn size(kind: usize) -> usize { if kind == 1 { W * H * 2 } else { W * H * 3 / 2 } }
const E_VFW_NOT_CONNECTED: HRESULT = HRESULT(0x80040209u32 as i32);
const E_VFW_ALREADY: HRESULT = HRESULT(0x80040204u32 as i32);
const E_VFW_NO_TYPES: HRESULT = HRESULT(0x80040207u32 as i32);
const E_VFW_DIRECTION: HRESULT = HRESULT(0x80040208u32 as i32);

// ---------------- the picture
/// What the Webcam page shares: u32 counter (odd while it writes), width, height, on; at 32 the picture as NV12.
struct Source { map: *const u8, last: u32, frame: Vec<u8>, fresh: bool }

impl Source {
    fn new() -> Self { Source { map: std::ptr::null(), last: 0, frame: waiting(), fresh: false } }

    fn read(&mut self) {
        unsafe {
            if self.map.is_null() {
                let Ok(h) = OpenFileMappingW(FILE_MAP_READ.0, false, w!("OrbitLinkCamera")) else { return };
                self.map = MapViewOfFile(h, FILE_MAP_READ, 0, 0, 32 + W * H * 3 / 2).Value as *const u8;
                let _ = CloseHandle(h);
                if self.map.is_null() { return }
            }
            let word = |i: usize| (self.map as *const u32).add(i).read_volatile();
            if word(3) == 0 {  // the page let go: forget its memory, a new page makes a new one
                let _ = UnmapViewOfFile(MEMORY_MAPPED_VIEW_ADDRESS { Value: self.map as *mut c_void });
                self.map = std::ptr::null();
                if self.fresh { self.frame = waiting(); self.fresh = false; }
                return;
            }
            let n = word(0);
            if n % 2 == 1 || n == self.last || word(1) as usize != W || word(2) as usize != H { return }
            let mut got = vec![0u8; W * H * 3 / 2];
            std::ptr::copy_nonoverlapping(self.map.add(32), got.as_mut_ptr(), got.len());
            if word(0) == n { self.last = n; self.frame = got; self.fresh = true; }
        }
    }
}

/// Dark, with Orbit Link's mark in the middle: the camera is there, the phone's picture isn't yet.
fn waiting() -> Vec<u8> {
    let mut f = vec![22u8; W * H];
    let mut uv = vec![128u8; W * H / 2];
    let inside = |x: f32, y: f32, w: f32, h: f32, r: f32| { let (dx, dy) = ((x.abs() - w + r).max(0.0), (y.abs() - h + r).max(0.0)); dx * dx + dy * dy <= r * r };
    for y in 0..H { for x in 0..W {
        let (a, b) = (x as f32 - 640.0, y as f32 - 360.0);
        let orange = inside(a - 44.0, b - 44.0, 26.0, 46.0, 10.0);
        let gap = inside(a - 44.0, b - 44.0, 36.0, 60.0, 14.0);
        if orange { f[y * W + x] = 149; let i = y / 2 * W + x / 2 * 2; uv[i] = 62; uv[i + 1] = 197; }
        else if !gap && inside(a, b, 80.0, 80.0, 48.0) && !inside(a, b, 52.0, 52.0, 24.0) { f[y * W + x] = 225; }
    } }
    f.extend(uv);
    f
}

fn convert(nv: &[u8], kind: usize, out: &mut [u8]) {
    let (y, uv) = nv.split_at(W * H);
    match kind {
        0 => out[..nv.len()].copy_from_slice(nv),
        1 => for r in 0..H { for x in 0..W / 2 {
            let (o, c) = ((r * W + x * 2) * 2, r / 2 * W + x * 2);
            out[o] = y[r * W + x * 2]; out[o + 1] = uv[c]; out[o + 2] = y[r * W + x * 2 + 1]; out[o + 3] = uv[c + 1];
        } },
        _ => {
            out[..W * H].copy_from_slice(y);
            for i in 0..W * H / 4 { out[W * H + i] = uv[i * 2]; out[W * H * 5 / 4 + i] = uv[i * 2 + 1]; }
        }
    }
}

// ---------------- media types
fn media_type(kind: usize) -> AM_MEDIA_TYPE {
    unsafe {
        let p = CoTaskMemAlloc(size_of::<VIDEOINFOHEADER>()) as *mut VIDEOINFOHEADER;
        let n = size(kind) as u32;
        p.write(VIDEOINFOHEADER { dwBitRate: n * 8 * 30, AvgTimePerFrame: FRAME, bmiHeader: BITMAPINFOHEADER { biSize: size_of::<BITMAPINFOHEADER>() as u32, biWidth: W as i32,
            biHeight: H as i32, biPlanes: 1, biBitCount: if kind == 1 { 16 } else { 12 }, biCompression: KINDS[kind], biSizeImage: n, ..Default::default() }, ..std::mem::zeroed() });
        AM_MEDIA_TYPE { majortype: VIDEO, subtype: subtype(KINDS[kind]), bFixedSizeSamples: true.into(), bTemporalCompression: false.into(), lSampleSize: n, formattype: VIDEO_INFO,
            pUnk: ManuallyDrop::new(None), cbFormat: size_of::<VIDEOINFOHEADER>() as u32, pbFormat: p as *mut u8 }
    }
}

fn boxed(kind: usize) -> *mut AM_MEDIA_TYPE {
    unsafe { let p = CoTaskMemAlloc(size_of::<AM_MEDIA_TYPE>()) as *mut AM_MEDIA_TYPE; p.write(media_type(kind)); p }
}

fn free(m: &AM_MEDIA_TYPE) { unsafe { CoTaskMemFree(Some(m.pbFormat as _)) } }

/// Which of our kinds a wished-for type means: Some(None) = no opinion, None = not one of ours.
fn wished(pmt: *const AM_MEDIA_TYPE) -> Option<Option<usize>> {
    if pmt.is_null() { return Some(None) }
    let m = unsafe { &*pmt };
    if m.majortype != GUID::zeroed() && m.majortype != VIDEO { return None }
    if m.formattype == VIDEO_INFO && !m.pbFormat.is_null() {
        let b = unsafe { &(*(m.pbFormat as *const VIDEOINFOHEADER)).bmiHeader };
        if b.biWidth != 0 && (b.biWidth != W as i32 || b.biHeight.abs() != H as i32) { return None }
    }
    if m.subtype == GUID::zeroed() { return Some(None) }
    KINDS.iter().position(|k| subtype(*k) == m.subtype).map(Some)
}

// ---------------- what filter and pin share
struct Send_<T>(T);
unsafe impl<T> Send for Send_<T> {}

#[derive(Default)]
struct Inner {
    graph: usize, // IFilterGraph; not counted, as DirectShow asks
    name: Vec<u16>,
    clock: Option<Send_<IReferenceClock>>,
    state: FILTER_STATE,
    start: i64,
    kind: Option<usize>,  // chosen with SetFormat, or by the connection
    peer: Option<Send_<IPin>>,
    input: Option<Send_<IMemInputPin>>,
    alloc: Option<Send_<IMemAllocator>>,
    worker: Option<std::thread::JoinHandle<()>>,
}

#[derive(Default)]
struct Shared { inner: Mutex<Inner>, filter: AtomicPtr<c_void>, stop: AtomicBool }

impl Shared {
    fn begin(self: &Arc<Self>) {
        let mut s = self.inner.lock().unwrap();
        if s.worker.is_some() { return }
        let (Some(input), Some(alloc)) = (s.input.as_ref().map(|x| Send_(x.0.clone())), s.alloc.as_ref().map(|x| Send_(x.0.clone()))) else { return };
        let _ = unsafe { alloc.0.Commit() };
        self.stop.store(false, SeqCst);
        let (me, kind) = (self.clone(), s.kind.unwrap_or(0));
        s.worker = Some(std::thread::spawn(move || {
            let (input, alloc) = (input, alloc);
            unsafe { let _ = CoInitializeEx(None, COINIT_MULTITHREADED); }
            me.work(&input.0, &alloc.0, kind);
            drop(input); drop(alloc);
            unsafe { CoUninitialize() }
        }));
    }

    fn end(&self) {
        let (w, a) = { let mut s = self.inner.lock().unwrap(); (s.worker.take(), s.alloc.as_ref().map(|x| x.0.clone())) };
        self.stop.store(true, SeqCst);
        if let Some(a) = a { let _ = unsafe { a.Decommit() }; }  // wakes a wait for an empty buffer
        if let Some(w) = w { let _ = w.join(); }
    }

    fn work(&self, input: &IMemInputPin, alloc: &IMemAllocator, kind: usize) {
        let mut src = Source::new();
        let began = std::time::Instant::now();
        let mut n = 0i64;
        while !self.stop.load(SeqCst) {
            let due = std::time::Duration::from_nanos(n as u64 * 33_333_300);
            if let Some(wait) = due.checked_sub(began.elapsed()) { std::thread::sleep(wait) } else { n = began.elapsed().as_nanos() as i64 / 33_333_300; }
            n += 1;
            src.read();
            let mut sample = None;
            unsafe {
                if alloc.GetBuffer(&mut sample, None, None, 0).is_err() { break }
                let Some(sample) = sample else { break };
                let Ok(p) = sample.GetPointer() else { break };
                let room = sample.GetSize().max(0) as usize;
                if room < size(kind) { break }
                convert(&src.frame, kind, std::slice::from_raw_parts_mut(p, room));
                let _ = sample.SetActualDataLength(size(kind) as i32);
                let now = { let s = self.inner.lock().unwrap(); if s.state == State_Running { s.clock.as_ref().and_then(|c| c.0.GetTime().ok()).map(|t| t - s.start) } else { None } };
                let from = now.unwrap_or((n - 1) * FRAME).max(0);
                let to = from + FRAME;
                let _ = sample.SetTime(Some(&from), Some(&to));
                let _ = sample.SetSyncPoint(true);
                let _ = sample.SetDiscontinuity(n == 1);
                if input.Receive(&sample).is_err() && self.stop.load(SeqCst) { break }
            }
        }
    }
}

// ---------------- the filter
#[implement(IBaseFilter)]
struct Filter { sh: Arc<Shared>, pin: IPin }

impl Drop for Filter { fn drop(&mut self) { self.sh.filter.store(null_mut(), SeqCst); self.sh.end(); } }

fn filter() -> IBaseFilter {
    let sh = Arc::new(Shared::default());
    let f: IBaseFilter = Filter { pin: Pin { sh: sh.clone() }.into(), sh: sh.clone() }.into();
    sh.filter.store(f.as_raw(), SeqCst);
    f
}

impl IPersist_Impl for Filter_Impl { fn GetClassID(&self) -> Result<GUID> { Ok(CLSID) } }

impl IMediaFilter_Impl for Filter_Impl {
    fn Stop(&self) -> Result<()> { self.sh.end(); self.sh.inner.lock().unwrap().state = State_Stopped; Ok(()) }
    fn Pause(&self) -> Result<()> { self.sh.begin(); self.sh.inner.lock().unwrap().state = State_Paused; Ok(()) }
    fn Run(&self, tstart: i64) -> Result<()> { self.sh.begin(); let mut s = self.sh.inner.lock().unwrap(); s.start = tstart; s.state = State_Running; Ok(()) }
    fn GetState(&self, _: u32) -> Result<FILTER_STATE> { Ok(self.sh.inner.lock().unwrap().state) }
    fn SetSyncSource(&self, c: Ref<'_, IReferenceClock>) -> Result<()> { self.sh.inner.lock().unwrap().clock = c.cloned().map(Send_); Ok(()) }
    fn GetSyncSource(&self) -> Result<IReferenceClock> { self.sh.inner.lock().unwrap().clock.as_ref().map(|c| c.0.clone()).ok_or_else(Error::empty) }
}

impl IBaseFilter_Impl for Filter_Impl {
    fn EnumPins(&self) -> Result<IEnumPins> { Ok(Pins { pin: self.pin.clone(), at: Mutex::new(0) }.into()) }
    fn FindPin(&self, id: &PCWSTR) -> Result<IPin> { if unsafe { id.to_string() }.is_ok_and(|s| s == "Video") { Ok(self.pin.clone()) } else { Err(HRESULT(0x80040216u32 as i32).into()) } }
    fn QueryFilterInfo(&self, p: *mut FILTER_INFO) -> Result<()> {
        if p.is_null() { return Err(E_POINTER.into()) }
        let s = self.sh.inner.lock().unwrap();
        let mut name = [0u16; 128];
        for (a, b) in name.iter_mut().take(127).zip(&s.name) { *a = *b }
        let raw = s.graph as *mut c_void;
        let graph = unsafe { IFilterGraph::from_raw_borrowed(&raw).cloned() };
        unsafe { p.write(FILTER_INFO { achName: name, pGraph: ManuallyDrop::new(graph) }) }
        Ok(())
    }
    fn JoinFilterGraph(&self, g: Ref<'_, IFilterGraph>, name: &PCWSTR) -> Result<()> {
        let mut s = self.sh.inner.lock().unwrap();
        s.graph = g.as_ref().map_or(0, |g| g.as_raw() as usize);
        s.name = if name.is_null() { vec![] } else { unsafe { name.as_wide() }.to_vec() };
        Ok(())
    }
    fn QueryVendorInfo(&self) -> Result<PWSTR> { Err(E_NOTIMPL.into()) }
}

#[implement(IEnumPins)]
struct Pins { pin: IPin, at: Mutex<u32> }
impl IEnumPins_Impl for Pins_Impl {
    fn Next(&self, n: u32, out: *mut Option<IPin>, got: *mut u32) -> HRESULT {
        let mut at = self.at.lock().unwrap();
        let give = if *at == 0 && n > 0 { unsafe { out.write(Some(self.pin.clone())) }; *at = 1; 1 } else { 0 };
        if !got.is_null() { unsafe { got.write(give) } }
        if give == n { S_OK } else { S_FALSE }
    }
    fn Skip(&self, n: u32) -> Result<()> { *self.at.lock().unwrap() += n; Ok(()) }
    fn Reset(&self) -> Result<()> { *self.at.lock().unwrap() = 0; Ok(()) }
    fn Clone(&self) -> Result<IEnumPins> { Ok(Pins { pin: self.pin.clone(), at: Mutex::new(*self.at.lock().unwrap()) }.into()) }
}

// ---------------- the pin
#[implement(IPin, IAMStreamConfig, IKsPropertySet)]
struct Pin { sh: Arc<Shared> }

fn text(s: &str) -> PWSTR {
    let w: Vec<u16> = s.encode_utf16().chain([0]).collect();
    unsafe { let p = CoTaskMemAlloc(w.len() * 2) as *mut u16; std::ptr::copy_nonoverlapping(w.as_ptr(), p, w.len()); PWSTR(p) }
}

impl Pin_Impl {
    fn join(&self, to: &IPin, kind: usize) -> Result<()> {
        let mt = media_type(kind);
        let me: IPin = self.to_interface();
        let r = (|| -> Result<(IMemInputPin, IMemAllocator)> { unsafe {
            to.ReceiveConnection(&me, &mt)?;
            let done = (|| -> Result<(IMemInputPin, IMemAllocator)> {
                let input: IMemInputPin = to.cast()?;
                let alloc = match input.GetAllocator() { Ok(a) => a, Err(_) => CoCreateInstance::<_, IMemAllocator>(&CLSID_MemoryAllocator, None, CLSCTX_INPROC_SERVER)? };
                let want = ALLOCATOR_PROPERTIES { cBuffers: 3, cbBuffer: size(kind) as i32, cbAlign: 1, cbPrefix: 0 };
                let got = alloc.SetProperties(&want)?;
                if got.cbBuffer < want.cbBuffer { return Err(E_FAIL.into()) }
                input.NotifyAllocator(&alloc, false)?;
                Ok((input, alloc))
            })();
            if done.is_err() { let _ = to.Disconnect(); }
            done
        } })();
        free(&mt);
        let (input, alloc) = r?;
        let mut s = self.sh.inner.lock().unwrap();
        (s.peer, s.input, s.alloc, s.kind) = (Some(Send_(to.clone())), Some(Send_(input)), Some(Send_(alloc)), Some(kind));
        Ok(())
    }
}

impl IPin_Impl for Pin_Impl {
    fn Connect(&self, to: Ref<'_, IPin>, pmt: *const AM_MEDIA_TYPE) -> Result<()> {
        let to = to.ok()?;
        let set = { let s = self.sh.inner.lock().unwrap(); if s.peer.is_some() { return Err(E_VFW_ALREADY.into()) } s.kind };
        if unsafe { to.QueryDirection()? } == PINDIR_OUTPUT { return Err(E_VFW_DIRECTION.into()) }
        let tries: Vec<usize> = match (wished(pmt), set) { (None, _) => vec![], (Some(Some(k)), _) => vec![k], (Some(None), Some(k)) => vec![k], _ => vec![0, 1, 2] };
        for k in tries { if self.join(to, k).is_ok() { return Ok(()) } }
        Err(E_VFW_NO_TYPES.into())
    }
    fn ReceiveConnection(&self, _: Ref<'_, IPin>, _: *const AM_MEDIA_TYPE) -> Result<()> { Err(E_UNEXPECTED.into()) }
    fn Disconnect(&self) -> Result<()> {
        self.sh.end();
        let mut s = self.sh.inner.lock().unwrap();
        (s.peer, s.input, s.alloc) = (None, None, None);
        Ok(())
    }
    fn ConnectedTo(&self) -> Result<IPin> { self.sh.inner.lock().unwrap().peer.as_ref().map(|p| p.0.clone()).ok_or(E_VFW_NOT_CONNECTED.into()) }
    fn ConnectionMediaType(&self, p: *mut AM_MEDIA_TYPE) -> Result<()> {
        let s = self.sh.inner.lock().unwrap();
        if s.peer.is_none() { return Err(E_VFW_NOT_CONNECTED.into()) }
        unsafe { p.write(media_type(s.kind.unwrap_or(0))) }
        Ok(())
    }
    fn QueryPinInfo(&self, p: *mut PIN_INFO) -> Result<()> {
        let raw = self.sh.filter.load(SeqCst);
        let mut name = [0u16; 128];
        for (a, b) in name.iter_mut().zip("Video".encode_utf16()) { *a = b }
        unsafe { p.write(PIN_INFO { pFilter: ManuallyDrop::new(IBaseFilter::from_raw_borrowed(&raw).cloned()), dir: PINDIR_OUTPUT, achName: name }) }
        Ok(())
    }
    fn QueryDirection(&self) -> Result<PIN_DIRECTION> { Ok(PINDIR_OUTPUT) }
    fn QueryId(&self) -> Result<PWSTR> { Ok(text("Video")) }
    fn QueryAccept(&self, p: *const AM_MEDIA_TYPE) -> HRESULT { if matches!(wished(p), Some(Some(_))) { S_OK } else { S_FALSE } }
    fn EnumMediaTypes(&self) -> Result<IEnumMediaTypes> { Ok(Types { at: Mutex::new(0) }.into()) }
    fn QueryInternalConnections(&self, _: OutRef<'_, IPin>, _: *mut u32) -> Result<()> { Err(E_NOTIMPL.into()) }
    fn EndOfStream(&self) -> Result<()> { Err(E_UNEXPECTED.into()) }
    fn BeginFlush(&self) -> Result<()> { Err(E_UNEXPECTED.into()) }
    fn EndFlush(&self) -> Result<()> { Err(E_UNEXPECTED.into()) }
    fn NewSegment(&self, _: i64, _: i64, _: f64) -> Result<()> { Ok(()) }
}

impl IAMStreamConfig_Impl for Pin_Impl {
    fn SetFormat(&self, p: *const AM_MEDIA_TYPE) -> Result<()> {
        match wished(p) { Some(k) => { self.sh.inner.lock().unwrap().kind = k; Ok(()) } None => Err(E_VFW_NO_TYPES.into()) }
    }
    fn GetFormat(&self) -> Result<*mut AM_MEDIA_TYPE> { Ok(boxed(self.sh.inner.lock().unwrap().kind.unwrap_or(0))) }
    fn GetNumberOfCapabilities(&self, n: *mut i32, sz: *mut i32) -> Result<()> { unsafe { n.write(3); sz.write(size_of::<VIDEO_STREAM_CONFIG_CAPS>() as i32) } Ok(()) }
    fn GetStreamCaps(&self, i: i32, out: *mut *mut AM_MEDIA_TYPE, caps: *mut u8) -> Result<()> {
        if !(0..3).contains(&i) { return Err(E_INVALIDARG.into()) }
        let sz = SIZE { cx: W as i32, cy: H as i32 };
        let bits = size(i as usize) as i32 * 8 * 30;
        unsafe {
            out.write(boxed(i as usize));
            (caps as *mut VIDEO_STREAM_CONFIG_CAPS).write_unaligned(VIDEO_STREAM_CONFIG_CAPS { guid: VIDEO_INFO, InputSize: sz, MinCroppingSize: sz, MaxCroppingSize: sz, CropGranularityX: 1,
                CropGranularityY: 1, CropAlignX: 1, CropAlignY: 1, MinOutputSize: sz, MaxOutputSize: sz, OutputGranularityX: 1, OutputGranularityY: 1, MinFrameInterval: FRAME,
                MaxFrameInterval: FRAME, MinBitsPerSecond: bits, MaxBitsPerSecond: bits, ..std::mem::zeroed() });
        }
        Ok(())
    }
}

impl IKsPropertySet_Impl for Pin_Impl {  // "this pin is a camera's capture pin"
    fn Set(&self, _: *const GUID, _: u32, _: *const c_void, _: u32, _: *const c_void, _: u32) -> Result<()> { Err(E_NOTIMPL.into()) }
    fn Get(&self, set: *const GUID, id: u32, _: *const c_void, _: u32, out: *mut c_void, room: u32, got: *mut u32) -> Result<()> {
        if unsafe { *set } != PIN_SET || id != 0 { return Err(HRESULT(0x80070490u32 as i32).into()) }
        if !got.is_null() { unsafe { got.write(16) } }
        if out.is_null() { return Ok(()) }
        if room < 16 { return Err(E_UNEXPECTED.into()) }
        unsafe { (out as *mut GUID).write_unaligned(CAPTURE) }
        Ok(())
    }
    fn QuerySupported(&self, set: *const GUID, id: u32) -> Result<u32> { if unsafe { *set } == PIN_SET && id == 0 { Ok(1) } else { Err(HRESULT(0x80070490u32 as i32).into()) } }
}

#[implement(IEnumMediaTypes)]
struct Types { at: Mutex<usize> }
impl IEnumMediaTypes_Impl for Types_Impl {
    fn Next(&self, n: u32, out: *mut *mut AM_MEDIA_TYPE, got: *mut u32) -> HRESULT {
        let mut at = self.at.lock().unwrap();
        let mut give = 0;
        while give < n && *at < 3 { unsafe { out.add(give as usize).write(boxed(*at)) }; *at += 1; give += 1; }
        if !got.is_null() { unsafe { got.write(give) } }
        if give == n { S_OK } else { S_FALSE }
    }
    fn Skip(&self, n: u32) -> Result<()> { *self.at.lock().unwrap() += n as usize; Ok(()) }
    fn Reset(&self) -> Result<()> { *self.at.lock().unwrap() = 0; Ok(()) }
    fn Clone(&self) -> Result<IEnumMediaTypes> { Ok(Types { at: Mutex::new(*self.at.lock().unwrap()) }.into()) }
}

// ---------------- what makes it a COM server
#[implement(IClassFactory)]
struct Factory;
impl IClassFactory_Impl for Factory_Impl {
    fn CreateInstance(&self, outer: Ref<'_, IUnknown>, iid: *const GUID, out: *mut *mut c_void) -> Result<()> {
        if outer.is_some() { return Err(CLASS_E_NOAGGREGATION.into()) }
        unsafe { filter().query(iid, out).ok() }
    }
    fn LockServer(&self, _: BOOL) -> Result<()> { Ok(()) }
}

#[no_mangle]
unsafe extern "system" fn DllGetClassObject(clsid: *const GUID, iid: *const GUID, out: *mut *mut c_void) -> HRESULT {
    if *clsid != CLSID { return CLASS_E_CLASSNOTAVAILABLE }
    let f: IClassFactory = Factory.into();
    f.query(iid, out)
}

/// Never: a video-call app that let go too early would call into a DLL that's gone.
#[no_mangle]
extern "system" fn DllCanUnloadNow() -> HRESULT { S_FALSE }

const KEY: &str = r"SOFTWARE\Classes\CLSID\{6B0E4C1D-2F4A-4C58-9A1E-0B7D31C5A9F2}";

fn set(key: &str, name: PCWSTR, v: &str) -> Result<()> {
    unsafe {
        let mut h = HKEY::default();
        RegCreateKeyW(HKEY_LOCAL_MACHINE, &HSTRING::from(key), &mut h).ok()?;
        let w: Vec<u8> = v.encode_utf16().chain([0]).flat_map(u16::to_le_bytes).collect();
        let r = RegSetValueExW(h, name, None, REG_SZ, Some(&w)).ok();
        let _ = RegCloseKey(h);
        r
    }
}

fn register() -> Result<()> {
    unsafe {
        let mut me = HMODULE::default();
        GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT, PCWSTR(register as *const u16), &mut me)?;
        let mut path = [0u16; 1024];
        let n = GetModuleFileNameW(Some(me), &mut path) as usize;
        set(KEY, PCWSTR::null(), &NAME.to_string().unwrap_or_default())?;
        set(&format!(r"{KEY}\InprocServer32"), PCWSTR::null(), &String::from_utf16_lossy(&path[..n]))?;
        set(&format!(r"{KEY}\InprocServer32"), w!("ThreadingModel"), "Both")?;
        let _ = CoInitializeEx(None, COINIT_APARTMENTTHREADED);
        let map: IFilterMapper2 = CoCreateInstance(&CLSID_FilterMapper2, None, CLSCTX_INPROC_SERVER)?;
        let types = [REGPINTYPES { clsMajorType: &VIDEO, clsMinorType: &const { subtype(KINDS[0]) } }];
        let mut pin_name: Vec<u16> = "Video\0".encode_utf16().collect();
        let pins = [REGFILTERPINS { strName: PWSTR(pin_name.as_mut_ptr()), bRendered: false.into(), bOutput: true.into(), bZero: false.into(), bMany: false.into(),
            clsConnectsToFilter: std::ptr::null(), strConnectsToPin: PCWSTR::null(), nMediaTypes: 1, lpMediaType: types.as_ptr() }];
        let reg = REGFILTER2 { dwVersion: 1, dwMerit: 0x200000, Anonymous: REGFILTER2_0 { Anonymous1: REGFILTER2_0_0 { cPins: 1, rgPins: pins.as_ptr() } } };
        map.RegisterFilter(&CLSID, NAME, None, &INPUT_DEVICES, NAME, &reg)
    }
}

#[no_mangle]
extern "system" fn DllRegisterServer() -> HRESULT { register().into() }

#[no_mangle]
extern "system" fn DllUnregisterServer() -> HRESULT {
    unsafe {
        let _ = CoInitializeEx(None, COINIT_APARTMENTTHREADED);
        if let Ok(map) = CoCreateInstance::<_, IFilterMapper2>(&CLSID_FilterMapper2, None, CLSCTX_INPROC_SERVER) { let _ = map.UnregisterFilter(&INPUT_DEVICES, NAME, &CLSID); }
        let _ = RegDeleteTreeW(HKEY_LOCAL_MACHINE, &HSTRING::from(KEY));
    }
    S_OK
}
