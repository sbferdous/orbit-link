"""The whiteboard page: one board everyone draws on at once, the laptop with its mouse or pen, phones with a finger
or stylus. The board lives in orbitd (board_op); each stroke goes out in pieces while it's drawn, so other
devices see the pen move. Points are 0..1 over a 16:10 board, so every screen shows the same picture."""
import os
import sys
import time
import uuid

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, GLib, Gtk, PangoCairo  # noqa: E402

ASPECT = 16 / 10
INK = "#ececec"  # "ink": drawn dark on a light board
COLOURS = [INK, "#ff7a45", "#4ade80", "#5b9dff", "#ffd34d"]


def fit(w, h, margin=14):
    """The board's place in a w x h area: the biggest 16:10 box, centred."""
    bw = max(1.0, min(w - 2 * margin, (h - 2 * margin) * ASPECT))
    bh = bw / ASPECT
    return (w - bw) / 2, (h - bh) / 2, bw, bh


def hits(stroke, x, y, r):
    """Does the eraser at x, y (0..1) with radius r touch this stroke?"""
    return any((px - x) ** 2 + ((py - y) / ASPECT) ** 2 <= r * r for px, py, _p in stroke["pts"])


def who(dev):
    """A name tag's words: Android says maker + model, which often repeats the maker."""
    w = str(dev).split()
    return " ".join(w[:1] + w[2:] if len(w) > 1 and w[0].lower() == w[1].lower() else w)[:40]


def rgb(hexc, light):
    if light and hexc == INK:
        hexc = "#1c1c1b"
    return tuple(int(hexc[i:i + 2], 16) / 255 for i in (1, 3, 5))


def paint(cr, strokes, x0, y0, bw, light):
    """Draw strokes with cairo onto a board at x0, y0, bw wide. A pen's line follows its pressure."""
    cr.set_line_cap(1)  # round
    cr.set_line_join(1)
    for s in strokes:
        pts, k = s["pts"], bw / 1000
        r, g, b = rgb(s["c"], light)
        if s["tool"] == "marker":
            cr.set_source_rgba(r, g, b, .35)
            cr.set_line_width(s["w"] * 4 * k)
            cr.move_to(x0 + pts[0][0] * bw, y0 + pts[0][1] * bw / ASPECT)
            for px, py, _p in pts[1:] or pts:
                cr.line_to(x0 + px * bw, y0 + py * bw / ASPECT)
            cr.stroke()
            continue
        cr.set_source_rgb(r, g, b)
        prev = pts[0]
        for q in pts[1:] or pts:  # short segments, each as thick as the pressure there
            cr.set_line_width(max(.6, s["w"] * k * (.35 + q[2] * 1.1)))
            cr.move_to(x0 + prev[0] * bw, y0 + prev[1] * bw / ASPECT)
            cr.line_to(x0 + q[0] * bw, y0 + q[1] * bw / ASPECT)
            cr.stroke()
            prev = q


