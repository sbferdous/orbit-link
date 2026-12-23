"""Cards that stretch open over their neighbours while the pointer rests on them (or the keyboard is in them).

Each card lives in a Layer laid over the page; an empty slot in the page's own layout keeps its place. Closed, a
card covers its slot exactly. Open, it grows by its own rule, on a spring that overshoots a little (the "stretch"),
and its `more` part fades in. The others dim while one is open. Clicking also opens one (touchscreens).
The window's pointer is watched too, so a card never stays open with the pointer elsewhere.
Follows the desktop's "reduce animations" setting through libadwaita (it then just opens).
"""
import os
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Adw, Gdk, GLib, Graphene, Gsk, Gtk  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))  # orbitmenu.py sits beside this file (python -I leaves it out)
from orbitmenu import point  # noqa: E402  (keeps the handle Python would free)

GAP = 8  # how close an open card may come to the page's edges
NAV = (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab, Gdk.KEY_Up, Gdk.KEY_Down, Gdk.KEY_Left, Gdk.KEY_Right)


def opened(closed, area, width, height, right=False, up=False):
    """Where an open card goes. closed and area are (x, y, w, h); width is the open width, height its content's
    height at that width. right: it grows leftwards from its right edge; up: upwards from its bottom edge."""
    x, y, w, h = closed
    ax, ay, aw, ah = area
    width, height = min(width, aw - 2 * GAP), min(max(height, h), ah - 2 * GAP)
    nx = x + w - width if right else x
    ny = y + h - height if up else y
    nx = max(ax + GAP, min(nx, ax + aw - GAP - width))
    ny = max(ay + GAP, min(ny, ay + ah - GAP - height))
    return nx, ny, width, height


def lerp(a, b, p):
    return tuple(u + (v - u) * p for u, v in zip(a, b))


class Card(Gtk.Widget):
    """The card itself: `main` always fits its width; `more` lies below it, at least as wide as it needs, and the
    card clips both to its rounded shape, so the content keeps its size while the card is still small."""

    def __init__(self, main, more, classes=("pcard",)):
        super().__init__(css_classes=list(classes) + ["hover-card"], overflow=Gtk.Overflow.HIDDEN)
        self.main, self.more = main, more
        main.set_parent(self)
        more.set_parent(self)
        more.set_opacity(0)

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH  # (the default would measure the height at unlimited width)

    def heights(self, w):
        wide = max(w, self.more.measure(Gtk.Orientation.HORIZONTAL, -1)[0])
        return self.main.measure(Gtk.Orientation.VERTICAL, w)[1], wide, self.more.measure(Gtk.Orientation.VERTICAL, wide)[1]

    def do_measure(self, orientation, for_size):
        if orientation == Gtk.Orientation.HORIZONTAL:
            return (self.main.measure(orientation, -1)[0],
                    max(self.main.measure(orientation, -1)[1], self.more.measure(orientation, -1)[1]), -1, -1)
        w = max(for_size, self.main.measure(Gtk.Orientation.HORIZONTAL, -1)[0]) if for_size >= 0 else -1
        if w < 0:
            w = self.do_measure(Gtk.Orientation.HORIZONTAL, -1)[1]
        top, _wide, rest = self.heights(w)
        return top + rest, top + rest, -1, -1

    def do_size_allocate(self, w, h, baseline):
        w = max(w, self.main.measure(Gtk.Orientation.HORIZONTAL, -1)[0])
        top, wide, rest = self.heights(w)
        self.main.allocate(w, top, -1, None)
        self.more.allocate(wide, rest, -1, Gsk.Transform().translate(point(0, top)))

    def do_dispose(self):
        for c in (self.main, self.more):
            if c.get_parent():
                c.unparent()


