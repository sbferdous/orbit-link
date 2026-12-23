"""A card grows into its full page, and the page shrinks back into the card.

Material's "container transform": the card's box stretches to fill the area while the card's
own content zooms and fades out and the page's content zooms in from the card's size and fades
in; the home behind it dims. Drawn by one widget laid over the home area for the ~0.4 s it runs.
Follows the desktop's "reduce animations" setting through libadwaita (it then just switches).
"""
import math
import os
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Adw, Gtk  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))  # orbitmenu.py sits beside this file (python -I leaves it out)
from orbitmenu import point, rect, rgba, rounded  # noqa: E402  (they keep the handles Python would free)

RADIUS = 16  # the home cards' corners (.pcard)


def lerp(a, b, t):
    return a + (b - a) * t


def clamp(v):
    return max(0.0, min(1.0, v))


def frame(card, full, p):
    """The box at progress p: 0 = where the card sits, 1 = the whole area. Each is (x, y, w, h)."""
    return tuple(lerp(a, b, p) for a, b in zip(card, full))


def fades(p):
    """How visible the card's own content and the page's content are at progress p."""
    return clamp(1 - p / 0.3), clamp((p - 0.25) / 0.6)


class Morph(Gtk.Widget):
    """Lies over the home area, hidden; draws only while a card opens or closes."""

    def __init__(self):
        super().__init__(can_target=False, visible=False)
        self.p, self.anim, self.parts = 0.0, None, None
        self.ground = None  # ground(snap): draws what lies behind the whole window, when that isn't one flat colour

    def run(self, rect, colors, card, page, bg=None, opening=True, done=None):
        """rect: the card's (x, y, w, h) here, or a function giving it each frame (None: unknown); colors: (window, card, line) hex; card and page: what each
        looks like (a picture or a live view); bg: a picture of the home to draw behind (when opening, the
        page is already underneath)."""
        if self.anim:
            self.anim.skip()
        self.parts = (rect, [rgba(c) for c in colors], card, page, bg)
        self.p = 0.0 if opening else 1.0
        self.set_visible(True)
        self.queue_draw()
        self.anim = Adw.TimedAnimation.new(self, self.p, 1.0 - self.p, 420 if opening else 360,
                                           Adw.CallbackAnimationTarget.new(self.step))
        self.anim.set_easing(Adw.Easing.EASE_OUT_QUART)

        def end(_a):
            self.anim, self.parts = None, None
            self.set_visible(False)
            if done:
                done()
        self.anim.connect("done", end)
        self.anim.play()

    def step(self, p):
        self.p = p
        self.queue_draw()

    def do_snapshot(self, snap):
        if not self.parts:
            return
        where, (window, tile, line), card, page, bg = self.parts
        W, H, p = self.get_width(), self.get_height(), self.p
        cx, cy, cw, ch = (where() if callable(where) else where) or (W * 0.3, H * 0.3, W * 0.4, H * 0.4)
        whole = rect(0, 0, W, H)
        if bg:  # opening: the home as it was, since the page itself is already underneath
            self.ground(snap) if self.ground else snap.append_color(window, whole)
            bg.snapshot(snap, W, H)
        snap.append_color(rgba("#000000", 0.32 * p), whole)

        x, y, w, h = frame((cx, cy, cw, ch), (0, 0, W, H), p)
        box = rounded(x, y, w, h, RADIUS * (1 - p))
        snap.append_outset_shadow(box, rgba("#000000", 0.35 * math.sin(math.pi * p)), 0, 10, 0, 32)
        snap.push_rounded_clip(box)
        fill = tile.copy()  # the card's colour turns into the page's (the window's) as it fills
        fill.red, fill.green, fill.blue = (lerp(a, b, p) for a, b in
                                           zip((tile.red, tile.green, tile.blue), (window.red, window.green, window.blue)))
        if self.ground:  # … or fades into the colours behind it
            self.ground(snap)
            fill = tile.copy()
            fill.alpha = 1 - p
        snap.append_color(fill, rect(x, y, w, h))
        old, new = fades(p)
        for what, a, natural in ((card, old, cw), (page, new, W)):
            if a <= 0 or not what:
                continue
            nw, nh = what.get_intrinsic_width() or natural, what.get_intrinsic_height() or H
            s = w / max(1, nw)  # both zoom with the box's width, so they stay in proportion
            snap.push_opacity(a)
            snap.save()
            snap.translate(point(x, y))
            what.snapshot(snap, nw * s, nh * s)
            snap.restore()
            snap.pop()
        snap.pop()
        if p < 1:
            edge = line.copy()
            edge.alpha *= 1 - p
            snap.append_border(box, [1] * 4, [edge] * 4)


def bounds(widget, target):
    """Where widget sits inside target right now, as (x, y, w, h); None if it can't say."""
    ok, b = widget.compute_bounds(target)
    return (b.get_x(), b.get_y(), b.get_width(), b.get_height()) if ok else None


def switch(stack, name):
    """Show a stack's page at once: the morph is the animation."""
    kind = stack.get_transition_type()
    stack.set_transition_type(Gtk.StackTransitionType.NONE)
    stack.set_visible_child_name(name)
    stack.set_transition_type(kind)


def picture(widget):
    """What a widget looks like right now, kept after the widget is hidden."""
    return Gtk.WidgetPaintable.new(widget).get_current_image()


def live(widget):
    return Gtk.WidgetPaintable.new(widget)


def selftest():
    assert frame((10, 20, 100, 50), (0, 0, 1000, 800), 0) == (10, 20, 100, 50)
    assert frame((10, 20, 100, 50), (0, 0, 1000, 800), 1) == (0, 0, 1000, 800)
    assert fades(0) == (1, 0) and fades(1) == (0, 1)
    old, new = fades(0.5)
    assert old == 0 and 0 < new < 1, "the card is gone before the page is fully in"
    print("morph selftest ok")


if __name__ == "__main__" and "--selftest" in sys.argv:
    selftest()
