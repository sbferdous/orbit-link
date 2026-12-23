#!/usr/bin/env python3
"""The phone's screen in a window, through Orbit Link's own link: no wireless debugging, no adb.

The phone asks "Start now?" each time (Android's rule), then sends H.264; orbitd passes it here over its private
socket. Mouse and keyboard go back the same way and need "Control from the computer" in the phone app's settings.
  mirror.py [--max 1600] [--fps 60] [--stats]     --stats prints speed and delay once a second"""
import argparse
import json
import os
import sys
import time


# ---------------- pure helpers (covered by --selftest) ----------------
def to_phone(px, py, w, h, vw, vh):
    """A point in the w x h picture area -> 0..1 on the phone's screen, whose vw x vh picture is centred in it.
    None when the point is on the black border."""
    if min(w, h, vw, vh) <= 0:
        return None
    k = min(w / vw, h / vh)
    x, y = (px - (w - vw * k) / 2) / (vw * k), (py - (h - vh * k) / 2) / (vh * k)
    return (x, y) if 0 <= x <= 1 and 0 <= y <= 1 else None


def clamp(v):
    return min(1.0, max(0.0, v))


def selftest():
    assert to_phone(50, 100, 100, 200, 720, 1440) == (0.5, 0.5)
    assert to_phone(5, 100, 200, 200, 720, 1440) is None  # the border beside a portrait phone
    assert to_phone(50, 0, 200, 200, 720, 1440) == (0.0, 0.0)
    assert to_phone(1, 1, 0, 0, 720, 1440) is None
    assert clamp(-1) == 0 and clamp(2) == 1 and clamp(.3) == .3
    print("selftest ok")


if sys.argv[1:] == ["--selftest"]:
    selftest()
    sys.exit()

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

try:
    gi.require_version("Gst", "1.0")
    from gi.repository import Gst
except (ImportError, ValueError):  # Windows: h264.py decodes instead
    Gst = None

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))  # python -I leaves the script's folder out
import place  # noqa: E402
KEYS = {"Return": "enter", "KP_Enter": "enter", "BackSpace": "backspace", "Delete": "delete", "Tab": "tab", "Left": "left",
        "Right": "right", "Up": "up", "Down": "down", "Home": "linestart", "End": "lineend"}
DECODERS = ("avdec_h264", "openh264dec", "vah264dec", "vaapih264dec")


class Pictures:
    """Where the phone's pictures go: GStreamer when it has a GTK sink, else openh264 (h264.py)."""

    def __init__(self, win):
        self.win, self.pipe, self.dec = win, None, None
        if Gst:
            Gst.init(None)
            self.pipe = pipeline()
        if self.pipe:
            sink = self.pipe.get_by_name("sink")
            self.src = self.pipe.get_by_name("src")
            win.pic.set_paintable(sink.get_property("paintable"))
            sink.get_static_pad("sink").add_probe(Gst.PadProbeType.BUFFER, lambda *_: win.decoded() or Gst.PadProbeReturn.OK)
            bus = self.pipe.get_bus()
            bus.add_signal_watch()
            bus.connect("message::error", lambda _b, m: win.stopped(m.parse_error()[0].message))
            self.pipe.set_state(Gst.State.PLAYING)
            return
        import h264
        self.h264, self.dec = h264, h264.decoder()  # OSError or TypeError when there is no openh264 either

    def push(self, data):
        if self.pipe:
            return self.src.emit("push-buffer", Gst.Buffer.new_wrapped(data))
        pic = self.dec and self.dec.decode(data)
        if pic:
            self.win.pic.set_paintable(self.h264.texture(pic))
            self.win.decoded()

    def stop(self):
        if self.pipe:
            self.pipe.set_state(Gst.State.NULL)
        if self.dec:
            self.dec = self.dec.close()


