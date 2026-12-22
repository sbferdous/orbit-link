//! The windows and the tray cup. Runs on the main thread; the service runs on its own thread and reports
//! here through `crate::app::emit`, which hops onto this thread with `invoke_from_event_loop`.
use crate::app::Event;
use crate::{awake, store};
use slint::{ComponentHandle, Model, ModelRc, SharedString, VecModel};
use std::path::PathBuf;
use std::rc::Rc;

slint::include_modules!();

fn open(p: &std::path::Path) {
    #[cfg(windows)]
    let _ = std::process::Command::new("explorer").arg(p).spawn();
    #[cfg(not(windows))]
    let _ = std::process::Command::new("xdg-open").arg(p).spawn();
}

/// The pairing QR as an image: black modules on white, 4 modules of quiet zone, 8 px each.
pub fn qr_image(text: &str) -> slint::Image {
    let code = qrcode::QrCode::new(text.as_bytes()).expect("pairing link fits a QR code");
    let (w, colors) = (code.width(), code.to_colors());
    let (q, s) = (4usize, 8usize);
    let side = (w + 2 * q) * s;
    let mut buf = slint::SharedPixelBuffer::<slint::Rgb8Pixel>::new(side as u32, side as u32);
    let px = buf.make_mut_slice();
    for y in 0..side {
        for x in 0..side {
            let (mx, my) = ((x / s) as isize - q as isize, (y / s) as isize - q as isize);
            let dark = mx >= 0 && my >= 0 && (mx as usize) < w && (my as usize) < w
                && colors[my as usize * w + mx as usize] == qrcode::Color::Dark;
            let v = if dark { 0 } else { 255 };
            px[y * side + x] = slint::Rgb8Pixel { r: v, g: v, b: v };
        }
    }
    slint::Image::from_rgb8(buf)
}

/// Make a one-time code and the orbit:// link the phone scans.
pub fn pairing_link() -> (String, String) {
    let (_, _, fp) = store::ensure_cert().unwrap_or_default();
    let code = store::new_pairing_code();
    let name: String = store::host().chars().filter(|c| c.is_ascii_alphanumeric() || *c == '-').collect();
    let far = crate::corelink::qr_part();
    (code.clone(), format!("orbit://pair?h={}&p={}&f={}&c={}&n={}{far}", crate::lan_ip(), crate::port(), fp, code, name))
}

struct Ui {
    main: MainWindow,
    pair: PairWindow,
    received: Rc<VecModel<Received>>,
    timer: slint::Timer,
}

impl Ui {
    fn show_pair(self: &Rc<Self>) {
        let new_code = {
            let me = Rc::downgrade(self);
            move || {
                if let Some(me) = me.upgrade() {
                    let (code, link) = pairing_link();
                    me.pair.set_code(code.into());
                    me.pair.set_qr(qr_image(&link));
                    me.pair.set_seconds(290); // the code lives 300 s; a fresh one comes just before
                }
            }
        };
        new_code();
        self.pair.set_done(SharedString::new());
        let me = Rc::downgrade(self);
        self.timer.start(slint::TimerMode::Repeated, std::time::Duration::from_secs(1), move || {
            if let Some(me) = me.upgrade() {
                let left = me.pair.get_seconds() - 1;
                if left <= 0 { new_code() } else { me.pair.set_seconds(left) }
            }
        });
        let _ = self.pair.show();
    }

    fn close_pair(&self) {
        self.timer.stop();
        let _ = std::fs::remove_file(store::config_dir().join("pairing.json")); // a closed window's code is dead
        let _ = self.pair.hide();
    }

    fn event(self: &Rc<Self>, e: Event) {
        match e {
            Event::Phone(name) => {
                self.main.set_phone(name.unwrap_or_default().into());
                self.main.set_paired(paired());
            }
            Event::Paired(name) => {
                self.timer.stop();
                self.pair.set_done(name.into());
                self.main.set_paired(true);
            }
            Event::Awake(on) => {
                self.main.set_awake(on);
                tray::awake(on);
            }
            Event::Received(path) => {
                let name = path.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
                self.received.insert(0, Received { name: name.into(), path: path.to_string_lossy().into_owned().into(), when: "Just now".into() });
                while self.received.row_count() > 50 {
                    self.received.remove(50);
                }
            }
            Event::Show => {
                let _ = self.main.show();
            }
            Event::Pair => self.show_pair(),
        }
    }
}

thread_local! {
    static UI: std::cell::RefCell<Option<Rc<Ui>>> = const { std::cell::RefCell::new(None) };
}

fn paired() -> bool {
    store::read_json(&store::config_dir().join("devices.json"), serde_json::json!({})).as_object().is_some_and(|d| !d.is_empty())
}

