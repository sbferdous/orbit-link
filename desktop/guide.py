"""The setup guide (first run, or Settings → Setup guide) and the feature tour, for the Orbit Link window.

GuideMixin is mixed into the window class; it uses the window's own helpers (toast, settings, the pairing dialogs).
"""
import io
import os
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk  # noqa: E402

import system  # noqa: E402

run = tidy_name = None  # set by orbit.py (its non-blocking runner and phone-name tidier); avoids a circular import
PHONE_APP_URL = "https://github.com/sbferdous/orbit-link/releases/latest/download/orbit-link.apk"

# (page in the window, icon, title, text): what the tour shows, in order
TOUR = [
    ("home", "ph-device-mobile-symbolic", "Your phone, on this screen",
     "Home shows the phone as it is: battery, sound, storage and network. Notifications slide in on the phone "
     "drawing; click one to read it, reply or act on it."),
    ("home", "ph-image-symbolic", "Photos, clipboard and notes",
     "Browse the phone's gallery by photo or album and drag pictures straight into any app. What you copy on "
     "either side shows up in Clipboard, and Notes stay in sync with the phone."),
    ("messages", "ph-chat-circle-text-symbolic", "Calls and messages",
     "Read and send texts from the keyboard, see who called, and call back from the phone with one click."),
    ("apps", "ph-squares-four-symbolic", "Phone apps in windows",
     "Open any phone app in its own window here. Right-click an app to pin it, stop it or uninstall it, and drop "
     "an APK on the page to install it."),
    ("files", "ph-folder-simple-symbolic", "Files both ways",
     "Browse the phone's storage and copy files over, or drop files to send them to the phone. "
     "Share → Orbit Link on the phone sends things here."),
    ("webcam", "ph-webcam-symbolic", "The phone as a webcam",
     "A much better camera for video calls, with a live preview, lens, mirror, rotation and zoom."),
    ("home", "ph-desktop-symbolic", "A second screen",
     "On Sway, Hyprland and Mango, the phone becomes an extra monitor. Drag it to where it sits on your desk."),
    ("home", "ph-hand-pointing-symbolic", "The phone as a remote",
     "In the phone app: a touchpad and keyboard, media and volume, lock and sleep, your computer's apps, and "
     "your own command buttons."),
    ("home", "ph-coffee-symbolic", "Caffeine Mode",
     "Keeps this computer awake with the lid closed, can join the phone's hotspot when you leave, and lets it "
     "sleep when the battery runs low."),
]


def qr_texture(text):
    import qrcode
    buf = io.BytesIO()
    qrcode.make(text, border=2, box_size=6).save(buf, format="PNG")
    return Gdk.Texture.new_from_bytes(GLib.Bytes.new(buf.getvalue()))


def big_icon(name, size=56):
    return Gtk.Image(icon_name=name, pixel_size=size, css_classes=["dim-label"])


def heading(title, text=""):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    box.append(Gtk.Label(label=title, css_classes=["title-2"], wrap=True, justify=Gtk.Justification.CENTER))
    if text:
        box.append(Gtk.Label(label=text, css_classes=["dim-label"], wrap=True, justify=Gtk.Justification.CENTER,
                             max_width_chars=52))
    return box


