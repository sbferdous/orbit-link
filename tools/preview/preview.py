#!/usr/bin/env python3
"""See this checkout's apps before releasing anything.

  python3 tools/preview/preview.py laptop   the laptop app from this checkout, with sample devices; click around
  python3 tools/preview/preview.py phone    the phone app from this checkout in an emulator window; tap around
  python3 tools/preview/preview.py record   scripted runs of both, as videos on one page, with pass/fail checks

Nothing here touches your real phone, your pairing or the running Orbit Link: the laptop app runs under
its own app id with sample data, and the phone app runs on the emulator in demo mode.
Output: preview-out/index.html (open it in a browser).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
OUT = os.path.join(ROOT, "preview-out")
SDK = os.environ.get("ANDROID_HOME", os.path.expanduser("~/Android/Sdk"))
ADB = shutil.which("adb") or os.path.join(SDK, "platform-tools", "adb")
EMULATOR = os.path.join(SDK, "emulator", "emulator")
PKG = "io.github.sbferdous.orbitlink"
FPS = 30


def sh(*cmd, **kw):
    return subprocess.run(cmd, check=kw.pop("check", True), **kw)


def capped(*cmd, cpu=True):
    """One heavy job, kept small: this laptop has crashed under load before. (The emulator gets no CPU cap:
    starved, Android's own System UI stops responding.)"""
    pre = ["systemd-run", "--user", "--scope", "-q", "-p", "MemoryMax=3500M"] + (["-p", "CPUQuota=200%"] if cpu else []) \
        if shutil.which("systemd-run") else []
    return pre + ["nice", "-n", "10"] + list(cmd)


def moved(a, b, box=None):
    """Mean difference between two screenshots (0..255), optionally inside box = (x0, y0, x1, y1) as fractions."""
    from PIL import Image, ImageChops, ImageStat
    ia, ib = Image.open(a).convert("L"), Image.open(b).convert("L")
    if box:
        w, h = ia.size
        crop = tuple(int(v * (w if i % 2 == 0 else h)) for i, v in enumerate(box))
        ia, ib = ia.crop(crop), ib.crop(crop)
    return ImageStat.Stat(ImageChops.difference(ia, ib)).mean[0]


def video(frames_dir, out, fps):
    sh("ffmpeg", "-loglevel", "error", "-y", "-framerate", str(fps), "-i", os.path.join(frames_dir, "%04d.png"),
       "-vf", "crop=trunc(iw/2)*2:trunc(ih/2)*2,scale='min(1280,iw)':-2", "-c:v", "libx264", "-pix_fmt", "yuv420p",
       "-crf", "20", out)


# ---------------------------------------------------------------- the laptop app
def sample_home():
    """A config folder with sample wallpapers and a second paired phone, used instead of yours."""
    import demo
    d = tempfile.mkdtemp(prefix="orbit-preview-")
    demo.picture(3, 360, 760).write_to_png(os.path.join(d, "wallpaper"))
    demo.picture(8, 640, 400).write_to_png(os.path.join(d, "desk.png"))
    with open(os.path.join(d, "devices.json"), "w") as f:
        json.dump({"a" * 64: {"name": "Pixel 8", "last_seen": time.time(), "paired": 1},
                   "b" * 64: {"name": "Work phone", "last_seen": time.time() - 7200, "paired": 1}}, f)
    return d


def laptop(record_dir=None, pages=False):
    """Runs in its own process (GTK): the real window from desktop/, sample data, no link to the daemon."""
    sys.path.insert(0, os.path.join(ROOT, "desktop"))
    sys.argv = sys.argv[:1]
    import orbit
    import demo
    import gallery
    import guide
    from gi.repository import Gdk, Gio, GLib, Gtk
    home = sample_home()
    orbit.APP_ID = "local.orbit.preview"
    orbit.save_settings = lambda s: None
    orbit.WALLPAPER = os.path.join(home, "wallpaper")
    orbit.DEVICES = os.path.join(home, "devices.json")
    orbit.CONF = os.path.join(home, "settings.json")  # not your settings: dark/light is chosen per shot
    orbit.CONF_DIR, orbit.PAIRING, orbit.ICONS = home, os.path.join(home, "pairing.json"), os.path.join(home, "icons")
    orbit.SOCK = os.path.join(home, "no-service.sock")  # never the running Orbit Link
    orbit.DOWNLOADS = os.path.join(home, "Downloads", "Orbit")
    gallery.EDITS = os.path.join(home, "Pictures", "Orbit edits")
    # no adb, scrcpy, mirror or screen.py: they would reach your real phone and screens
    orbit.run = guide.run = lambda argv, done=None: done and done(False, "Not in the preview")
    fake = {"t": 0.0}

    def still_clock(win):  # a fixed time, so recordings differ only where the app does
        for label, text in ((win.ph_clock, "09:41"), (win.ph_time, "09:41"), (win.ph_date, "Wednesday, 9 December")):
            label.set_label(text)
        return True
    orbit.Window.tick_clock = still_clock  # before the window exists: its timer binds this one

    class Preview(orbit.App):
        def do_activate(self):
            win = orbit.Window(self)
            win.set_default_size(1440, 900)
            soon = lambda fn, *a: GLib.idle_add(lambda: fn(*a) and False)  # noqa: E731 -- later, like over the socket
            self.phone = phone = demo.Phone(home, lambda m: soon(win.on_event, m), still=bool(record_dir))

            def request(m, cb=None):
                r = phone.answer(m)
                if cb:
                    soon(cb, r)
            win.link.request = request
            win.link.on_event = lambda m: None

            def apps():  # the real list comes through adb (left out above)
                win.apps = demo.APPS
                win.render_apps()
                win.apps_stack.set_visible_child_name("grid")
            win.load_apps = apps
            win.set_cursor(Gdk.Cursor.new_from_name("default"))  # a bare X screen would show its X-shaped pointer
            win.present()
            demo.music(win, still=bool(record_dir))
            win.on_event(phone.snapshot())
            win.bat_hist = [pct for _t, pct, _c in phone.log[-9:]]
            win.lap_wall = os.path.join(home, "desk.png")
            win.load_wallpaper()
            win.refresh_status()
            if record_dir and pages:
                self.tour(win)
            elif record_dir:
                self.script(win)

        def tour(self, win):
            """Every page, in dark and in light: pages/<mode>-<page>.png."""
            os.makedirs(record_dir, exist_ok=True)
            todo = [(mode, page) for mode in ("dark", "light") for page, _t, _i in win.PAGES]
            todo += [(mode, "open-" + name) for mode in ("dark", "light") for name in win.FOCUS]  # each card, full size
            hovers = ("clipboard", "battery", "sound", "network")  # in the order build_home adds them
            todo += [(mode, "hover-" + name) for mode in ("dark", "light") for name in hovers]  # each stretched open

            def next_page():
                if not todo:
                    self.quit()
                    return False
                mode, page = todo[0]
                with open(orbit.CONF, "w") as f:
                    json.dump({"mode": mode, "setup_done": True}, f)
                self.apply_theme()
                for st in win.hover.cards:  # the last shot's card shuts
                    win.hover.go(st, False)
                if page.startswith("open-"):
                    win.focus(page[5:])
                elif page.startswith("hover-"):
                    win.show_page("home")
                    win.unfocus()
                    win.hover.go(win.hover.cards[hovers.index(page[6:])], True)
                else:
                    win.show_page(page)
                    win.unfocus()
                if page == "messages":  # a conversation open, once the list is in
                    GLib.timeout_add(300, lambda: win.open_conversation(0) and False)
                GLib.timeout_add(1400 if page.startswith(("open-", "hover-")) else 900, shoot)
                return False

            def shoot():
                mode, page = todo.pop(0)
                snap = Gtk.Snapshot()
                Gtk.WidgetPaintable(widget=win).snapshot(snap, win.get_width(), win.get_height())
                node = snap.to_node()
                if node:
                    win.get_renderer().render_texture(node, None).save_to_png(os.path.join(record_dir, f"{mode}-{page}.png"))
                GLib.idle_add(next_page)
                return False

            GLib.timeout_add(2500, next_page)

        def script(self, win):
            m = win.orbit_menu
            m.clock = lambda: fake["t"]
            m.motion = True
            # (seconds to hold, action first); the clock is fake, so every run renders the same frames
            steps = [(1.0, None), (8.0, win.open_orbit), (1.5, lambda: m.select(1)),
                     (1.5, lambda: m.pick(m.sel)), (1.0, win.ring), (2.0, None)]
            frames = []
            for hold, act in steps:
                frames += [act] + [None] * round(hold * FPS)
            os.makedirs(record_dir, exist_ok=True)
            n = [0]

            def tick():
                if not frames:
                    self.quit()
                    return False
                act = frames.pop(0)
                if act:
                    act()
                    return True
                if m.get_can_target() and m.closed(fake["t"]):
                    m.settled(fake["t"])
                    # on screen GTK keeps showing the menu's last picture until it is asked for a new
                    # one; this frame is the one that must already be empty
                    open(os.path.join(record_dir, "handed-back"), "w").write(str(n[0]))
                snap = Gtk.Snapshot()
                Gtk.WidgetPaintable(widget=win).snapshot(snap, win.get_width(), win.get_height())
                node = snap.to_node()
                if node is None:  # not drawn yet: the clock waits for it
                    frames.insert(0, None)
                    m.queue_draw()
                    return True
                win.get_renderer().render_texture(node, None).save_to_png(os.path.join(record_dir, f"{n[0]:04d}.png"))
                n[0] += 1
                fake["t"] += 1 / FPS
                if m.get_can_target():  # the live app repaints only while the menu is up; so does this
                    m.queue_draw()
                return True

            GLib.timeout_add(2500, lambda: GLib.timeout_add(16, tick) and False)

    app = Preview()
    app.set_flags(Gio.ApplicationFlags.NON_UNIQUE)
    app.run([])


def record_laptop(out):
    frames = os.path.join(out, "laptop-frames")
    shutil.rmtree(frames, ignore_errors=True)
    sh(*capped(sys.executable, __file__, "_laptop", frames))
    video(frames, os.path.join(out, "laptop.mp4"), FPS)
    shutil.rmtree(os.path.join(out, "pages"), ignore_errors=True)
    sh(*capped(sys.executable, __file__, "_pages", os.path.join(out, "pages")))
    f = lambda s: os.path.join(frames, f"{round(s * FPS):04d}.png")  # noqa: E731
    # the menu opens at 1 s; it has settled by 3 s; by 7 s every planet has travelled visibly
    return [("Laptop: clicking the phone opens the orbit menu", moved(f(0.5), f(3.0)) > 8),
            ("Laptop: the planets go round on their own", moved(f(3.0), f(7.0), (.2, .15, .8, .85)) > 0.6),
            # the drawn phone on the page must be exactly as before, nothing left over it
            ("Laptop: picking a device closes the menu cleanly", moved(f(0.5), handed_back(frames), (.28, .15, .5, .85)) < 0.5)]


def handed_back(frames):
    with open(os.path.join(frames, "handed-back")) as f:
        return os.path.join(frames, f"{int(f.read()):04d}.png")


# ---------------------------------------------------------------- the phone app
def adb(*a, **kw):
    return sh(ADB, "-s", "emulator-5554", *a, capture_output=True, **kw)


def emulator(window):
    if b"emulator-5554\tdevice" in sh(ADB, "devices", capture_output=True).stdout:
        return
    avd = sh(EMULATOR, "-list-avds", capture_output=True, text=True).stdout.split()[0]
    args = [EMULATOR, "-avd", avd, "-no-audio", "-no-snapshot-save", "-no-boot-anim", "-memory", "2048", "-gpu", "host"]
    subprocess.Popen(capped(*args, cpu=False) + ([] if window else ["-no-window"]), stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)
    print("starting the emulator…", flush=True)
    for _ in range(120):
        time.sleep(5)
        r = sh(ADB, "-s", "emulator-5554", "shell", "getprop", "sys.boot_completed", capture_output=True, text=True,
               check=False)
        if r.stdout.strip() == "1":
            return
    sys.exit("The emulator didn't start. If adb says 'unauthorized', run it once with -wipe-data.")


def clear_dialogs():
    """A freshly booted emulator often shows "System UI isn't responding": wait it out and close it."""
    for _ in range(10):
        focus = adb("shell", "dumpsys", "window", text=True, check=False).stdout
        line = next((ln for ln in focus.splitlines() if "mCurrentFocus" in ln), "")
        if "Application Not Responding" not in line and "Error" not in line:
            return
        adb("shell", "am", "broadcast", "-a", "android.intent.action.CLOSE_SYSTEM_DIALOGS", check=False)
        time.sleep(3)


def screen_text():
    """What's on screen, as Android's accessibility tree sees it (XML)."""
    adb("shell", "uiautomator", "dump", "/sdcard/ui.xml", check=False)
    return adb("exec-out", "cat", "/sdcard/ui.xml", text=True, check=False).stdout


def wait_for(text, seconds=40):
    """Until `text` is on screen; returns the screen's XML, or None."""
    end = time.time() + seconds
    while time.time() < end:
        clear_dialogs()
        ui = screen_text()
        if text in ui:
            return ui
        time.sleep(2)
    return None


def bounds(ui, text):
    """Centre of the first on-screen element whose text or description contains `text`."""
    import re
    for node in re.findall(r"<node [^>]*>", ui):
        if text in node:
            x0, y0, x1, y1 = map(int, re.search(r'bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', node).groups())
            return (x0 + x1) // 2, (y0 + y1) // 2
    return None


def phone_app():
    """Build this checkout's phone app and open it in demo mode (a sample laptop, no pairing)."""
    env = dict(os.environ)
    if "JAVA_HOME" not in env and os.path.exists("/usr/lib/jvm/java-21-openjdk/bin/javac"):
        env["JAVA_HOME"] = "/usr/lib/jvm/java-21-openjdk"
    print("building the phone app…", flush=True)
    sh(*capped("./gradlew", "-q", "--console=plain", "assembleDebug"), cwd=os.path.join(ROOT, "android"), env=env)
    sh("./gradlew", "-q", "--stop", cwd=os.path.join(ROOT, "android"), env=env, check=False)
    adb("install", "-r", os.path.join(ROOT, "android/app/build/outputs/apk/debug/app-debug.apk"))
    launch()


def launch():
    adb("shell", "input", "keyevent", "KEYCODE_WAKEUP")
    adb("shell", "wm", "dismiss-keyguard", check=False)
    adb("shell", "pm", "clear", PKG)  # no pairing left from a test: the demo would try to reach it and show "Offline"
    adb("shell", "am", "start", "-W", "-n", f"{PKG}/local.orbit.MainActivity", "--ez", "demo", "true")
    time.sleep(5)
    clear_dialogs()


def record_phone(out):
    emulator(window=False)
    phone_app()
    shots = os.path.join(out, "phone-frames")
    shutil.rmtree(shots, ignore_errors=True)
    os.makedirs(shots)
    w, h = (int(v) for v in adb("shell", "wm", "size", text=True).stdout.split()[-1].split("x"))
    n = [0]

    def shot(times=1):
        for _ in range(times):
            with open(os.path.join(shots, f"{n[0]:04d}.png"), "wb") as f:
                f.write(adb("exec-out", "screencap", "-p").stdout)
            n[0] += 1
        return os.path.join(shots, f"{n[0] - 1:04d}.png")

    HOME = "ThinkPad T480"  # the demo laptop's model, written under it on Home
    ui = wait_for(HOME, 30)
    if not ui:  # right after an install the emulator sometimes drops the first launch: once more
        launch()
        ui = wait_for(HOME, 30)
    if not ui:
        shot()
        video(shots, os.path.join(out, "phone.mp4"), 1)
        return [("Phone: Home with the demo laptop never appeared (see the video)", False)]
    home = shot(2)
    x, y = bounds(ui, "Show your devices") or bounds(ui, "laptop's wallpaper") or (w // 2, int(h * .2))
    adb("shell", "input", "tap", str(x), str(y))
    time.sleep(2)
    opened = shot()
    for _ in range(8):  # a screenshot takes about half a second: about 6 s of orbit
        last = shot()
    adb("shell", "input", "swipe", str(int(w * .85)), str(int(h * .6)), str(int(w * .15)), str(int(h * .6)), "400")
    shot(3)
    adb("shell", "input", "keyevent", "KEYCODE_BACK")
    back = wait_for(HOME, 10) is not None  # (Home stays in the screen tree under the menu: the picture decides)
    time.sleep(1)
    closed = shot(2)
    video(shots, os.path.join(out, "phone.mp4"), 2)
    toured = phone_pages(os.path.join(out, "pages"))
    return [("Phone: Home shows the demo laptop", True),
            ("Phone: tapping the laptop opens the orbit menu", moved(home, opened) > 8),
            ("Phone: the planets go round on their own", moved(opened, last, (.05, .2, .95, .7)) > 0.6),
            ("Phone: Back closes the menu again", back and moved(home, closed) < 3),
            ("Phone: every tab and Settings open, in dark and light", toured)]


def phone_pages(folder):
    """Every tab and the Settings sheet, in dark and light: pages/phone-<mode>-<page>.png. True if all opened."""
    os.makedirs(folder, exist_ok=True)
    ok = True
    # shortcut: the laptop-screen viewer ("Screen") is left out: it needs a real laptop, and demo mode has none
    for mode in ("dark", "light"):
        adb("shell", "cmd", "uimode", "night", "yes" if mode == "dark" else "no")
        time.sleep(3)  # the app restarts its screen for the new mode
        for page in ("Home", "Touchpad", "Files", "Apps", "Commands", "Monitor", "Settings"):
            ui = wait_for('text="Home"', 15) or ""  # the tab bar: always there
            if page == "Screen":  # the laptop-screen viewer, from Home's quick actions
                adb("shell", "input", "tap", *map(str, bounds(ui, 'text="Home"') or (0, 0)))
                time.sleep(1.5)
                ui = screen_text()
            if page == "Monitor":  # Home's System panel opens it
                adb("shell", "input", "tap", *map(str, bounds(ui, 'text="Home"') or (0, 0)))
                time.sleep(1.5)
                adb("shell", "input", "tap", *map(str, bounds(screen_text(), 'content-desc="System"') or (0, 0)))
                time.sleep(2)
                ui = screen_text()
            where = bounds(ui, {"Settings": 'content-desc="Settings"', "Monitor": 'content-desc="Processor'}.get(page, f'text="{page}"'))
            if not where:
                ok = False
                continue
            if page == "Screen":  # the label sits under its button: press the button
                dpi = int(adb("shell", "wm", "density", text=True).stdout.split()[-1])
                where = (where[0], where[1] - 46 * dpi // 160)
            adb("shell", "input", "tap", *map(str, where))
            time.sleep(2.5)
            if page == "Screen":  # Android's one-time "Viewing full screen" notice covers it at first
                got = bounds(screen_text(), 'text="Got it"')
                if got:
                    adb("shell", "input", "tap", *map(str, got))
                time.sleep(1.5)
            with open(os.path.join(folder, f"phone-{mode}-{page.lower()}.png"), "wb") as f:
                f.write(adb("exec-out", "screencap", "-p").stdout)
            if page == "Home":  # and with the shortcuts drawer pulled up
                adb("shell", "input", "tap", *map(str, bounds(screen_text(), 'content-desc="Shortcuts drawer"') or (0, 0)))
                time.sleep(1.5)
                with open(os.path.join(folder, f"phone-{mode}-home-more.png"), "wb") as f:
                    f.write(adb("exec-out", "screencap", "-p").stdout)
                adb("shell", "input", "keyevent", "KEYCODE_BACK")
                time.sleep(1)
            top = adb("shell", "dumpsys", "activity", "activities", text=True).stdout
            if page == "Screen" and "ScreenActivity" not in top.split("topResumedActivity", 1)[-1][:200]:
                os.remove(os.path.join(folder, f"phone-{mode}-screen.png"))  # it needs a real laptop: demo mode has none
                continue
            if page in ("Settings", "Screen"):
                adb("shell", "input", "keyevent", "KEYCODE_BACK")
                time.sleep(1)
    adb("shell", "cmd", "uimode", "night", "no")
    return ok


# ---------------------------------------------------------------- the page
def page(out, checks):
    rows = "".join(f'<li class="{"ok" if ok else "bad"}">{"✓" if ok else "✗"} {name}</li>' for name, ok in checks)
    vids = "".join(f'<figure><video src="{v}" autoplay loop muted controls></video><figcaption>{c}</figcaption></figure>'
                   for v, c in (("laptop.mp4", "Laptop app"), ("phone.mp4", "Phone app"))
                   if os.path.exists(os.path.join(out, v)))
    shots = sorted(os.listdir(os.path.join(out, "pages"))) if os.path.isdir(os.path.join(out, "pages")) else []
    vids += "".join(f'<figure><img src="pages/{p}" style="max-width:640px;border:1px solid #2a2c30;border-radius:8px">'
                    f'<figcaption>{p[:-4]}</figcaption></figure>' for p in shots)
    with open(os.path.join(out, "index.html"), "w") as f:
        f.write(f"""<!DOCTYPE html><meta charset="utf-8"><title>Orbit Link preview</title>
<style>body{{background:#111214;color:#ececec;font:15px system-ui;margin:32px}}h1{{font-weight:600}}
ul{{list-style:none;padding:0}}li{{margin:6px 0;font-family:monospace}}.ok{{color:#4ade80}}.bad{{color:#ff5a5a}}
.v{{display:flex;gap:24px;align-items:flex-start;flex-wrap:wrap}}video{{max-height:80vh;max-width:100%;border:1px solid #2a2c30;border-radius:8px}}
figcaption{{color:#8d9096;margin-top:6px}}</style>
<h1>Orbit Link preview</h1><p style="color:#8d9096">{time.strftime('%Y-%m-%d %H:%M')} · {sh('git', 'log', '-1', '--format=%h %s', cwd=ROOT, capture_output=True, text=True).stdout}</p>
<ul>{rows}</ul><div class="v">{vids}</div>""")


def main():
    what = sys.argv[1] if len(sys.argv) > 1 else "record"
    if what == "_laptop":
        return laptop(sys.argv[2] if len(sys.argv) > 2 else None)
    if what == "_pages":
        return laptop(sys.argv[2], pages=True)
    if what == "laptop":
        return laptop()
    if what == "phone":
        view = shutil.which("scrcpy")  # shows the emulator's screen in a window, however it was started
        emulator(window=not view)
        phone_app()
        if view:
            subprocess.Popen([view, "-s", "emulator-5554", "--window-title", "Orbit Link preview (emulator)",
                              "--no-audio"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        print("The phone app is open in demo mode. Stop the emulator when done: adb -s emulator-5554 emu kill")
        return
    os.makedirs(OUT, exist_ok=True)
    checks = record_laptop(OUT)
    if os.path.exists(EMULATOR):
        checks += record_phone(OUT)
    else:
        checks.append(("Phone: skipped, no Android emulator found", False))
    page(OUT, checks)
    for name, ok in checks:
        print("✓" if ok else "✗", name)
    print("open", os.path.join(OUT, "index.html"))
    sys.exit(0 if all(ok for _, ok in checks) else 1)


if __name__ == "__main__":
    main()