/// Run the UI until Quit. `set_awake` is the service's Caffeine switch.
pub fn run(show_main: bool) {
    let main = MainWindow::new().expect("no window");
    let pair = PairWindow::new().expect("no window");
    let received = Rc::new(VecModel::<Received>::default());
    main.set_received(ModelRc::from(received.clone()));
    main.set_version(env!("CARGO_PKG_VERSION").into());
    main.set_paired(paired());
    main.set_awake(awake::on());
    let ui = Rc::new(Ui { main, pair, received, timer: slint::Timer::default() });

    let me = Rc::downgrade(&ui);
    ui.main.on_pair(move || { if let Some(me) = me.upgrade() { me.show_pair() } });
    ui.main.on_set_awake(|on| { crate::app::set_awake(on); });
    ui.main.on_open_file(|p| open(&PathBuf::from(p.as_str())));
    ui.main.on_open_folder(|| {
        let _ = std::fs::create_dir_all(crate::files::downloads_dir());
        open(&crate::files::downloads_dir())
    });
    let me = Rc::downgrade(&ui);
    ui.pair.on_finish(move || { if let Some(me) = me.upgrade() { me.close_pair() } });
    let me = Rc::downgrade(&ui);
    ui.pair.window().on_close_requested(move || {
        if let Some(me) = me.upgrade() { me.close_pair() }
        slint::CloseRequestResponse::HideWindow
    });

    UI.with(|u| *u.borrow_mut() = Some(ui.clone()));
    // events come from the service thread; the windows are only touched here, on the main thread
    crate::app::listen(|e| {
        let _ = slint::invoke_from_event_loop(move || UI.with(|u| { if let Some(ui) = u.borrow().as_ref() { ui.event(e) } }));
    });
    tray::start();
    if show_main || !paired() {
        let _ = ui.main.show();
    }
    if !paired() {
        ui.show_pair();
    }
    let _ = slint::run_event_loop_until_quit(); // the tray keeps it alive with every window closed
}

#[cfg(windows)]
mod tray {
    use tray_icon::menu::{CheckMenuItem, Menu, MenuEvent, MenuItem, PredefinedMenuItem};
    use tray_icon::{Icon, MouseButton, MouseButtonState, TrayIcon, TrayIconBuilder, TrayIconEvent};
    use std::cell::RefCell;

    thread_local! {
        static TRAY: RefCell<Option<(TrayIcon, CheckMenuItem)>> = const { RefCell::new(None) };
    }

    fn icon(on: bool) -> Icon {
        let png: &[u8] = if on { include_bytes!("../assets/cup-on.png") } else { include_bytes!("../assets/cup-off.png") };
        let img = image::load_from_memory(png).expect("cup icon").into_rgba8();
        let (w, h) = img.dimensions();
        Icon::from_rgba(img.into_raw(), w, h).expect("cup icon")
    }

    fn tip(on: bool) -> &'static str {
        if on { "Orbit Link: Caffeine Mode on (click to turn off)" } else { "Orbit Link: Caffeine Mode off (click to keep this PC awake)" }
    }

    pub fn start() {
        let on = crate::awake::on();
        let caffeine = CheckMenuItem::with_id("caffeine", "Caffeine Mode", true, on, None);
        let menu = Menu::new();
        let _ = menu.append_items(&[
            &caffeine,
            &PredefinedMenuItem::separator(),
            &MenuItem::with_id("open", "Open Orbit Link", true, None),
            &MenuItem::with_id("pair", "Pair a phone…", true, None),
            &PredefinedMenuItem::separator(),
            &MenuItem::with_id("quit", "Quit", true, None),
        ]);
        let Ok(tray) = TrayIconBuilder::new().with_menu(Box::new(menu)).with_menu_on_left_click(false)
            .with_icon(icon(on)).with_tooltip(tip(on)).build() else { return };
        TRAY.with(|t| *t.borrow_mut() = Some((tray, caffeine)));
        // left click: the cup turns Caffeine Mode on or off (as on Linux); right click: the menu
        TrayIconEvent::set_event_handler(Some(|e| {
            if let TrayIconEvent::Click { button: MouseButton::Left, button_state: MouseButtonState::Up, .. } = e {
                crate::app::set_awake(!crate::awake::on());
            }
        }));
        MenuEvent::set_event_handler(Some(|e: MenuEvent| match e.id.0.as_str() {
            "caffeine" => { crate::app::set_awake(!crate::awake::on()); }
            "open" => crate::app::emit(crate::app::Event::Show),
            "pair" => crate::app::emit(crate::app::Event::Pair),
            "quit" => {
                crate::app::set_awake(false); // never leave the lid setting changed behind
                let _ = slint::quit_event_loop();
            }
            _ => {}
        }));
    }

    pub fn awake(on: bool) {
        TRAY.with(|t| {
            if let Some((tray, item)) = t.borrow().as_ref() {
                let _ = tray.set_icon(Some(icon(on)));
                let _ = tray.set_tooltip(Some(tip(on)));
                item.set_checked(on);
            }
        });
    }
}

#[cfg(not(windows))]
mod tray {
    pub fn start() {} // Linux has its own cup (desktop/tray.py)
    pub fn awake(_: bool) {}
}
