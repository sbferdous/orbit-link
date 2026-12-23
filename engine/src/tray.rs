//! The coffee cup next to the clock: a click turns Caffeine Mode on or off, a right click has the rest. It only tells the
//! service what was clicked; the service answers with "tray" when Caffeine Mode really changed.
use serde_json::json;
use std::cell::RefCell;
use tray_icon::menu::{CheckMenuItem, Menu, MenuEvent, MenuItem, PredefinedMenuItem};
use tray_icon::{Icon, MouseButton, MouseButtonState, TrayIcon, TrayIconBuilder, TrayIconEvent};
use windows::Win32::Foundation::{LPARAM, WPARAM};
use windows::Win32::System::Threading::GetCurrentThreadId;
use windows::Win32::UI::WindowsAndMessaging::*;

thread_local! { static TRAY: RefCell<Option<(TrayIcon, CheckMenuItem)>> = const { RefCell::new(None) }; }
static MAIN: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);

fn icon(on: bool) -> Icon {
    let png: &[u8] = if on { include_bytes!("../assets/cup-on.png") } else { include_bytes!("../assets/cup-off.png") };
    let img = image::load_from_memory(png).expect("cup icon").into_rgba8();
    let (w, h) = img.dimensions();
    Icon::from_rgba(img.into_raw(), w, h).expect("cup icon")
}

fn tip(on: bool) -> &'static str {
    if on { "Orbit Link: Caffeine Mode is on" } else { "Orbit Link: click to keep this PC awake" }
}

pub fn start() {
    let caffeine = CheckMenuItem::with_id("caffeine", "Caffeine Mode", true, false, None);
    let menu = Menu::new();
    let _ = menu.append_items(&[&MenuItem::with_id("open", "Open Orbit Link", true, None), &caffeine, &PredefinedMenuItem::separator(),
        &MenuItem::with_id("quit", "Quit", true, None)]);
    let Ok(t) = TrayIconBuilder::new().with_menu(Box::new(menu)).with_menu_on_left_click(false).with_icon(icon(false)).with_tooltip(tip(false)).build() else { return };
    TRAY.with(|x| *x.borrow_mut() = Some((t, caffeine)));
    TrayIconEvent::set_event_handler(Some(|e| match e {
        TrayIconEvent::Click { button: MouseButton::Left, button_state: MouseButtonState::Up, .. } => crate::say(json!({"ev": "tray", "a": "caffeine"})),
        TrayIconEvent::DoubleClick { button: MouseButton::Left, .. } => crate::say(json!({"ev": "tray", "a": "open"})),
        _ => {}
    }));
    MenuEvent::set_event_handler(Some(|e: MenuEvent| crate::say(json!({"ev": "tray", "a": e.id.0}))));
}

/// From any thread: the picture lives on the main one.
pub fn cup(on: bool) {
    let t = MAIN.load(std::sync::atomic::Ordering::SeqCst);
    unsafe { let _ = PostThreadMessageW(t, WM_APP + 7, WPARAM(on as usize), LPARAM(0)); }
}

pub fn pump() {
    unsafe {
        MAIN.store(GetCurrentThreadId(), std::sync::atomic::Ordering::SeqCst);
        let mut m = MSG::default();
        while GetMessageW(&mut m, None, 0, 0).as_bool() {
            if m.message == WM_APP + 7 && m.hwnd.is_invalid() {
                let on = m.wParam.0 == 1;
                TRAY.with(|t| if let Some((t, item)) = t.borrow().as_ref() {
                    let _ = t.set_icon(Some(icon(on)));
                    let _ = t.set_tooltip(Some(tip(on)));
                    item.set_checked(on);
                });
                continue;
            }
            let _ = TranslateMessage(&m);
            DispatchMessageW(&m);
        }
    }
}
