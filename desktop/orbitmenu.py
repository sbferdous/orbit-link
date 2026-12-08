#!/usr/bin/env python3
"""The orbit menu: tap the device model and your other devices swoop in around it on a tilted orbit.

Prototype. `python3 orbitmenu.py --demo` opens it with sample devices; `--record DIR` renders a
scripted run frame by frame (30 fps PNGs) for a video; `--selftest` checks the motion maths.
Everything is drawn here (no images), in the Graphite palette, and moved by damped springs.
"""
import math
import os
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Graphene", "1.0")
gi.require_version("Gsk", "4.0")
from gi.repository import Adw, Gdk, Gio, GLib, Graphene, Gsk, Gtk, Pango  # noqa: E402

TILT = 0.38      # orbits are circles seen from above at an angle: height = width × TILT
LIFT = 60        # the orbits' centre sits this far below the sun, so it stands on its system
YEAR = 24.0      # seconds for the innermost planet to go round once; outer ones are slower (Kepler)


class Spring:
    """A damped spring from `frm` to `to`, started at time t0 (seconds) with velocity v0.

    Closed form, so any moment can be computed exactly: the same run renders the same frames.
    """

    def __init__(self, frm, to, t0, v0=0.0, w=15.0, z=0.8):
        self.frm, self.to, self.t0, self.v0, self.w, self.z = frm, to, t0, v0, w, z

    def value(self, t):
        dt = t - self.t0
        if dt <= 0:
            return self.frm
        x0, w, z = self.frm - self.to, self.w, self.z
        wd = w * math.sqrt(1 - z * z)
        e = math.exp(-z * w * dt)
        return self.to + e * (x0 * math.cos(wd * dt) + (self.v0 + z * w * x0) / wd * math.sin(wd * dt))

    def velocity(self, t):
        return (self.value(t + 1e-4) - self.value(t)) / 1e-4

    def done(self, t):
        dt = t - self.t0
        wd = self.w * math.sqrt(1 - self.z * self.z)
        reach = abs(self.frm - self.to) + abs(self.v0) / wd
        return dt > 0 and math.exp(-self.z * self.w * dt) * reach < 1e-3


def orbit_speed(i, n):
    """Radians per second for planet i of n: Kepler's third law, so inner planets lap the outer ones."""
    r = 1 + i * 0.55
    return 2 * math.pi / YEAR / r ** 1.5


def start_angle(i):
    """Spread the planets out (golden angle), so they never start lined up."""
    return math.pi / 2 + i * 2.39996


def rgba(hexstr, alpha=1.0):
    c = Gdk.RGBA()
    c.parse(hexstr)
    c.alpha *= alpha
    return c


# init() returns a second handle to the same memory; keep the first, or Python frees it underneath us
def rect(x, y, w, h):
    r = Graphene.Rect()
    r.init(x, y, w, h)
    return r


def rounded(x, y, w, h, radius):
    rr = Gsk.RoundedRect()
    rr.init_from_rect(rect(x, y, w, h), radius)
    return rr


def point(x, y):
    p = Graphene.Point()
    p.init(x, y)
    return p


# drawn sizes at scale 1, centred on (0, 0)
SIZE = {"phone": (66, 142), "laptop": (152, 104), "desktop": (150, 118)}


