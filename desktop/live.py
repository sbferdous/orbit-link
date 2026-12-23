"""What the window shares with the phone app's look: the soft colours behind everything (from the music or the
wallpaper), rows of buttons with a pill that slides to the picked one, and volume bars that rise under the pointer.
The numbers are the phone's (HomeParts.kt), so both move alike."""
import colorsys
import math
import os
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Adw, Gdk, GdkPixbuf, GLib, Gsk, Gtk  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from orbitmenu import point, rect  # noqa: E402  (keeps the handles Python would free)


# ---------------- pure helpers (covered by --selftest) ----------------
def tame(r, g, b, dark):
    """Deepened for a dark window, softened for a light one: text on top stays easy to read."""
    h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
    return colorsys.hsv_to_rgb(h, min(s * 1.25, .62), .18 + .32 * v) if dark else colorsys.hsv_to_rgb(h, s * .42, .92)


def wash_colours(px, w, dark):
    """A picture's top, whatever in it is least like that, and its bottom. px: [(r, g, b)], row by row, w wide."""
    rows = len(px) // w

    def part(a, b):
        cells = px[a * w:b * w]
        return tuple(sum(c[i] for c in cells) // len(cells) for i in range(3))
    top = part(0, rows // 2)
    other = max(px, key=lambda c: sum(abs(x - y) for x, y in zip(c, top)) * (.15 * 255 + max(c) - min(c)))
    return [tame(*c, dark) for c in (top, other, part(rows - max(1, rows // 4), rows))]


def wave_goal(i, n, level, press, ripple):
    """How high bar i of n wants to stand: low past the level, higher up to it, and a swell round the pointer."""
    c = max(0, min(1, level)) * n
    d = (i - c + .5) / (n / 13)
    return (.40 + ripple if i < c else .26) + press * math.exp(-d * d) * .60


def spring(at, v, goal, dt, stiff=420.0, damp=30.0):
    """One step; small inside steps keep it steady at any frame rate."""
    for _ in range(3):
        v += (stiff * (goal - at) - damp * v) * dt / 3
        at += v * dt / 3
    return at, v


def calm():
    """The person asked their desktop for less motion."""
    return not Gtk.Settings.get_default().get_property("gtk-enable-animations")


def rgba(c, a=1.0):
    out = Gdk.RGBA()
    out.red, out.green, out.blue = c if isinstance(c, tuple) else (c.red, c.green, c.blue)
    out.alpha = a
    return out


def mix(a, b, t):
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def stops(*pairs):
    out = []
    for offset, color in pairs:
        s = Gsk.ColorStop()
        s.offset, s.color = offset, color
        out.append(s)
    return out


# ---------------- the colours behind everything ----------------
class Wash(Gtk.Widget):
    """Three soft lights over the window's background, fading to plain lower down. A new song fades over."""

    def __init__(self, bg):
        super().__init__(can_target=False, hexpand=True, vexpand=True)
        self.bg = bg  # () -> the window's background as (r, g, b), 0..1
        self.pics, self.now, self.was, self.goal = {}, None, None, None
        self.anim = Adw.TimedAnimation.new(self, 0, 1, 900, Adw.CallbackAnimationTarget.new(self.step))
        self.path = ""
        Adw.StyleManager.get_default().connect("notify::dark", lambda *_: self.show(self.path, True))

    def show(self, path, again=False):
        """The picture to take the colours from; '' for none."""
        path = path if path and os.path.exists(path) else ""
        key = (path, os.path.getmtime(path) if path else 0, Adw.StyleManager.get_default().get_dark())
        if key == self.pics.get("key") and not again:
            return
        self.pics["key"], self.path = key, path
        cols = None
        if path:
            try:
                p = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, 8, 8, False)
                d, n, row = p.get_pixels(), p.get_n_channels(), p.get_rowstride()
                cols = wash_colours([tuple(d[y * row + x * n:y * row + x * n + 3]) for y in range(8) for x in range(8)], 8, key[2])
            except GLib.Error:
                pass
        self.was, self.goal = self.now or [self.bg()] * 3, cols or [self.bg()] * 3
        self.plain = cols is None
        self.anim.reset()
        self.anim.play()

    def step(self, p):
        self.now = [mix(a, b, p) for a, b in zip(self.was, self.goal)]
        self.queue_draw()

    def tone(self):
        """About the colour a page in front stands on."""
        return mix(self.bg(), self.now[0], .3) if self.now else self.bg()

    def do_snapshot(self, snap):
        self.paint(snap)

    def paint_for(self, widget, snap):
        """The same picture, where `widget` stands in front of it (morph.py)."""
        ok, b = widget.compute_bounds(self)
        snap.save()
        snap.translate(point(-b.get_x() if ok else 0, -b.get_y() if ok else 0))
        self.paint(snap)
        snap.restore()

    def paint(self, snap):
        w, h, bg = self.get_width(), self.get_height(), self.bg()
        area = rect(0, 0, w, h)
        if not self.now or max(abs(x - y) for c in self.now for x, y in zip(c, bg)) < .004:
            return snap.append_color(rgba(bg), area)
        a, b, c = self.now
        snap.append_color(rgba(mix(bg, a, .45)), area)
        big = max(w, h)
        for col, x, y, r in ((a, .1, .08, .55), (b, .86, .2, .48), (c, .55, .62, .46)):
            snap.append_radial_gradient(area, point(x * w, y * h), r * big, r * big, 0, 1, stops((0, rgba(col, .85)), (1, rgba(col, 0))))
        snap.append_linear_gradient(area, point(0, 0), point(0, h), stops((0, rgba(bg, 0)), (.42, rgba(bg, .10)), (1, rgba(bg, .85))))


# ---------------- a row of buttons with a sliding pill ----------------
class Glide(Gtk.Box):
    """Put toggle buttons in it: a pill slides, on a spring, to the one that's on, and follows it while it changes size."""

    def __init__(self, radius=9, alpha=.11, **kw):
        super().__init__(**kw)
        self.radius, self.alpha, self.at, self.v, self.tick, self.last = radius, alpha, None, [0.0, 0.0], 0, 0

    def add(self, b):
        b.connect("toggled", lambda *_: self.wake())
        self.append(b)

    def wake(self):
        if not self.tick and self.get_mapped():
            self.last = 0
            self.tick = self.add_tick_callback(self.move)

    def goal(self):
        c = self.get_first_child()
        while c:
            if isinstance(c, Gtk.ToggleButton) and c.get_active():
                ok, r = c.compute_bounds(self)
                return (r.get_x(), r.get_width(), r.get_y(), r.get_height()) if ok and r.get_width() > 0 else None
            c = c.get_next_sibling()
        return None

    def move(self, _w, clock):
        t = clock.get_frame_time() / 1e6
        dt, self.last = min(.045, t - self.last) if self.last else .016, t
        g = self.goal()
        if not g or self.at is None or calm():
            self.at = list(g[:2]) if g else None
        else:
            for i in (0, 1):
                self.at[i], self.v[i] = spring(self.at[i], self.v[i], g[i], dt)
        self.queue_draw()
        if g and self.at and all(abs(self.at[i] - g[i]) < .3 and abs(self.v[i]) < 4 for i in (0, 1)):
            self.still = getattr(self, "still", 0) + 1
            if self.still > 24:  # a label may still be unfolding: wait until nothing has moved for a while
                self.at, self.v, self.tick, self.still = list(g[:2]), [0.0, 0.0], 0, 0
                return GLib.SOURCE_REMOVE
        else:
            self.still = 0
        return GLib.SOURCE_CONTINUE

    def do_snapshot(self, snap):
        g = self.goal()
        if g:
            if not self.tick:  # at rest: wherever the button is now (the row may have been resized since)
                self.at = list(g[:2])
            x, w = self.at or g[:2]
            r = Gsk.RoundedRect()
            r.init_from_rect(rect(x, g[2], max(1, w), g[3]), self.radius)
            snap.push_rounded_clip(r)
            snap.append_color(rgba(self.get_color(), self.alpha), rect(x, g[2], max(1, w), g[3]))
            snap.pop()
        Gtk.Box.do_snapshot(self, snap)


# ---------------- volume as bars ----------------
class Wave(Gtk.Scale):
    """A Gtk.Scale (mouse, wheel, keys and screen readers work as ever) drawn as bars that rise round the pointer and
    settle like a sound wave. alive: they breathe while something plays."""

    def __init__(self, accent, height=34, **kw):
        super().__init__(draw_value=False, hexpand=True, css_classes=["wave"], **kw)
        self.accent, self.h, self.v, self.held, self.alive, self.tick, self.last, self.level, self.lv = accent, [], [], False, False, 0, 0, None, 0.0
        self.set_size_request(60, height)
        g = Gtk.GestureDrag(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        g.connect("drag-begin", lambda *_: self.hold(True))
        g.connect("drag-end", lambda *_: self.hold(False))
        g.connect("cancel", lambda *_: self.hold(False))
        self.add_controller(g)
        self.connect("value-changed", lambda *_: self.wake())
        self.connect("map", lambda *_: self.wake())

    def hold(self, on):
        self.held = on
        self.wake()

    def set_alive(self, on):
        if on != self.alive:
            self.alive = on
            self.wake()

    def wake(self):
        if not self.tick and self.get_mapped():
            self.last = self.still = 0
            self.tick = self.add_tick_callback(self.step)

    def step(self, _w, clock):
        t = clock.get_frame_time() / 1e6
        if self.alive and not self.held and self.last and t - self.last < .038 and self.still:
            return GLib.SOURCE_CONTINUE  # only breathing: 25 pictures a second are plenty
        dt, self.last = min(.045, t - self.last) if self.last else .016, t
        n = max(16, int(self.get_width() / 7.5))
        if len(self.h) != n:
            self.h, self.v = [.3] * n, [0.0] * n
        adj = self.get_adjustment()
        goal = (adj.get_value() - adj.get_lower()) / max(1e-6, adj.get_upper() - adj.get_lower())
        if self.level is None:
            self.level = goal
        self.level, self.lv = spring(self.level, self.lv, goal, dt, 900 if self.held else 300, 55 if self.held else 28)
        moving, breathe = abs(self.level - goal) > .002, self.alive and not calm()
        for i in range(n):
            to = wave_goal(i, n, self.level, self.held, .05 * math.sin(t / .42 + i * .55) if breathe else 0)
            self.h[i], self.v[i] = spring(self.h[i], self.v[i], to, dt, 420, 19)
            moving = moving or abs(to - self.h[i]) > .03 or abs(self.v[i]) > .3
        self.queue_draw()
        self.still = 0 if moving or self.held else self.still + 1
        if self.still > 12 and not self.alive or not self.get_mapped():
            self.tick = 0
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def do_snapshot(self, snap):
        w, h, n = self.get_width(), self.get_height(), len(self.h)
        if not n:
            return
        ink, gap = self.get_color(), 2.5
        bw, c = (w - gap * (n - 1)) / n, max(0, min(1, self.level)) * n
        on = self.is_sensitive()
        for i, f in enumerate(self.h):
            top = max(.06, min(1, f)) * h
            box = rect(i * (bw + gap), h - top, bw, top)
            r = Gsk.RoundedRect()
            r.init_from_rect(box, min(bw / 2, 3))
            snap.push_rounded_clip(r)
            snap.append_color(rgba(ink, .17 if i >= c or not on else 1) if i >= c or i < math.ceil(c) - 1 or not on else rgba(self.accent()), box)
            snap.pop()


CSS = """
scale.wave { padding: 0; margin: 0; }
scale.wave trough { min-height: 34px; background: none; border: none; box-shadow: none; }
scale.wave highlight { background: none; }
scale.wave slider { background: none; box-shadow: none; border: none; min-width: 2px; min-height: 2px; margin: 0; }
"""


def selftest():
    sky = [(40, 80, 200)] * 32 + [(230, 120, 40)] * 8 + [(30, 60, 40)] * 24
    top, other, low = wash_colours(sky, 8, True)
    assert top[2] > top[0] and other[0] > other[2] and low[1] > low[0]  # blue above, orange stands out, green below
    assert max(max(c) for c in (top, other, low)) <= .501 and min(max(c) for c in wash_colours(sky, 8, False)) > .9
    assert wave_goal(2, 44, .5, 0, 0) > wave_goal(40, 44, .5, 0, 0) and wave_goal(21, 44, .5, 1, 0) > .9
    at, v = 0.0, 0.0
    for _ in range(120):
        at, v = spring(at, v, 1, 1 / 60)
    assert abs(at - 1) < .001
    print("live selftest ok")


if __name__ == "__main__" and sys.argv[1:] == ["--selftest"]:
    selftest()