class Board(Gtk.Overlay):
    def __init__(self, request, toast, light):
        super().__init__(css_classes=["board-page"])
        self.request, self.toast, self.light = request, toast, light
        self.dev = GLib.get_host_name() or "Laptop"
        self.strokes, self.mine, self.seen = [], set(), {}  # seen: device -> (when, last point) for name tags
        self.tool, self.colour, self.cur, self.pending = "pen", INK, None, []
        self.area = Gtk.DrawingArea(hexpand=True, vexpand=True, focusable=True)
        self.area.set_draw_func(self.draw)
        self.area.update_property([Gtk.AccessibleProperty.LABEL], ["Whiteboard: draw with the mouse or a pen"])
        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self.begin)
        drag.connect("drag-update", self.update)
        drag.connect("drag-end", self.end)
        self.area.add_controller(drag)
        self.set_child(self.area)

        corner = Gtk.Box(spacing=6, halign=Gtk.Align.END, valign=Gtk.Align.START, margin_top=22, margin_end=26)
        for icon, label, fn in (("ph-copy-symbolic", "Copy", self.copy), ("ph-floppy-disk-symbolic", "Save", self.save)):
            b = Gtk.Button(css_classes=["chip"], tooltip_text=f"{label} the board as a picture")
            box = Gtk.Box(spacing=6)
            box.append(Gtk.Image(icon_name=icon))
            box.append(Gtk.Label(label=label))
            b.set_child(box)
            b.connect("clicked", lambda _b, f=fn: f())
            corner.append(b)
        self.add_overlay(corner)

        def inside(_a, w, h):  # Copy and Save sit in the board's corner, wherever the board lands
            bx, by = fit(w, h)[:2]
            GLib.idle_add(lambda: corner.set_margin_end(round(bx) + 10) or corner.set_margin_top(round(by) + 10))
        self.area.connect("resize", inside)

        tools = Gtk.Box(spacing=4, halign=Gtk.Align.CENTER, valign=Gtk.Align.END, margin_bottom=24,
                        css_classes=["board-tools"])
        self.tool_btns = {}
        for name, icon in (("pen", "ph-note-pencil-symbolic"), ("marker", "ph-highlighter-symbolic"),
                           ("eraser", "ph-eraser-symbolic")):
            t = Gtk.ToggleButton(icon_name=icon, css_classes=["sq"], tooltip_text=name.capitalize(), active=name == "pen")
            t.update_property([Gtk.AccessibleProperty.LABEL], [name.capitalize()])
            t.connect("toggled", lambda b, n=name: b.get_active() and self.pick_tool(n))
            self.tool_btns[name] = t
            tools.append(t)
        tools.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))
        self.swatches = {}
        group = None
        for c in COLOURS:
            sw = Gtk.CheckButton(group=group, active=c == INK, css_classes=["swatch", "sw" + c[1:]],
                                 tooltip_text="Colour")
            group = group or sw
            sw.connect("toggled", lambda b, c=c: b.get_active() and setattr(self, "colour", c))
            self.swatches[c] = sw
            tools.append(sw)
        tools.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))
        for icon, label, fn in (("ph-arrow-counter-clockwise-symbolic", "Undo", self.undo),
                                ("ph-trash-symbolic", "Clear the board", self.clear)):
            b = Gtk.Button(icon_name=icon, css_classes=["sq"], tooltip_text=label)
            b.update_property([Gtk.AccessibleProperty.LABEL], [label])
            b.connect("clicked", lambda _b, f=fn: f())
            tools.append(b)
        self.add_overlay(tools)
        self.connect("map", lambda _w: self.load())
        self.sender = 0

    # ----- the board from orbitd, and others' strokes as they come -----
    def load(self):
        self.request({"t": "board"}, lambda r: r.get("ok") and (setattr(self, "strokes", r["strokes"]), self.area.queue_draw()))

    def on_event(self, m):
        t = m.get("t")
        if t == "board_ink" and m.get("id") not in self.mine:
            s = next((x for x in reversed(self.strokes) if x["id"] == m["id"]), None)
            if s:
                s["pts"] += m["pts"]
            else:
                self.strokes.append({k: m[k] for k in ("id", "dev", "c", "w", "tool", "pts")})
            self.seen[m.get("dev", "")] = (time.monotonic(), m["pts"][-1], m.get("c", INK))
            GLib.timeout_add(2100, lambda: self.area.queue_draw() and False)  # the name tag fades away
        elif t == "board_erase":
            ids = set(m.get("ids", []))
            self.strokes = [x for x in self.strokes if x["id"] not in ids]
        elif t == "board_clear":
            self.strokes = []
        self.area.queue_draw()

    # ----- drawing here -----
    def spot(self, x, y):
        bx, by, bw, bh = fit(self.area.get_width(), self.area.get_height())
        return min(1, max(0, (x - bx) / bw)), min(1, max(0, (y - by) / bh))

    def pressure(self, g):
        ev = g.get_last_event(g.get_current_sequence())
        ok, p = ev.get_axis(Gdk.AxisUse.PRESSURE) if ev else (False, 0)
        return round(p, 3) if ok and p > 0 else .5  # a mouse has none: a steady middle

    def begin(self, g, x, y):
        self.start = (x, y)
        if self.tool == "eraser":
            return self.erase(*self.spot(x, y))
        sid = uuid.uuid4().hex[:16]
        self.mine.add(sid)
        self.cur = {"id": sid, "dev": self.dev, "c": self.colour, "w": 3.0, "tool": self.tool,
                    "pts": [[*self.spot(x, y), self.pressure(g)]]}
        self.strokes.append(self.cur)
        self.pending = list(self.cur["pts"])
        self.sender = self.sender or GLib.timeout_add(60, self.flush)
        self.area.queue_draw()

    def update(self, g, dx, dy):
        x, y = self.spot(self.start[0] + dx, self.start[1] + dy)
        if self.tool == "eraser":
            return self.erase(x, y)
        if self.cur:
            q = [round(x, 4), round(y, 4), self.pressure(g)]
            self.cur["pts"].append(q)
            self.pending.append(q)
            self.area.queue_draw()

    def end(self, _g, _dx, _dy):
        if self.cur:
            self.flush(done=True)
            self.cur = None

    def flush(self, done=False):
        """Every 60 ms the new points go out, so the others see the line grow."""
        if self.cur and (self.pending or done):
            s = self.cur
            self.request({"t": "board_ink", "stroke": s["id"], **{k: s[k] for k in ("dev", "c", "w", "tool")}, "pts": self.pending,
                          "done": done})
            self.pending = []
        if self.cur and not done:
            return True
        if self.sender and done:
            GLib.source_remove(self.sender)
        self.sender = 0
        return False

    def erase(self, x, y):
        bw = fit(self.area.get_width(), self.area.get_height())[2]
        ids = [s["id"] for s in self.strokes if hits(s, x, y, 12 / bw)]
        if ids:
            self.strokes = [s for s in self.strokes if s["id"] not in ids]
            self.request({"t": "board_erase", "ids": ids})
            self.area.queue_draw()

    def pick_tool(self, name):
        self.tool = name
        for n, b in self.tool_btns.items():
            if n != name:
                b.set_active(False)

    def undo(self):
        self.request({"t": "board_undo", "dev": self.dev}, lambda r: r.get("ok") or self.toast(r.get("msg", "")))
        # orbitd answers with board_erase for the stroke; until then nothing changes here

    def clear(self):
        self.request({"t": "board_clear"})

    def draw(self, _a, cr, w, h):
        bx, by, bw, bh = fit(w, h)
        light = self.light()
        r = 16  # the board: a card like the others, its edge drawn
        cr.new_sub_path()
        for cx, cy, a in ((bx + bw - r, by + r, -1.5708), (bx + bw - r, by + bh - r, 0), (bx + r, by + bh - r, 1.5708),
                          (bx + r, by + r, 3.1416)):
            cr.arc(cx, cy, r, a, a + 1.5708)
        cr.close_path()
        cr.set_source_rgb(*((.933, .929, .914) if light else (.102, .106, .118)))
        cr.fill_preserve()
        cr.set_source_rgb(*((.784, .78, .757) if light else (.173, .18, .2)))
        cr.set_line_width(1)
        cr.stroke()
        cr.set_source_rgba(*((0, 0, 0, .14) if light else (1, 1, 1, .08)))
        step = bw / 60
        for i in range(1, 60):
            for j in range(1, int(60 / ASPECT)):
                cr.rectangle(bx + i * step - .6, by + j * step - .6, 1.2, 1.2)
        cr.fill()
        paint(cr, self.strokes, bx, by, bw, light)
        now = time.monotonic()
        for dev, (when, (px, py, _p), c) in list(self.seen.items()):
            if now - when > 2:
                continue
            layout = self.area.create_pango_layout(who(dev))
            tw, th = layout.get_pixel_size()
            tx, ty = min(bx + px * bw + 10, bx + bw - tw - 10), max(by, by + py * bh - 26)
            cr.set_source_rgb(*rgb(c, light))
            cr.rectangle(tx, ty, tw + 10, th + 2)
            cr.fill()
            cr.set_source_rgb(*((1, 1, 1) if light and c == INK else (.07, .07, .07)))
            cr.move_to(tx + 5, ty + 1)
            PangoCairo.show_layout(cr, layout)

    # ----- the board as a picture -----
    def picture(self, w=1920):
        import cairo
        img = cairo.ImageSurface(cairo.FORMAT_RGB24, w, round(w / ASPECT))
        cr = cairo.Context(img)
        light = self.light()
        cr.set_source_rgb(*((.93, .93, .91) if light else (.08, .08, .09)))
        cr.paint()
        paint(cr, self.strokes, 0, 0, w, light)
        return img

    def save(self):
        folder = os.path.join(GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_PICTURES) or os.path.expanduser("~"),
                              "Orbit")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, time.strftime("whiteboard-%Y-%m-%d-%H%M%S.png"))
        self.picture().write_to_png(path)
        self.toast(f"Saved to Pictures/Orbit/{os.path.basename(path)}")

    def copy(self):
        import io
        buf = io.BytesIO()
        self.picture().write_to_png(buf)
        tex = Gdk.Texture.new_from_bytes(GLib.Bytes.new(buf.getvalue()))
        self.get_clipboard().set_texture(tex)
        self.toast("The board is copied: paste it anywhere")


def selftest():
    assert fit(1000, 1000, 0) == (0, 187.5, 1000, 625)
    assert fit(1600, 500, 0) == (400, 0, 800, 500)
    assert who("motorola motorola edge 50") == "motorola edge 50" and who("Pixel 8") == "Pixel 8"
    s = {"pts": [[.5, .5, .5]]}
    assert hits(s, .505, .5, .01) and not hits(s, .6, .5, .01)
    assert rgb(INK, True) == rgb("#1c1c1b", False) and rgb("#ff7a45", True) == rgb("#ff7a45", False)
    print("board selftest ok")


if __name__ == "__main__" and "--selftest" in sys.argv:
    selftest()