def draw_device(snap, kind, pal, screen=None, lift=0.0):
    """One device model, centred on the origin. `screen` is an optional Gdk.Texture for its display."""
    shadow = rgba("#000000", 0.28 + 0.22 * lift)
    blur, drop = 18 + 22 * lift, 8 + 10 * lift
    if kind == "phone":
        w, h = SIZE["phone"]
        body = rounded(-w / 2, -h / 2, w, h, 14)
        snap.append_outset_shadow(body, shadow, 0, drop, 0, blur)
        snap.push_rounded_clip(body)
        snap.append_color(rgba("#0b0c0d"), rect(-w / 2, -h / 2, w, h))
        snap.pop()
        rim(snap, body, pal)
        glass = rounded(-w / 2 + 3, -h / 2 + 3, w - 6, h - 6, 11.5)
        snap.push_rounded_clip(glass)
        fill_screen(snap, -w / 2 + 3, -h / 2 + 3, w - 6, h - 6, pal, screen)
        snap.pop()
        snap.push_rounded_clip(rounded(-2.5, -h / 2 + 8, 5, 5, 2.5))  # punch-hole camera
        snap.append_color(rgba("#000000"), rect(-2.5, -h / 2 + 8, 5, 5))
        snap.pop()
        return
    if kind == "laptop":
        lw, lh, bh = 150, 96, 8
        lid = rounded(-lw / 2, -SIZE["laptop"][1] / 2, lw, lh, 9)
        base_y = -SIZE["laptop"][1] / 2 + lh
        snap.append_outset_shadow(rounded(-lw / 2 - 6, base_y, lw + 12, bh, 4), shadow, 0, drop * 0.6, 0, blur)
        snap.append_outset_shadow(lid, rgba("#000000", 0.18 + 0.12 * lift), 0, drop * 0.5, 0, blur)
        snap.push_rounded_clip(lid)
        snap.append_color(rgba(pal["body"]), lid.bounds)
        snap.pop()
        rim(snap, lid, pal)
        snap.push_rounded_clip(rounded(-lw / 2 + 5, -SIZE["laptop"][1] / 2 + 5, lw - 10, lh - 12, 5))
        fill_screen(snap, -lw / 2 + 5, -SIZE["laptop"][1] / 2 + 5, lw - 10, lh - 12, pal, screen)
        snap.pop()
        deck = rounded(-lw / 2 - 6, base_y, lw + 12, bh, 4)  # keyboard deck, a little wider than the lid
        snap.push_rounded_clip(deck)
        snap.append_color(rgba(pal["deck"]), deck.bounds)
        snap.append_color(rgba("#000000", 0.25), rect(-14, base_y, 28, 2.5))  # finger notch
        snap.pop()
        return
    # desktop: a monitor on a stand
    mw, mh = 150, 92
    top = -SIZE["desktop"][1] / 2
    mon = rounded(-mw / 2, top, mw, mh, 8)
    snap.append_color(rgba(pal["deck"]), rect(-6, top + mh, 12, 18))  # neck
    foot = rounded(-34, top + mh + 16, 68, 6, 3)
    snap.append_outset_shadow(foot, shadow, 0, drop * 0.5, 0, blur * 0.6)
    snap.push_rounded_clip(foot)
    snap.append_color(rgba(pal["deck"]), foot.bounds)
    snap.pop()
    snap.append_outset_shadow(mon, rgba("#000000", 0.22 + 0.18 * lift), 0, drop * 0.6, 0, blur)
    snap.push_rounded_clip(mon)
    snap.append_color(rgba(pal["body"]), mon.bounds)
    snap.pop()
    rim(snap, mon, pal)
    snap.push_rounded_clip(rounded(-mw / 2 + 5, top + 5, mw - 10, mh - 10, 4))
    fill_screen(snap, -mw / 2 + 5, top + 5, mw - 10, mh - 10, pal, screen)
    snap.pop()


def rim(snap, rr, pal):
    w = 1.0
    snap.append_border(rr, [w] * 4, [rgba(pal["rim"])] * 4)


def fill_screen(snap, x, y, w, h, pal, screen):
    if isinstance(screen, Gdk.Texture):
        sw, sh = screen.get_width(), screen.get_height()
        k = max(w / sw, h / sh)  # cover, like the real wallpaper
        snap.append_texture(screen, rect(x + (w - sw * k) / 2, y + (h - sh * k) / 2, sw * k, sh * k))
    elif isinstance(screen, str):  # a plain colour stands in for a wallpaper
        snap.append_color(rgba(screen), rect(x, y, w, h))
    else:
        snap.append_color(rgba(pal["screen"]), rect(x, y, w, h))