class Layer(Gtk.Widget):
    """Lies over the page; lets clicks through except on its cards."""

    def __init__(self):
        super().__init__()
        self.cards, self.dim_also = [], []
        self.root, self.at = None, None
        self.connect("map", lambda *_: self.watch())
        self.connect("unmap", lambda *_: self.shut())

    def watch(self):
        """The window's pointer and keys. A card's own leave event can get lost (a drag, a page switch), and only
        the keyboard may open a card by moving the focus: GTK also puts the focus back after a page switch."""
        if self.root:
            return
        self.root = self.get_root()
        motion = Gtk.EventControllerMotion(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        motion.connect("motion", self.moved)
        motion.connect("leave", lambda c: self.moved(c, -1, -1))
        self.root.add_controller(motion)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", lambda _c, key, *_a: key in NAV and GLib.idle_add(self.tabbed) and False)
        self.root.add_controller(keys)

    def moved(self, controller, x, y):
        if (x, y) == self.at or controller.get_current_event_state() & Gdk.ModifierType.BUTTON1_MASK:
            return  # GTK repeats a still pointer; and a slider may be dragged out of its card
        self.at = (x, y)
        for st in self.cards:
            if st["want"] and not st["timer"]:
                ok, b = st["card"].compute_bounds(self.root)
                if ok and not b.contains_point(Graphene.Point().init(x, y)):
                    st["in"] = False
                    self.later(st, False, 220)

    def tabbed(self):
        f = self.root.get_focus()
        for st in self.cards:
            if f and st["card"].get_mapped() and f.is_ancestor(st["card"]):
                self.later(st, True, 0)
        return False

    def shut(self):
        """Every card closed at once: the page went out of sight."""
        for st in self.cards:
            self.later(st, False, 0)
            if st["anim"]:
                st["anim"].pause()
            st["in"], st["p"] = False, 0.0
        self.queue_allocate()

    def do_contains(self, x, y):
        return False  # only its cards catch the pointer

    def do_measure(self, orientation, for_size):
        return 0, 0, -1, -1

    def add(self, slot, card, width=lambda w: w, right=False, up=False, opening=None):
        """slot: the empty widget in the page that keeps the card's place. width(closed width) → open width.
        opening(): called each time the card starts to open (to ask the phone for fresh details)."""
        card.set_parent(self)
        st = {"slot": slot, "card": card, "width": width, "right": right, "up": up, "p": 0.0, "anim": None,
              "want": False, "timer": 0, "opening": opening, "in": False}
        self.cards.append(st)
        motion = Gtk.EventControllerMotion()
        motion.connect("enter", lambda *_: self.hover(st, True))
        motion.connect("leave", lambda *_: self.hover(st, False))
        card.add_controller(motion)
        focus = Gtk.EventControllerFocus()  # opening by keyboard: tabbed()
        focus.connect("leave", lambda *_: st["in"] or self.later(st, False, 0))
        card.add_controller(focus)
        click = Gtk.GestureClick()
        click.connect("pressed", lambda *_: st["want"] or self.later(st, True, 0))
        card.add_controller(click)
        slot.connect("map", lambda *_: self.queue_allocate())
        return card

    def hover(self, st, inside):
        st["in"] = inside
        self.later(st, inside, 90 if inside else 220)  # passing over doesn't open it; a slip off the edge doesn't shut it

    def later(self, st, want, ms):
        if st["timer"]:
            GLib.source_remove(st["timer"])
            st["timer"] = 0
        if ms:
            st["timer"] = GLib.timeout_add(ms, lambda: self.go(st, want))
        else:
            self.go(st, want)

    def go(self, st, want):
        st["timer"] = 0
        if want == st["want"]:
            return False
        if want:  # one at a time
            for other in self.cards:
                if other is not st and other["want"]:
                    self.later(other, False, 0)
            st["card"].insert_before(self, None)  # on top of the others
            if st["opening"]:
                st["opening"]()
        st["want"] = want
        st["card"].set_css_classes([c for c in st["card"].get_css_classes() if c != "up"] + (["up"] if want else []))
        if st["anim"]:
            st["anim"].pause()
        params = Adw.SpringParams.new(0.66, 1.0, 300) if want else Adw.SpringParams.new(1.0, 1.0, 420)
        st["anim"] = Adw.SpringAnimation.new(self, st["p"], 1.0 if want else 0.0, params,
                                             Adw.CallbackAnimationTarget.new(lambda p: self.step(st, p)))
        st["anim"].set_clamp(not want)  # opening may overshoot (the stretch); closing settles without bouncing
        st["anim"].play()
        return False

    def step(self, st, p):
        st["p"] = p
        self.queue_allocate()

    def do_size_allocate(self, W, H, baseline):
        top = max((st["p"] for st in self.cards), default=0)
        for st in self.cards:
            slot, card = st["slot"], st["card"]
            ok, b = slot.compute_bounds(self)
            card.set_child_visible(ok and slot.get_mapped())
            if not card.get_child_visible():
                continue
            closed = (b.get_x(), b.get_y(), b.get_width(), b.get_height())
            p = st["p"]
            if p > 0.001:
                width = st["width"](closed[2])
                height = card.measure(Gtk.Orientation.VERTICAL, round(width))[1]
                x, y, w, h = lerp(closed, opened(closed, (0, 0, W, H), width, height, st["right"], st["up"]), p)
            else:
                x, y, w, h = closed
            card.more.set_opacity(max(0.0, min(1.0, (p - 0.35) / 0.45)))
            card.set_opacity(1 - 0.45 * max(0.0, min(1.0, top - p)) if top > p else 1)
            card.allocate(max(1, round(w)), max(1, round(h)), -1, Gsk.Transform().translate(point(round(x), round(y))))
        for w in self.dim_also:
            w.set_opacity(1 - 0.45 * max(0.0, min(1.0, top)))


def selftest():
    area = (0, 0, 1000, 800)
    assert opened((100, 100, 200, 150), area, 300, 400) == (100, 100, 300, 400)
    assert opened((700, 100, 200, 150), area, 260, 300, right=True) == (640, 100, 260, 300), "grows leftwards"
    assert opened((700, 500, 200, 150), area, 260, 300, right=True, up=True) == (640, 350, 260, 300), "and upwards"
    assert opened((100, 700, 200, 90), area, 200, 400)[1] == 800 - GAP - 400, "kept inside the page"
    assert opened((100, 100, 200, 150), area, 200, 2000)[3] == 800 - 2 * GAP, "never taller than the page"
    assert opened((100, 100, 200, 150), area, 200, 50)[3] == 150, "never smaller than closed"
    assert lerp((0, 0), (10, 20), 0.5) == (5, 10)
    print("hover selftest ok")


if __name__ == "__main__" and "--selftest" in sys.argv:
    selftest()