def pipeline():
    dec = next((d for d in DECODERS if Gst.ElementFactory.find(d)), None)
    if not dec or not Gst.ElementFactory.find("gtk4paintablesink"):
        return None
    if dec == "avdec_h264":
        dec += " thread-type=slice"  # its default, one thread per picture, holds back several pictures
    import h264
    try:
        return Gst.parse_launch("appsrc name=src is-live=true format=time do-timestamp=true "
                                f"caps=video/x-h264,stream-format=byte-stream,alignment=au ! {h264.parser(Gst)}"
                                f"{dec} ! videoconvert ! gtk4paintablesink name=sink sync=false")
    except GLib.Error:  # a GStreamer without one of its basic parts: h264.decoder() may still do, or say what's missing
        return None


class Window(Adw.ApplicationWindow):
    def __init__(self, app, args):
        super().__init__(application=app, title="Phone", default_width=420, default_height=860)
        mon = Gdk.Display.get_default().get_monitors().get_item(0)
        if mon:  # a small laptop: the whole phone still fits above the taskbar
            h = min(860, mon.get_geometry().height - 90)
            self.set_default_size(h * 420 // 860, h)
        self.args, self.size, self.finger, self.out, self.pos = args, (0, 0), None, None, (0.5, 0.5)
        self.scroll_at, self.scroll_end = None, 0
        self.n = self.bytes = 0
        self.sent_at, self.delays, self.ages = 0, [], []  # for --stats
        self.pushed, self.shown, self.answer = 0, 0, 0

        bar = Adw.HeaderBar()
        for icon, tip, key in (("go-previous-symbolic", "Back (Esc or right click)", "back"),
                               ("go-home-symbolic", "Home (middle click)", "home"),
                               ("view-app-grid-symbolic", "Recent apps", "recents"),
                               ("go-down-symbolic", "Notifications", "shade")):
            b = Gtk.Button(icon_name=icon, tooltip_text=tip, focus_on_click=False)
            b.update_property([Gtk.AccessibleProperty.LABEL], [tip.split(" (")[0]])
            b.connect("clicked", lambda _b, k=key: self.send({"t": "nav", "k": k}))
            bar.pack_start(b)
        self.banner = Adw.Banner(title="To use the mouse and keyboard: Orbit Link on the phone → Settings → Control from the computer")
        self.pic = Gtk.Picture(content_fit=Gtk.ContentFit.CONTAIN, focusable=True, hexpand=True, vexpand=True)
        self.pic.update_property([Gtk.AccessibleProperty.LABEL], ["The phone's screen"])
        self.page = Adw.StatusPage(icon_name="phone-symbolic", title="Connecting…")
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.stack.add_named(self.page, "page")
        self.stack.add_named(self.pic, "live")
        view = Adw.ToolbarView(content=self.stack)
        view.add_top_bar(bar)
        view.add_top_bar(self.banner)
        self.set_content(view)
        self.controls()

        self.show = None
        try:
            self.show = Pictures(self)
        except (OSError, TypeError):
            return self.stopped("Needs GStreamer's GTK 4 and H.264 plugins. Orbit Link → Settings can install them")
        if args.stats:
            GLib.timeout_add_seconds(1, self.stats)
        place.connect(self.connected)

    # ---------------- the service's socket
    def connected(self, conn):
        self.conn = conn
        if not conn:
            return self.stopped("Orbit Link's background service isn't running")
        self.inp = Gio.DataInputStream.new(self.conn.get_input_stream())
        self.out = self.conn.get_output_stream()
        self.send({"t": "mirror", "max": self.args.max, "fps": self.args.fps})
        self.inp.read_line_async(GLib.PRIORITY_DEFAULT, None, self.greeted)

    def greeted(self, stream, res):  # every connection starts with a snapshot line; the window's name is in it
        try:
            w = str(json.loads(stream.read_line_finish_utf8(res)[0]).get("name") or "Phone").split()
            self.set_title(" ".join(w[:1] + w[2:] if len(w) > 1 and w[0].lower() == w[1].lower() else w))  # maker said twice
        except (GLib.Error, ValueError, TypeError):
            return self.stopped("Orbit Link's background service stopped")
        self.read(5, self.header)

    def read(self, n, then):
        def got(stream, res):
            try:
                data = stream.read_bytes_finish(res).get_data()
            except GLib.Error:
                data = b""
            if not data:
                return self.stopped("Orbit Link's background service closed the connection")
            parts.append(data)
            left = n - sum(map(len, parts))
            stream.read_bytes_async(left, GLib.PRIORITY_DEFAULT, None, got) if left else then(b"".join(parts))
        parts = []
        self.inp.read_bytes_async(n, GLib.PRIORITY_DEFAULT, None, got)

    def header(self, head):
        kind, n = head[:1], int.from_bytes(head[1:], "big")
        self.read(n, self.picture if kind == b"V" else self.event)

    def picture(self, data):
        self.n += 1
        self.bytes += len(data)
        self.pushed += 1
        age = int.from_bytes(data[:2], "big")  # ms from the phone's screen to leaving the phone
        self.ages.append(age)
        if self.sent_at and not self.answer and time.monotonic() - age / 1000 > self.sent_at:
            self.answer = self.pushed  # the first picture taken after the press
        self.show.push(data[2:])
        self.read(5, self.header)

    def event(self, data):
        e = json.loads(data)
        if e["state"] == "off":
            return self.stopped(e.get("why") or "Stopped")
        if e["state"] == "ask":
            self.page.set_title("Look at your phone")
            self.page.set_description("Allow sharing the screen there. If you don't see the question, tap Orbit Link's notification.")
        else:
            self.size = (e["w"], e["h"])
            self.stack.set_visible_child_name("live")
            self.pic.grab_focus()
            self.banner.set_revealed(not e.get("touch"))
        self.read(5, self.header)

    def send(self, m):
        if self.out:
            try:
                self.out.write_all((json.dumps(m) + "\n").encode(), None)
            except GLib.Error:
                self.out = None

    def stopped(self, why):
        if self.out:
            self.out = None
            self.conn.close_async(GLib.PRIORITY_DEFAULT, None, None)
        if self.show:
            self.show.stop()
        self.banner.set_revealed(False)
        self.page.set_title("Not showing the phone")
        self.page.set_description(why)
        self.stack.set_visible_child_name("page")
        if self.args.stats:
            print("stopped:", why, flush=True)

    def do_close_request(self):
        if self.out:
            self.out = None
            self.conn.close(None)  # this is what stops the capture on the phone
        if self.show:
            self.show.stop()
        return False

    # ---------------- mouse and keyboard
    def at(self, x, y):
        return to_phone(x, y, self.pic.get_width(), self.pic.get_height(), *self.size)

    def touch(self, a, x, y):
        if a == "down":
            self.sent_at, self.answer = time.monotonic(), 0
        self.send({"t": "touch", "a": a, "x": round(x, 4), "y": round(y, 4)})

    def controls(self):
        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self.press)
        drag.connect("drag-update", lambda g, dx, dy: self.drag(g, dx, dy, "move"))
        drag.connect("drag-end", lambda g, dx, dy: self.drag(g, dx, dy, "up"))
        self.pic.add_controller(drag)
        for button, key in ((3, "back"), (2, "home")):
            c = Gtk.GestureClick(button=button)
            c.connect("pressed", lambda _g, _n, _x, _y, k=key: self.send({"t": "nav", "k": k}))
            self.pic.add_controller(c)
        move = Gtk.EventControllerMotion()
        move.connect("motion", lambda _c, x, y: setattr(self, "pos", self.at(x, y)))
        self.pic.add_controller(move)
        wheel = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.BOTH_AXES)
        wheel.connect("scroll", self.scroll)
        self.pic.add_controller(wheel)
        keys = Gtk.EventControllerKey()
        im = Gtk.IMMulticontext()  # so Bangla and other input methods work
        im.set_client_widget(self.pic)
        im.connect("commit", lambda _i, s: self.send({"t": "type", "s": s}))
        keys.set_im_context(im)
        keys.connect("key-pressed", self.key)
        self.pic.add_controller(keys)

    def press(self, _g, x, y):
        self.pic.grab_focus()
        self.lift()
        self.finger = self.at(x, y)
        if self.finger:
            self.start = (x, y)
            self.touch("down", *self.finger)

    def drag(self, _g, dx, dy, a):
        if not self.finger:
            return
        k = min(self.pic.get_width() / self.size[0], self.pic.get_height() / self.size[1])
        x, y = (clamp(p + d / (k * s)) for p, d, s in zip(self.finger, (dx, dy), self.size))  # may leave the picture
        if a == "up":
            self.finger = None
        self.touch(a, x, y)

    def scroll(self, c, dx, dy):
        """A wheel turn is a finger put down under the pointer, dragged, and lifted once the wheel rests."""
        if self.finger or not (self.scroll_at or self.pos):
            return True
        step = .06 if c.get_unit() == Gdk.ScrollUnit.WHEEL else .002
        if not self.scroll_at:
            self.scroll_at = self.pos
            self.touch("down", *self.scroll_at)
        x, y = self.scroll_at[0] - dx * step, self.scroll_at[1] - dy * step
        self.scroll_at = (clamp(x), clamp(y))
        self.touch("move", *self.scroll_at)
        if self.scroll_end:
            GLib.source_remove(self.scroll_end)
        self.scroll_end = GLib.timeout_add(120, self.lift)
        if self.scroll_at != (x, y):  # reached the edge: lift, and the next turn starts again at the pointer
            GLib.source_remove(self.scroll_end)
            self.lift()
        return True

    def lift(self):
        if self.scroll_at:
            self.touch("up", *self.scroll_at)
        self.scroll_at, self.scroll_end = None, 0
        return False

    def key(self, _c, keyval, _code, state):
        name = Gdk.keyval_name(keyval) or ""
        if state & Gdk.ModifierType.CONTROL_MASK:
            if name in ("v", "V"):
                self.get_clipboard().read_text_async(None, self.paste)
                return True
            return False
        if name == "Escape":
            self.send({"t": "nav", "k": "back"})
        elif name in KEYS:
            self.send({"t": "type", "k": KEYS[name]})
        else:
            return False
        return True

    def paste(self, clipboard, res):
        try:
            text = clipboard.read_text_finish(res)
        except GLib.Error:
            return
        if text:
            self.send({"t": "type", "s": text[:5000]})

    # ---------------- --stats
    def decoded(self):
        self.shown += 1
        if self.answer and self.shown >= self.answer:  # mouse → phone → app redraws → encoded → here, decoded
            self.delays.append((time.monotonic() - self.sent_at) * 1000)
            self.sent_at = self.answer = 0

    def stats(self):
        if self.n:
            d = f" · press to picture {' '.join(f'{x:.0f}' for x in self.delays)} ms" if self.delays else ""
            print(f"{self.n} fps · {self.bytes * 8 / 1e6:.1f} Mbit/s · {self.size[0]}x{self.size[1]} · phone needs "
                  f"{sorted(self.ages)[len(self.ages) // 2]} ms a picture{d}", flush=True)
        self.n = self.bytes = 0
        self.delays, self.ages = [], []
        return True


def dress():
    """The main window's colours and font (its light or dark setting too)."""
    import orbit
    orbit.load_fonts()
    dark = {"light": Adw.ColorScheme.FORCE_LIGHT, "dark": Adw.ColorScheme.FORCE_DARK}.get(orbit.load_settings().get("mode"), Adw.ColorScheme.DEFAULT)
    sm = Adw.StyleManager.get_default()
    sm.set_color_scheme(dark)
    css = Gtk.CssProvider()
    css.load_from_string(orbit.style_css(sm.get_dark()))
    Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--max", type=int, default=1600)
    p.add_argument("--fps", type=int, default=60)
    p.add_argument("--stats", action="store_true")
    args = p.parse_args()
    app = Adw.Application(application_id="io.github.sbferdous.OrbitLink.Mirror", flags=Gio.ApplicationFlags.NON_UNIQUE)
    app.connect("startup", lambda _a: dress())
    app.connect("activate", lambda a: Window(a, args).present())
    app.run([])


if __name__ == "__main__":
    main()