class OrbitMenu(Gtk.Widget):
    """A small solar system over its parent: the device the card shows is the sun, every other device a
    planet on its own orbit, always slowly going round. open() it from the card's model; on_choose(device)
    is called with the planet picked (or None when closed).

    devices: dicts with name, kind (phone|laptop|desktop), online (bool), status (text), screen (a
    Gdk.Texture wallpaper, a colour string, or None). current: the device drawn as the sun.
    """

    def __init__(self, palette, on_choose=None, clock=None):
        super().__init__(focusable=True, can_target=False, overflow=Gtk.Overflow.HIDDEN)
        self.pal, self.on_choose = palette, on_choose
        self.clock = clock  # recordings pass a fake clock; live runs use the frame clock
        self.devices, self.current, self.origin = [], None, (0.0, 0.0, 1.0)
        t = self.now()
        self.open_s = Spring(0, 0, t)
        self.t_open = t
        self.spin = 0.0        # extra turn added by dragging, shared by every planet
        self.spin_v = 0.0      # what a flick leaves behind; it fades back to the normal pace
        self.spin_t = t
        self.sel = 0           # the planet with its details shown (hover, arrows)
        self.chosen = None
        self.hits = []
        self.tick_id = 0
        self.dragging = False
        self.motion = Gtk.Settings.get_default().get_property("gtk-enable-animations")

        click = Gtk.GestureClick()
        click.connect("released", self.on_click)
        self.add_controller(click)
        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self.on_drag_begin)
        drag.connect("drag-update", self.on_drag_update)
        drag.connect("drag-end", self.on_drag_end)
        self.add_controller(drag)
        hover = Gtk.EventControllerMotion()
        hover.connect("motion", self.on_hover)
        self.add_controller(hover)
        scroll = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.BOTH_AXES | Gtk.EventControllerScrollFlags.DISCRETE)
        scroll.connect("scroll", lambda _c, dx, dy: self.select(1 if (dy or dx) > 0 else -1) or True)
        self.add_controller(scroll)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.on_key)
        self.add_controller(keys)

    # ---- time and animation ----
    def now(self):
        if self.clock:
            return self.clock()
        fc = self.get_frame_clock()
        return fc.get_frame_time() / 1e6 if fc else GLib.get_monotonic_time() / 1e6

    def spring(self, frm, to, w=15.0, z=0.8):
        if not self.motion:  # "reduce motion": no swoop
            return Spring(to, to, self.now())
        return Spring(frm, to, self.now(), 0.0, w, z)

    def animate(self):
        if not self.tick_id and not self.clock:
            self.tick_id = self.add_tick_callback(self.on_tick)
        self.queue_draw()

    def on_tick(self, *_):
        t = self.now()
        self.queue_draw()
        # planets keep turning while the menu is open, so ticking only stops once it has closed
        if not self.is_open and self.open_s.done(t):
            self.tick_id = 0
            self.settled(t)
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def settled(self, t):
        if self.get_can_target():
            self.set_can_target(False)
            chosen, self.chosen = self.chosen, None
            if self.on_choose:
                self.on_choose(chosen)

    @property
    def is_open(self):
        return self.open_s.to == 1

    def angle(self, i, t):
        """Where planet i is now: its own steady orbit, plus whatever the user has spun."""
        if self.motion:
            dt = t - self.spin_t
            self.spin += self.spin_v * (1 - math.exp(-3 * dt)) / 3  # a flick coasts, then fades
            self.spin_v *= math.exp(-3 * dt)
            self.spin_t = t
        run = (t - self.t_open) if self.motion else 0.0
        return start_angle(i) + orbit_speed(i, len(self.devices)) * run + self.spin

    # ---- what callers use ----
    def open(self, devices, current, origin):
        """origin: (x, y, scale) of the card's model in this widget's coordinates, to lift it from there."""
        self.devices, self.current, self.origin, self.chosen = devices, current, origin, None
        self.sel = 0
        self.t_open = self.spin_t = self.now()
        self.spin, self.spin_v = 0.0, 0.0
        self.open_s = self.spring(self.open_s.value(self.now()), 1, w=11.0, z=0.8)
        self.set_can_target(True)
        self.grab_focus()
        self.animate()

    def close(self, chosen=None):
        if not self.is_open:
            return
        self.chosen = chosen
        self.open_s = self.spring(self.open_s.value(self.now()), 0, w=15.0, z=0.92)
        self.animate()

    def select(self, d):
        if self.is_open and self.devices:
            self.sel = (self.sel + d) % len(self.devices)
            self.queue_draw()

    def pick(self, i):
        """Planet i becomes the sun: it glides into the card while the rest of the system folds away."""
        self.close(self.devices[i])

    # ---- input ----
    def hit(self, x, y):
        for (rx, ry, rw, rh), i in reversed(self.hits):  # nearest planet first
            if rx <= x <= rx + rw and ry <= y <= ry + rh:
                return i
        return None

    def on_hover(self, _c, x, y):
        i = self.hit(x, y)
        if i is not None and i != self.sel:
            self.sel = i
            self.queue_draw()
        self.set_cursor(Gdk.Cursor.new_from_name("pointer" if i is not None else "default"))

    def on_click(self, _g, _n, x, y):
        if self.dragging or not self.is_open:
            return
        i = self.hit(x, y)
        self.pick(i) if i is not None else self.close()

    def on_drag_begin(self, _g, x, y):
        self.dragging = False
        self.drag_last = (self.now(), 0.0)

    def on_drag_update(self, _g, dx, _dy):
        if not self.dragging and abs(dx) < 6:
            return  # a tap, not a spin
        self.dragging = True
        t = self.now()
        step = (dx - self.drag_last[1]) / self.radius(0)[0] * -1.2  # the system turns under the finger
        self.angle(0, t)  # settle the coasting spin up to now
        self.spin += step
        self.spin_v = step / max(t - self.drag_last[0], 1 / 240) * 0.6
        self.drag_last = (t, dx)
        self.animate()

    def on_drag_end(self, *_):
        GLib.idle_add(lambda: setattr(self, "dragging", False))  # the click after a drag is not a pick

    def on_key(self, _c, keyval, _code, _state):
        if keyval in (Gdk.KEY_Right, Gdk.KEY_Down, Gdk.KEY_Tab):
            self.select(1)
        elif keyval in (Gdk.KEY_Left, Gdk.KEY_Up):
            self.select(-1)
        elif keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_space) and self.devices:
            self.pick(self.sel)
        elif keyval == Gdk.KEY_Escape:
            self.close()
        else:
            return False
        return True

    # ---- drawing ----
    def centre(self):
        return self.get_width() / 2, self.get_height() * 0.42

    def radius(self, i):
        """Orbit i's half-width and half-height: the first clears the sun, the last nearly fills the width."""
        n = max(len(self.devices), 1)
        inner = 240.0
        outer = max(inner + 40, min(self.get_width() * 0.46, 600))
        rx = inner + (outer - inner) * (i / (n - 1) if n > 1 else 0)
        return rx, rx * TILT

    def do_snapshot(self, snap):
        t = self.now()
        p = self.open_s.value(t)  # 0 closed … 1 open; overshoots a little, which is the swoop
        if p <= 0.001 and not self.is_open:
            return
        W, H = self.get_width(), self.get_height()
        cx, cy = self.centre()
        oy = cy + LIFT
        a = max(0.0, min(1.0, p))
        snap.append_color(rgba(self.pal["bg"], 0.96 * a), rect(0, 0, W, H))

        planets = []
        for i, d in enumerate(self.devices):
            # each planet rides out on its own slightly later spring: they arrive one after another
            pi_ = Spring(0, 1, self.open_s.t0 + 0.05 * i, 0, 11.0, 0.74).value(t) if self.is_open else p
            pi_ = max(-0.2, pi_)
            rx, ry = self.radius(i)
            ang = self.angle(i, t) - (1 - pi_) * 1.8  # sweep out along the orbit, not straight out
            r = max(0.0, pi_)
            x, y = cx + rx * r * math.cos(ang), oy + ry * r * math.sin(ang)
            depth = (math.sin(ang) + 1) / 2  # 1 nearest the viewer, 0 behind the sun
            scale = (0.50 + 0.32 * depth) * (0.35 + 0.65 * max(0.0, min(1.0, pi_)))
            alpha = (0.45 + 0.55 * depth) * max(0.0, min(1.0, pi_ * 1.4))
            if d is self.chosen:  # the pick glides into the card while the system folds away
                q = 1 - a
                ox, oy_, os_ = self.origin
                x, y = x + (ox - x) * q, y + (oy_ - y) * q
                scale += (os_ - scale) * q
                alpha, depth = 1.0, 2.0
            planets.append((depth, i, d, x, y, scale, alpha))

        self.hits = []
        for i in range(len(self.devices)):  # far halves of every orbit, behind the sun
            self.draw_orbit(snap, i, cx, oy, a, back=True)
        planets.sort(key=lambda it: it[0])
        for it in planets:
            if it[0] < 0.5:
                self.draw_planet(snap, *it)
        self.draw_sun(snap, p, cx, cy)
        for i in range(len(self.devices)):  # near halves, in front of it
            self.draw_orbit(snap, i, cx, oy, a, back=False)
        for it in planets:
            if it[0] >= 0.5:
                self.draw_planet(snap, *it)
        for it in planets:  # names last, so no planet covers one
            self.draw_name(snap, *it, a)
        if self.devices and self.chosen is None:
            self.text(snap, "drag to spin · click a device to switch · esc to close", f"{self.pal['sans']} 10",
                      self.pal["faint"], a * 0.9, cx, H - 34)

    def draw_orbit(self, snap, i, cx, cy, a, back):
        rx, ry = self.radius(i)
        rx, ry = rx * a, ry * a  # orbits grow out with the opening
        if rx < 1:
            return
        b = Gsk.PathBuilder.new()
        span = range(0, 97) if back else range(96, 193)  # back half: the top of the ellipse
        for k in span:
            ang = math.pi + k * math.pi / 96
            px, py = cx + rx * math.cos(ang), cy + ry * math.sin(ang)
            b.move_to(px, py) if k == span.start else b.line_to(px, py)
        on = self.devices[i].get("online", True)
        strength = (0.06 if back else 0.11) * (1.0 if on else 0.6) * (1.6 if i == self.sel else 1.0)
        snap.append_stroke(b.to_path(), Gsk.Stroke.new(1.2), rgba(self.pal["ink"], strength * a))

    def draw_planet(self, snap, depth, i, d, x, y, scale, alpha):
        if scale <= 0.02 or alpha <= 0.01:
            return
        w, h = SIZE[d["kind"]]
        snap.save()
        snap.push_opacity(min(1.0, alpha) * (1.0 if d.get("online", True) else 0.55))
        snap.translate(point(x, y))
        snap.scale(scale, scale)
        draw_device(snap, d["kind"], self.pal, d.get("screen"), lift=min(1.0, max(0.0, depth - 0.4)) * 0.6)
        snap.pop()
        snap.restore()
        self.hits.append(((x - w * scale / 2, y - h * scale / 2, w * scale, h * scale), i))

    def draw_name(self, snap, depth, i, d, x, y, scale, alpha, a):
        if self.chosen is not None or alpha <= 0.05:
            return
        top = y + SIZE[d["kind"]][1] * scale / 2 + 8
        on = d.get("online", True)
        if i != self.sel:
            self.text(snap, d["name"], f"{self.pal['sans']} 10", self.pal["muted"], min(1.0, alpha) * 0.8 * a, x, top)
            return
        self.text(snap, d["name"], f"{self.pal['sans']} Bold 13", self.pal["ink"], a, x, top)
        state = d.get("status") or ("online" if on else "away")
        w = self.text(snap, state, f"{self.pal['mono']} 9", self.pal["muted"], a, x + 7, top + 20)
        dot, lx = 6, x + 7 - w / 2 - 12
        col = self.pal["ok"] if on else self.pal["faint"]  # colour only for a real state
        snap.push_rounded_clip(rounded(lx, top + 25, dot, dot, dot / 2))
        snap.append_color(rgba(col, a), rect(lx, top + 25, dot, dot))
        snap.pop()

    def draw_sun(self, snap, p, cx, cy):
        """The device the card shows: lifted off the card into the middle of its system."""
        if not self.current:
            return
        q = max(0.0, min(1.0, p))
        ox, oy, os_ = self.origin
        x, y = ox + (cx - ox) * p, oy + (cy - oy) * p
        s = os_ + (1.45 - os_) * p
        snap.save()
        snap.push_opacity(1.0 if self.chosen is None else q)  # gives way when a planet is picked
        snap.translate(point(x, y))
        snap.scale(s, s)
        draw_device(snap, self.current["kind"], self.pal, self.current.get("screen"), lift=q)
        snap.pop()
        snap.restore()

    def text(self, snap, s, font, color, a, cx, y):
        lay = self.create_pango_layout(s)
        lay.set_font_description(Pango.FontDescription.from_string(font))
        w, _h = lay.get_pixel_size()
        snap.save()
        snap.translate(point(cx - w / 2, y))
        snap.append_layout(lay, rgba(color, a))
        snap.restore()
        return w