class GuideMixin:
    # ---------- setup guide ----------
    def open_setup_guide(self, start="welcome"):
        d = Adw.Dialog(title="Set up Orbit Link", content_width=560, content_height=640)
        tv = Adw.ToolbarView()
        tv.add_top_bar(Adw.HeaderBar())
        stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT, vexpand=True)
        steps = []

        def page(name, *children, valign=Gtk.Align.CENTER):
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, valign=valign, margin_start=28,
                          margin_end=28, margin_top=12, margin_bottom=12)
            for c in children:
                box.append(c)
            stack.add_named(Gtk.ScrolledWindow(child=box, hscrollbar_policy=Gtk.PolicyType.NEVER), name)
            steps.append(name)
            return box

        logo = Gtk.Image(file=os.path.join(self_assets(), "io.github.sbferdous.OrbitLink.svg"), pixel_size=96)
        page("welcome", logo, heading("Welcome to Orbit Link",
                                      "Your Android phone and this computer, working as one: notifications, messages, "
                                      "photos, files, mirroring, a webcam, and the phone as a remote.\n\n"
                                      "Setting up takes about two minutes."))

        # this computer: checks with fixes
        self.g_sys = Gtk.Label(css_classes=["dim-label"], wrap=True, justify=Gtk.Justification.CENTER)
        self.g_list = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
        self.g_fixall = Gtk.Button(label="Fix everything", halign=Gtk.Align.CENTER, css_classes=["pill", "suggested-action"])
        self.g_fixall.connect("clicked", lambda *_: self.guide_fix_all())
        self.g_busy = Gtk.Label(css_classes=["dim-label"], wrap=True, visible=False)
        page("computer", heading("This computer"), self.g_sys, self.g_list, self.g_fixall, self.g_busy,
             valign=Gtk.Align.START)

        # the phone app
        qr = Gtk.Picture(paintable=qr_texture(PHONE_APP_URL), can_shrink=True, halign=Gtk.Align.CENTER,
                         width_request=200, height_request=200, css_classes=["qr"])
        link = Gtk.LinkButton(uri=PHONE_APP_URL, label="Or download it here", halign=Gtk.Align.CENTER)
        page("phone", heading("Get Orbit Link on your phone",
                              "Scan this with the phone's camera to download the app (Android 10 or newer). "
                              "Install it, open it, and allow what it asks for."), qr, link)

        # pairing
        self.g_pair_state = Gtk.Label(css_classes=["title-4"], wrap=True, justify=Gtk.Justification.CENTER)
        pair_btn = Gtk.Button(label="Show the pairing code", halign=Gtk.Align.CENTER, css_classes=["pill", "suggested-action"])
        pair_btn.connect("clicked", lambda *_: self.phone_pair_dialog())
        page("pair", big_icon("ph-qr-code-symbolic"),
             heading("Pair your phone", "In the phone app, tap Scan and point it at the code. Both need to be on "
                                        "the same Wi-Fi."), pair_btn, self.g_pair_state)

        # mirroring
        mirror_btn = Gtk.Button(label="Pair for mirroring…", halign=Gtk.Align.CENTER, css_classes=["pill"])
        mirror_btn.connect("clicked", lambda *_: self.pair_dialog(self.ph["ip"] or None, None))
        page("mirror", big_icon("ph-screencast-symbolic"),
             heading("Mirroring (optional)",
                     "To see the phone's screen, open its apps in windows and use it as a webcam, Orbit Link uses "
                     "Android's Wireless debugging, set up once:\n\n"
                     "1. On the phone: Settings → About phone → tap Build number 7 times.\n"
                     "2. Settings → System → Developer options → Wireless debugging: on.\n"
                     "3. Tap “Pair device with pairing code”, then click below and enter the code."), mirror_btn)

        tour_btn = Gtk.Button(label="Take the tour", halign=Gtk.Align.CENTER, css_classes=["pill", "suggested-action"])
        tour_btn.connect("clicked", lambda *_: (d.close(), self.open_tour()))
        page("done", big_icon("ph-check-circle-symbolic"),
             heading("All set", "You can run this guide again any time from Settings."), tour_btn)

        # back / step dots / next
        bar = Gtk.Box(spacing=12, margin_start=16, margin_end=16, margin_top=8, margin_bottom=14)
        back = Gtk.Button(label="Back")
        dots = Gtk.Label(css_classes=["dim-label"], hexpand=True)
        nxt = Gtk.Button(label="Next", css_classes=["suggested-action"])
        bar.append(back)
        bar.append(dots)
        bar.append(nxt)

        def go(name):
            stack.set_visible_child_name(name)
            i = steps.index(name)
            back.set_sensitive(i > 0)
            dots.set_label(" ".join("●" if j == i else "○" for j in range(len(steps))))
            nxt.set_label("Start using Orbit Link" if name == "done" else "Skip" if name == "mirror" else "Next")
            if name == "computer":
                self.guide_check()
            if name == "pair":
                self.guide_watch_pair(d)

        def step(delta):
            i = steps.index(stack.get_visible_child_name()) + delta
            if i >= len(steps):
                self.save("setup_done", True)
                return d.close()
            go(steps[max(0, i)])
        back.connect("clicked", lambda *_: step(-1))
        nxt.connect("clicked", lambda *_: step(1))
        d.connect("closed", lambda *_: self.save("setup_done", True))
        go(start)

        tv.set_content(stack)
        tv.add_bottom_bar(bar)
        d.set_child(tv)
        d.present(self)

    def guide_check(self):
        """Run the checks off the main thread (some probe the firewall or GStreamer), then list them."""
        self.g_sys.set_label("Looking at this computer…")

        def work():
            desc, found = system.describe(), system.checks()
            GLib.idle_add(self.guide_render, desc, found)
        threading.Thread(target=work, daemon=True).start()

    def guide_render(self, desc, found):
        self.g_checks = found
        self.g_sys.set_label(desc + ("\nThis system can't install packages directly (rpm-ostree); use the Flatpak "
                                     "or a toolbox for the missing parts." if system.immutable() else ""))
        self.g_list.remove_all()
        for c in found:
            row = Adw.ActionRow(title=c["title"], subtitle=c["detail"])
            icon, cls = {True: ("ph-check-circle-symbolic", "ok"), False: ("ph-x-circle-symbolic", "bad"),
                         None: ("ph-info-symbolic", "dim-label")}[c["ok"]]
            row.add_prefix(Gtk.Image(icon_name=icon, css_classes=[cls]))
            if c["ok"] is False and c["need"] != "required":
                row.set_subtitle(c["detail"] + " · optional")
            if c["fix"]:
                b = Gtk.Button(label="Pair" if c["fix"]["kind"] == "pair" else "Fix", valign=Gtk.Align.CENTER)
                b.connect("clicked", lambda _b, c=c: self.guide_fix([c]))
                row.add_suffix(b)
            self.g_list.append(row)
        fixable = [c for c in found if c["fix"] and c["fix"]["kind"] != "pair"]
        self.g_fixall.set_visible(bool(fixable))
        self.g_fixall.set_label(f"Fix everything ({len(fixable)})")
        return False

    def guide_fix_all(self):
        self.guide_fix([c for c in getattr(self, "g_checks", []) if c["fix"] and c["fix"]["kind"] != "pair"])

    def guide_fix(self, items):
        """Root fixes in one password prompt; then the service and the scrcpy download; then check again."""
        fixes = [c["fix"] for c in items]
        if any(f["kind"] == "pair" for f in fixes):
            return self.phone_pair_dialog()
        self.g_fixall.set_sensitive(False)
        self.g_busy.set_visible(True)
        todo = []
        root = system.fix_all_argv(fixes)
        if root:
            todo.append(("Installing and setting up… (enter your password when asked)", root))
        if any(f["kind"] == "service" for f in fixes):
            todo.append(("Starting the background service…", system.fix_argv({"kind": "service"})))
        want_scrcpy = any(f["kind"] == "scrcpy" for f in fixes)

        def finish(msg=None):
            self.g_busy.set_visible(bool(msg))
            self.g_busy.set_label(msg or "")
            self.g_fixall.set_sensitive(True)
            self.guide_check()

        def scrcpy_then_finish():
            if not want_scrcpy:
                return finish()

            def work():
                ok, msg = system.download_scrcpy(lambda t: GLib.idle_add(self.g_busy.set_label, t))
                GLib.idle_add(finish, None if ok else msg)
            threading.Thread(target=work, daemon=True).start()

        def next_cmd(_ok=True, out=""):
            if not _ok and out:
                self.toast(out.strip().splitlines()[-1][:160] if out.strip() else "That didn't work")
            if not todo:
                return scrcpy_then_finish()
            label, argv = todo.pop(0)
            self.g_busy.set_label(label)
            run(argv, next_cmd)
        next_cmd()

    def guide_watch_pair(self, dialog):
        if getattr(dialog, "watching", False):
            return
        dialog.watching = True
        dialog.connect("closed", lambda *_: setattr(dialog, "watching", False))

        def tick():
            if not dialog.watching:
                return False
            if self.ph.get("online"):
                self.g_pair_state.set_label(f"✓ Connected to {tidy_name(self.ph.get('name')) or 'your phone'}")
            else:
                self.g_pair_state.set_label("Waiting for the phone…")
            return True
        tick()
        GLib.timeout_add_seconds(1, tick)

    # ---------- feature tour ----------
    def open_tour(self):
        d = Adw.Dialog(title="What Orbit Link can do", content_width=560, content_height=520)
        tv = Adw.ToolbarView()
        tv.add_top_bar(Adw.HeaderBar())
        car = Adw.Carousel(vexpand=True, allow_scroll_wheel=True)
        for i, (page, icon, title, text) in enumerate(TOUR):
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, valign=Gtk.Align.CENTER, hexpand=True,
                          margin_start=36, margin_end=36)
            box.append(Gtk.Image(icon_name=icon, pixel_size=64, css_classes=["accent"]))
            box.append(heading(title, text))
            show = Gtk.Button(label="Show me", halign=Gtk.Align.CENTER, css_classes=["pill"])
            show.connect("clicked", lambda _b, p=page: (d.close(), self.show_page(p)))
            box.append(show)
            car.append(box)
        bar = Gtk.Box(spacing=12, margin_start=16, margin_end=16, margin_top=8, margin_bottom=14)
        prev = Gtk.Button(icon_name="ph-arrow-left-symbolic", tooltip_text="Previous")
        nxt = Gtk.Button(label="Next", css_classes=["suggested-action"])
        bar.append(prev)
        bar.append(Adw.CarouselIndicatorDots(carousel=car, hexpand=True))
        bar.append(nxt)

        def move(delta):
            i = round(car.get_position()) + delta
            if i >= len(TOUR):
                return d.close()
            car.scroll_to(car.get_nth_page(max(0, i)), True)

        def moved(*_):
            i = round(car.get_position())
            prev.set_sensitive(i > 0)
            nxt.set_label("Done" if i == len(TOUR) - 1 else "Next")
        prev.connect("clicked", lambda *_: move(-1))
        nxt.connect("clicked", lambda *_: move(1))
        car.connect("page-changed", moved)
        moved()
        tv.set_content(car)
        tv.add_bottom_bar(bar)
        d.set_child(tv)
        d.present(self)


def self_assets():
    return os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "assets")