class ModelCard(Gtk.Widget):
    """The card's device model (demo only; the app has its own live phone)."""

    def __init__(self, pal, device, scale):
        super().__init__(width_request=int(SIZE[device["kind"]][0] * scale), height_request=int(SIZE[device["kind"]][1] * scale) + 20)
        self.pal, self.device, self.k = pal, device, scale

    def do_snapshot(self, snap):
        snap.save()
        snap.translate(point(self.get_width() / 2, self.get_height() / 2))
        snap.scale(self.k, self.k)
        draw_device(snap, self.device["kind"], self.pal, self.device.get("screen"))
        snap.restore()


SAMPLE = [
    {"name": "Pixel 8", "kind": "phone", "online": True, "status": "online · 81%", "screen": "#3d4a5c"},
    {"name": "Living room PC", "kind": "desktop", "online": True, "status": "online · idle", "screen": "#4a3f3a"},
    {"name": "ThinkPad", "kind": "laptop", "online": True, "status": "online · in use", "screen": "#2f4a44"},
    {"name": "Work phone", "kind": "phone", "online": False, "status": "away · seen 2 h ago", "screen": "#44405a"},
    {"name": "Studio Mac", "kind": "laptop", "online": False, "status": "away · seen yesterday", "screen": "#4d4636"},
]


def palette(dark):
    here = os.path.dirname(os.path.realpath(__file__))
    sys.path.insert(0, here)
    from orbit import LOOK
    p = dict(LOOK["dark" if dark else "light"], sans=LOOK["sans"], mono=LOOK["mono"])
    p.update(body="#2a2c30" if dark else "#c9c8c2", deck="#34363b" if dark else "#b9b8b2",
             screen="#0d0e10" if dark else "#17181a", rim="#3a3d42" if dark else "#a9a8a2")
    return p


def demo(record=None):
    # NON_UNIQUE: a recording must not hand itself to a demo that is already open
    app = Adw.Application(application_id="io.github.sbferdous.OrbitLink.MenuDemo",
                          flags=Gio.ApplicationFlags.NON_UNIQUE if record else Gio.ApplicationFlags.DEFAULT_FLAGS)
    fake = {"t": 0.0}

    def activate(app):
        dark = Adw.StyleManager.get_default().get_dark()
        pal = palette(dark)
        win = Adw.ApplicationWindow(application=app, default_width=1200, default_height=780, title="Orbit menu")
        overlay = Gtk.Overlay()
        stage = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER,
                        spacing=12)
        devices = [dict(d) for d in SAMPLE]
        state = {"current": devices[0]}
        card = ModelCard(pal, state["current"], 1.75)
        name = Gtk.Label(label=state["current"]["name"], css_classes=["title-3"])
        hint = Gtk.Label(label="click the phone", css_classes=["dim-label", "caption"])
        stage.append(card)
        stage.append(name)
        stage.append(hint)
        bg = Gtk.Box(css_classes=["view"], hexpand=True, vexpand=True)
        bg.append(Gtk.Box(hexpand=True))
        bg.append(stage)
        bg.append(Gtk.Box(hexpand=True))
        overlay.set_child(bg)

        def chosen(d):
            card.set_opacity(1)
            if d is None:
                return
            state["current"] = d
            card.device = d
            sw, sh = SIZE[d["kind"]]
            card.set_size_request(int(sw * 1.75), int(sh * 1.75) + 20)
            card.queue_draw()
            name.set_label(d["name"])
            hint.set_label(f"click the {d['kind']}")

        menu = OrbitMenu(pal, chosen, clock=(lambda: fake["t"]) if record else None)
        if record:
            menu.motion = True  # recordings show the motion even if this desktop turns animations off
        overlay.add_overlay(menu)

        def open_menu(*_):
            ok, b = card.compute_bounds(menu)
            ox, oy = (b.get_x() + b.get_width() / 2, b.get_y() + b.get_height() / 2) if ok else menu.centre()
            others = [d for d in devices if d is not state["current"]]
            card.set_opacity(0)  # the model leaves the card; the menu draws it from here on
            menu.open(others, state["current"], (ox, oy, 1.75))

        tap = Gtk.GestureClick()
        tap.connect("released", open_menu)
        card.add_controller(tap)
        card.set_cursor(Gdk.Cursor.new_from_name("pointer"))
        win.set_content(overlay)
        win.present()
        if record:
            GLib.timeout_add(2500, lambda: run_script(win, menu, open_menu, record, fake) and False)

    app.connect("activate", activate)
    app.run([])


def run_script(win, menu, open_menu, out, fake, fps=30):
    """A scripted visit, rendered frame by frame against a fake clock: open, turn, turn back, pick."""
    os.makedirs(out, exist_ok=True)
    script = [(0.5, None), (0.0, open_menu), (2.4, None), (0.0, lambda: menu.select(1)), (1.0, None),
              (0.0, lambda: menu.select(1)), (1.2, None), (0.0, lambda: menu.pick(menu.sel)), (1.3, None)]
    frames = []  # one entry per frame: the action to run first (or None)
    for hold, act in script:
        if act:
            frames.append(act)
        else:
            frames += [None] * round(hold * fps)
    st = {"n": 0}

    def tick():
        if not frames:
            print(f"{st['n']} frames in {out}")
            win.get_application().quit()
            return False
        act = frames.pop(0)
        if act:
            act()
            return True  # let the action's first frame lay out before capturing
        if menu.open_s.to == 0 and menu.get_can_target() and menu.open_s.done(fake["t"]):
            menu.settled(fake["t"])
        snap = Gtk.Snapshot()
        Gtk.WidgetPaintable(widget=win).snapshot(snap, win.get_width(), win.get_height())
        node = snap.to_node()
        if node is None:  # not drawn yet: try this frame again next tick, the clock waits
            frames.insert(0, None)
            menu.queue_draw()
            return True
        win.get_renderer().render_texture(node, None).save_to_png(os.path.join(out, f"{st['n']:04d}.png"))
        st["n"] += 1
        fake["t"] += 1 / fps
        menu.queue_draw()
        return True

    GLib.timeout_add(16, tick)


def selftest():
    s = Spring(0, 1, 0)
    assert s.value(-1) == 0 and abs(s.value(3) - 1) < 1e-3 and s.done(3) and not s.done(0.05)
    assert max(s.value(k / 100) for k in range(100)) > 1.0, "a slight overshoot is the swoop"
    assert orbit_speed(0, 5) > orbit_speed(1, 5) > orbit_speed(4, 5) > 0, "inner planets are faster"
    assert abs(orbit_speed(0, 5) * YEAR - 2 * math.pi) < 1e-9
    v = Spring(0, 1, 0, v0=5).velocity(0.0)
    assert 4.5 < v < 5.5
    print("orbitmenu selftest ok")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    elif "--record" in sys.argv:
        demo(record=sys.argv[sys.argv.index("--record") + 1])
    else:
        demo()
