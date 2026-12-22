#!/usr/bin/env python3
"""The phone's gallery, full size: every photo and album, a big viewer, and small edits (rotate, flip, crop, resize).

Edits happen on a copy on this computer; nothing changes on the phone. "Save a copy" writes the result to
Pictures/Orbit edits. A full photo crosses the link only when it is opened, copied or saved: the phone sends it like
any file (it lands in Downloads), and orbit.py hands the finished file back here through win.photo_wanted."""
import base64
import os
import sys
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Adw, Gdk, GdkPixbuf, Gio, GLib, Graphene, Gsk, Gtk, Pango  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))  # morph.py sits beside this file (python -I leaves it out)
import morph  # noqa: E402

PAGE = 24  # the phone sends at most 24 thumbnails a request
TILE = 170  # the smallest a photo tile gets; the grid adds a column whenever another one fits
EDITS = os.path.join(GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_PICTURES) or os.path.expanduser("~/Pictures"),
                     "Orbit edits")
RATIOS = [("Free", None), ("1:1", 1.0), ("4:3", 4 / 3), ("16:9", 16 / 9)]

CSS = """
.gbar { padding: 8px 10px 8px 16px; }
button.gtile { padding: 0; border-radius: 12px; min-height: 0; background: none; box-shadow: none; }
.gthumb { border-radius: 12px; background: var(--o-raise); transition: filter 140ms, opacity 140ms; }
button.gtile:hover .gthumb { filter: brightness(1.12); }
button.gtile.chosen { outline: 3px solid var(--o-acc); outline-offset: -3px; }
button.gtile.chosen .gthumb { opacity: 0.8; }
.gtick { min-width: 24px; min-height: 24px; border-radius: 99px; background: alpha(black, 0.3);
         box-shadow: inset 0 0 0 2px white; color: transparent; -gtk-icon-size: 24px; }
.chosen .gtick { background: var(--o-acc); box-shadow: none; color: var(--o-on); }
.gselbar { background: var(--o-raise); border-radius: 16px; padding: 8px 8px 8px 18px;
           box-shadow: inset 0 0 0 1px var(--o-line2), 0 20px 40px -16px alpha(black, 0.6); }
.gstage { background: var(--o-tile); box-shadow: inset 0 0 0 1px var(--o-line); border-radius: 16px; }
button.gnav { min-width: 44px; min-height: 44px; padding: 0; border-radius: 99px; background: alpha(black, 0.45);
              color: white; box-shadow: none; transition: background 140ms; }
button.gnav:hover { background: alpha(black, 0.7); }
.gtools { background: var(--o-tile); box-shadow: inset 0 0 0 1px var(--o-line); border-radius: 16px; padding: 8px; }
.gtools separator { background: var(--o-line2); min-width: 1px; margin: 6px 4px; }
popover.gpop > contents { padding: 16px; border-radius: 16px; }
"""


# ---------------- pure helpers (covered by --selftest) ----------------
def crop_drag(anchor, point, w, h, ratio=None):
    """A crop box (x, y, width, height) from a corner that stays put to the pointer, inside a w×h photo.
    ratio = width / height keeps that shape (None: free)."""
    ax, ay = min(max(anchor[0], 0), w), min(max(anchor[1], 0), h)
    right, down = point[0] >= ax, point[1] >= ay
    room_w, room_h = (w - ax if right else ax), (h - ay if down else ay)
    cw, ch = min(abs(point[0] - ax), room_w), min(abs(point[1] - ay), room_h)
    if ratio:
        cw, ch = max(cw, ch * ratio), max(ch, cw / ratio)  # the short side grows to the shape…
        k = min(1, room_w / cw if cw else 1, room_h / ch if ch else 1)  # …then all of it shrinks back inside
        cw, ch = cw * k, ch * k
    return (ax if right else ax - cw, ay if down else ay - ch, cw, ch)


def crop_move(rect, dx, dy, w, h):
    """The box moved by dx, dy, stopping at the photo's edges."""
    x, y, cw, ch = rect
    return (min(max(x + dx, 0), w - cw), min(max(y + dy, 0), h - ch), cw, ch)


def crop_fit(w, h, ratio=None):
    """The biggest box of that shape in the middle of the photo (the whole photo when free)."""
    if not ratio:
        return (0, 0, w, h)
    cw, ch = (w, w / ratio) if w / h < ratio else (h * ratio, h)
    return ((w - cw) / 2, (h - ch) / 2, cw, ch)


def crop_box(rect, w, h):
    """The box in whole pixels, inside the photo and at least 1×1: what new_subpixbuf takes."""
    x, y = min(max(round(rect[0]), 0), w - 1), min(max(round(rect[1]), 0), h - 1)
    return x, y, max(1, min(round(rect[2]), w - x)), max(1, min(round(rect[3]), h - y))


def resize_dims(w, h, new_w=0, new_h=0, keep=True):
    """The size after a resize. With keep, the side not given follows the photo's shape."""
    if keep and new_w:
        return new_w, max(1, round(h * new_w / w))
    if keep and new_h:
        return max(1, round(w * new_h / h)), new_h
    return new_w or w, new_h or h


def scaled(w, h, k):
    """w×h times k (50%, 25%…), never bigger than it is."""
    k = min(k, 1)
    return max(1, round(w * k)), max(1, round(h * k))


def copy_path(folder, name):
    """'<name> (edited).jpg' in folder, then ' 2', ' 3'…: a saved copy never replaces another file."""
    stem = os.path.splitext(os.path.basename(name or ""))[0] or "photo"  # the phone's name, never a path
    path, n = os.path.join(folder, f"{stem} (edited).jpg"), 2
    while os.path.exists(path):
        path, n = os.path.join(folder, f"{stem} (edited) {n}.jpg"), n + 1
    return path


def when(t):
    """Seconds since 1970 (the phone's 'date added') → '22 Dec 2026, 14:05'."""
    return time.strftime("%-d %b %Y, %H:%M", time.localtime(t)) if t else ""


def count(n, word="photo"):
    return f"{n} {word}" + ("" if n == 1 else "s")


def opaque(pb):
    """JPEG has no see-through parts (and the encoder refuses them): lay the picture on white first."""
    if not pb.get_has_alpha():
        return pb
    out = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, pb.get_width(), pb.get_height())
    out.fill(0xffffffff)
    pb.composite(out, 0, 0, pb.get_width(), pb.get_height(), 0, 0, 1, 1, GdkPixbuf.InterpType.NEAREST, 255)
    return out


def rgba(spec):
    c = Gdk.RGBA()
    c.parse(spec)
    return c


def rect(x, y, w, h):
    return Graphene.Rect().init(x, y, w, h)


DIM, EDGE, THIRD = rgba("rgba(0,0,0,0.58)"), rgba("rgba(255,255,255,0.95)"), rgba("rgba(255,255,255,0.3)")


class Canvas(Gtk.Widget):
    """The photo, as big as fits. While cropping, what goes is dimmed: drag a corner, drag the box, or drag
    anywhere else for a new box."""
    PAD, GRAB, MIN = 18, 26, 16  # on screen: margin, how near a corner counts as grabbing it, the smallest box

    def __init__(self):
        super().__init__(hexpand=True, vexpand=True, focusable=True)
        self.tex, self.crop, self.ratio, self.mode = None, None, None, None
        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self.begin)
        drag.connect("drag-update", self.update)
        self.add_controller(drag)

    def show(self, tex, crop=None):
        self.tex, self.crop = tex, crop
        self.set_cursor_from_name("crosshair" if crop else None)
        self.queue_draw()

    def size(self):
        return self.tex.get_width(), self.tex.get_height()

    def fit(self):
        """Where the photo sits on screen: scale, left, top."""
        w, h = self.size()
        k = max(min((self.get_width() - 2 * self.PAD) / w, (self.get_height() - 2 * self.PAD) / h), 0.01)
        return k, round((self.get_width() - w * k) / 2), round((self.get_height() - h * k) / 2)

    def do_snapshot(self, s):
        if not self.tex:
            return
        (k, ox, oy), (w, h) = self.fit(), self.size()
        W, H = w * k, h * k
        s.append_scaled_texture(self.tex, Gsk.ScalingFilter.TRILINEAR, rect(ox, oy, W, H))
        if not self.crop:
            return
        # whole pixels: dimmed strips that meet on a fraction leave a light seam between them
        x, y = round(ox + self.crop[0] * k), round(oy + self.crop[1] * k)
        cw, ch = round(ox + (self.crop[0] + self.crop[2]) * k) - x, round(oy + (self.crop[1] + self.crop[3]) * k) - y
        for r in ((ox, oy, W, y - oy), (ox, y + ch, W, oy + H - y - ch), (ox, y, x - ox, ch),
                  (x + cw, y, ox + W - x - cw, ch)):
            s.append_color(DIM, rect(*r))
        for i in (1, 2):  # thirds, to help place what matters
            s.append_color(THIRD, rect(x + cw * i / 3, y, 1, ch))
            s.append_color(THIRD, rect(x, y + ch * i / 3, cw, 1))
        for r in ((x, y, cw, 1.5), (x, y + ch - 1.5, cw, 1.5), (x, y, 1.5, ch), (x + cw - 1.5, y, 1.5, ch)):
            s.append_color(EDGE, rect(*r))
        n, t = min(22, cw / 2, ch / 2), 4  # an L at each corner: the handles
        for cx, cy, sx, sy in ((x, y, 0, 0), (x + cw, y, 1, 0), (x, y + ch, 0, 1), (x + cw, y + ch, 1, 1)):
            s.append_color(EDGE, rect(cx - sx * n, cy - sy * t, n, t))
            s.append_color(EDGE, rect(cx - sx * t, cy - sy * n, t, n))

    def begin(self, _g, x, y):
        self.mode = None
        if not (self.tex and self.crop):
            return
        k, ox, oy = self.fit()
        self.at = ((x - ox) / k, (y - oy) / k)
        cx, cy, cw, ch = self.crop
        corners = [(cx, cy), (cx + cw, cy), (cx, cy + ch), (cx + cw, cy + ch)]
        i = min(range(4), key=lambda i: (corners[i][0] - self.at[0]) ** 2 + (corners[i][1] - self.at[1]) ** 2)
        if max(abs(corners[i][0] - self.at[0]), abs(corners[i][1] - self.at[1])) * k <= self.GRAB:
            self.mode, self.anchor = "corner", corners[3 - i]  # the opposite corner stays put
        elif cx <= self.at[0] <= cx + cw and cy <= self.at[1] <= cy + ch:
            self.mode, self.start = "move", self.crop
        else:
            self.mode, self.anchor = "new", self.at

    def update(self, _g, dx, dy):
        if not self.mode:
            return
        k = self.fit()[0]
        w, h = self.size()
        if self.mode == "move":
            self.crop = crop_move(self.start, dx / k, dy / k, w, h)
        else:
            box = crop_drag(self.anchor, (self.at[0] + dx / k, self.at[1] + dy / k), w, h, self.ratio)
            if min(box[2], box[3]) * k >= self.MIN:  # a click, or a box too small to grab again, keeps the old one
                self.crop = box
        self.queue_draw()


class Gallery(Gtk.Box):
    """Photos | Albums, a viewer with edits, select-and-save, and the phone's backup switch."""

    def __init__(self, win):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, vexpand=True)
        self.win, self.O = win, sys.modules[type(win).__module__]  # orbit.py, whether it runs as a script or not
        self.photos, self.tiles, self.thumbs, self.got = [], {}, {}, {}  # got: photo id -> its full file here
        self.waits, self.chosen, self.saving = {}, set(), None
        self.mode, self.album, self.grid_for, self.albums_loaded = "photos", None, None, False
        self.offset, self.busy, self.done = 0, False, True
        self.photo = self.orig = self.cur = self.path = self.saved = None
        self.idx, self.fetch_timer, self.watch, self.seen, self.syncing, self.r_sync = 0, 0, 0, None, False, False
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=150, vexpand=True)
        self.stack.add_named(self.build_grid(), "grid")
        self.stack.add_named(self.build_viewer(), "viewer")
        self.morph = morph.Morph()  # a photo grows out of its thumbnail, and back
        over = Gtk.Overlay(child=self.stack)
        over.add_overlay(self.morph)
        self.append(over)
        # in the window's top bar, right of "Gallery"
        self.seg = win.segmented([("photos", "Photos", None), ("albums", "Albums", None)], self.view)
        self.seg.add_css_class("small-seg")
        self.seg.select("photos")
        self.select_btn = Gtk.ToggleButton(css_classes=["chip"], valign=Gtk.Align.CENTER,
                                           tooltip_text="Choose photos to save or copy")
        self.select_btn.set_child(Adw.ButtonContent(icon_name="ph-check-square-symbolic", label="Select"))
        self.select_btn.connect("toggled", lambda b: self.selecting(b.get_active()))
        self.actions = [self.seg, self.select_btn]
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)  # before the window's Esc
        keys.connect("key-pressed", self.on_key)
        self.add_controller(keys)
        self.connect("map", self.shown)

    # ---------- building ----------
    def build_grid(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin_start=18, margin_end=18,
                       margin_top=8, margin_bottom=18)
        bar = Gtk.Box(spacing=10, css_classes=["pcard", "gbar"])
        self.back = self.O.icon_button("ph-arrow-left-symbolic", "Back to albums", lambda: self.view("albums"))
        self.where = Gtk.Label(xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END, css_classes=["who"])
        bar.append(self.back)
        bar.append(self.where)
        # the phone's own photo backup; hidden until the phone says how it's set (older phones can't say)
        self.backup_box = Gtk.Box(spacing=10, visible=False)
        self.backup_box.append(Gtk.Image(icon_name="ph-cloud-arrow-up-symbolic", css_classes=["sub"]))
        words = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
        words.append(Gtk.Label(label="Back up new photos to this computer", xalign=0))
        self.backup_note = Gtk.Label(xalign=0, css_classes=["faint", "small"], ellipsize=Pango.EllipsizeMode.END,
                                     max_width_chars=60)
        words.append(self.backup_note)
        self.backup_box.append(words)
        self.backup = Gtk.Switch(valign=Gtk.Align.CENTER, margin_start=6)
        self.backup.update_property([Gtk.AccessibleProperty.LABEL], ["Back up new photos to this computer"])
        self.backup.connect("notify::active", self.set_backup)
        self.backup_box.append(self.backup)
        bar.append(self.backup_box)
        page.append(bar)

        self.flow, self.photo_stack = self.grid_view()
        self.scroll = self.photo_stack.get_child_by_name("grid")
        self.scroll.connect("edge-reached", lambda _w, pos: pos == Gtk.PositionType.BOTTOM and self.load(more=True))
        self.album_flow, self.album_stack = self.grid_view()
        self.content = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, vexpand=True)
        self.content.add_named(self.photo_stack, "photos")
        self.content.add_named(self.album_stack, "albums")
        over = Gtk.Overlay(child=self.content)
        over.add_overlay(self.build_selbar())
        page.append(over)
        return page

    @staticmethod
    def grid_view():
        """A grid that scrolls, and a note in its place when there is nothing to show."""
        # shortcut: one widget per photo loaded; fine for a few thousand, switch to Gtk.GridView if people scroll further
        flow = Gtk.FlowBox(homogeneous=True, min_children_per_line=2, max_children_per_line=30, column_spacing=8,
                           row_spacing=8, valign=Gtk.Align.START, selection_mode=Gtk.SelectionMode.NONE)
        stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        stack.add_named(Gtk.ScrolledWindow(child=flow, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER), "grid")
        note = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER)
        note.icon = Gtk.Image(icon_name="ph-images-symbolic", pixel_size=44, css_classes=["faint"], margin_bottom=4)
        note.spin = Adw.Spinner(width_request=32, height_request=32, margin_bottom=4)
        note.title = Gtk.Label(css_classes=["np-title"], wrap=True, justify=Gtk.Justification.CENTER)
        note.sub = Gtk.Label(css_classes=["sub"], wrap=True, justify=Gtk.Justification.CENTER, max_width_chars=50)
        for w in (note.icon, note.spin, note.title, note.sub):
            note.append(w)
        stack.add_named(note, "note")
        stack.note = note
        return flow, stack

    @staticmethod
    def say(stack, title, sub="", busy=False):
        """An empty state in plain words, instead of the grid."""
        n = stack.note
        n.icon.set_visible(not busy)
        n.spin.set_visible(busy)
        n.title.set_label(title)
        n.sub.set_label(sub)
        n.sub.set_visible(bool(sub))
        stack.set_visible_child_name("note")

    def build_selbar(self):
        bar = Gtk.Box(spacing=10, css_classes=["gselbar"])
        self.sel_label = Gtk.Label(xalign=0, css_classes=["who"], width_chars=15)
        bar.append(self.sel_label)
        self.sel_save = Gtk.Button(css_classes=["btn", "primary"])
        self.sel_save.set_child(Adw.ButtonContent(icon_name="ph-download-simple-symbolic", label="Save to this computer"))
        self.sel_save.connect("clicked", lambda *_: self.save_chosen())
        self.sel_copy = Gtk.Button(css_classes=["btn"], tooltip_text="Copy one photo to paste it anywhere")
        self.sel_copy.set_child(Adw.ButtonContent(icon_name="ph-copy-symbolic", label="Copy"))
        self.sel_copy.connect("clicked", lambda *_: self.copy_chosen())
        bar.append(self.sel_save)
        bar.append(self.sel_copy)
        bar.append(self.O.icon_button("ph-x-symbolic", "Stop selecting (Esc)", lambda: self.select_btn.set_active(False)))
        self.selbar = Gtk.Revealer(child=bar, transition_type=Gtk.RevealerTransitionType.SLIDE_UP,
                                   halign=Gtk.Align.CENTER, valign=Gtk.Align.END, margin_bottom=18)
        return self.selbar

    def build_viewer(self):
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_start=18, margin_end=18,
                    margin_top=8, margin_bottom=18)
        head = Gtk.Box(spacing=12)
        head.append(self.O.icon_button("ph-x-symbolic", "Back to the photos (Esc)", self.close_viewer))
        names = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
        self.v_name = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, css_classes=["who"])
        self.v_meta = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, css_classes=["when"])
        names.append(self.v_name)
        names.append(self.v_meta)
        head.append(names)
        self.v_spin = Adw.Spinner(visible=False)
        self.v_state = Gtk.Label(css_classes=["small", "sub"])
        head.append(self.v_spin)
        head.append(self.v_state)
        v.append(head)

        self.canvas = Canvas()
        stage = Gtk.Overlay(child=self.canvas, css_classes=["gstage"], vexpand=True)
        self.prev_btn = self.O.icon_button("ph-caret-left-symbolic", "Previous photo (Left arrow)",
                                           lambda: self.step(-1), ("gnav",))
        self.next_btn = self.O.icon_button("ph-caret-right-symbolic", "Next photo (Right arrow)",
                                           lambda: self.step(1), ("gnav",))
        for b, side in ((self.prev_btn, Gtk.Align.START), (self.next_btn, Gtk.Align.END)):
            b.set_halign(side)
            b.set_margin_start(14)
            b.set_margin_end(14)
            stage.add_overlay(b)
        v.append(stage)

        self.bottom = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=120)
        self.bottom.add_named(self.build_tools(), "tools")
        self.bottom.add_named(self.build_cropbar(), "crop")
        v.append(self.bottom)
        return v

    def build_tools(self):
        bar = Gtk.Box(spacing=6, css_classes=["gtools"])

        def tool(icon, label, fn):
            return self.win.pill_button(icon, label, fn, ["sq", "small-sq"])
        turn = GdkPixbuf.PixbufRotation
        self.edit_btns = [
            tool("ph-arrow-counter-clockwise-symbolic", "Rotate left",
                 lambda: self.apply(self.cur.rotate_simple(turn.COUNTERCLOCKWISE))),
            tool("ph-arrow-clockwise-symbolic", "Rotate right", lambda: self.apply(self.cur.rotate_simple(turn.CLOCKWISE))),
            tool("ph-flip-horizontal-symbolic", "Flip", lambda: self.apply(self.cur.flip(True))),
            tool("ph-crop-symbolic", "Crop", self.start_crop),
            self.build_resize()]
        for b in self.edit_btns:
            bar.append(b)
        bar.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))
        self.reset_btn = Gtk.Button(css_classes=["btn"], tooltip_text="Undo all edits")
        self.reset_btn.set_child(Adw.ButtonContent(icon_name="ph-arrow-bend-up-left-symbolic", label="Reset"))
        self.reset_btn.connect("clicked", lambda *_: self.apply(self.orig))
        bar.append(self.reset_btn)
        bar.append(Gtk.Box(hexpand=True))
        self.copy_btn = tool("ph-copy-symbolic", "Copy", self.copy)
        self.open_btn = tool("ph-arrow-square-out-symbolic", "Open in another app", self.open_elsewhere)
        self.send_btn = tool("ph-paper-plane-tilt-symbolic", "Send to the phone", self.send)
        self.save_btn = Gtk.Button(css_classes=["btn", "primary"],
                                   tooltip_text="Save the edited photo in Pictures/Orbit edits")
        self.save_btn.set_child(Adw.ButtonContent(icon_name="ph-floppy-disk-symbolic", label="Save a copy"))
        self.save_btn.connect("clicked", lambda *_: self.save())
        for b in (self.copy_btn, self.open_btn, self.send_btn, self.save_btn):
            bar.append(b)
        return bar

    def build_cropbar(self):
        bar = Gtk.Box(spacing=10, css_classes=["gtools"])
        self.ratio_seg = self.win.segmented([(k, k, None) for k, _r in RATIOS], self.pick_ratio)
        bar.append(self.ratio_seg)
        bar.append(Gtk.Label(label="Drag over the photo to choose what to keep", xalign=0, hexpand=True, margin_start=6,
                             css_classes=["faint", "small"]))
        cancel = Gtk.Button(label="Cancel", css_classes=["btn"])
        cancel.connect("clicked", lambda *_: self.end_crop())
        ok = Gtk.Button(label="Apply", css_classes=["btn", "primary"])
        ok.connect("clicked", lambda *_: self.do_crop())
        bar.append(cancel)
        bar.append(ok)
        return bar

    def build_resize(self):
        btn = self.win.pill_button("ph-resize-symbolic", "Resize", lambda: (self.preset(1), pop.popup()), ["sq", "small-sq"])
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.append(Gtk.Label(label="Resize", xalign=0, css_classes=["sechead"]))
        row = Gtk.Box(spacing=8)
        self.rw, self.rh = Gtk.SpinButton.new_with_range(1, 2, 1), Gtk.SpinButton.new_with_range(1, 2, 1)
        for spin, name in ((self.rw, "Width"), (self.rh, "Height")):
            spin.set_tooltip_text(name)
            spin.update_property([Gtk.AccessibleProperty.LABEL], [name])
            spin.connect("value-changed", self.follow)
        self.lock = Gtk.ToggleButton(icon_name="ph-link-symbolic", active=True, css_classes=["flat"],
                                     valign=Gtk.Align.CENTER, tooltip_text="Keep the photo's shape")
        self.lock.update_property([Gtk.AccessibleProperty.LABEL], ["Keep the photo's shape"])
        for w in (self.rw, Gtk.Label(label="×", css_classes=["sub"]), self.rh, self.lock):
            row.append(w)
        box.append(row)
        presets = Gtk.Box(spacing=6)
        for label, k in (("50%", 0.5), ("25%", 0.25), ("Full HD (1920)", 0)):
            presets.append(self.win.chip(label, lambda k=k: self.preset(k)))
        box.append(presets)
        self.r_now = Gtk.Label(xalign=0, css_classes=["faint", "small"])
        box.append(self.r_now)
        go = Gtk.Button(label="Resize", css_classes=["btn", "primary"])
        go.connect("clicked", lambda *_: (pop.popdown(), self.do_resize()))
        box.append(go)
        pop = self.resize_pop = Gtk.Popover(child=box, css_classes=["gpop"])
        pop.set_parent(btn)
        return btn

    # ---------- the grid: pages of photos, albums ----------
    def shown(self, *_):
        self.check()
        if not self.watch:  # while the page shows: notice the phone coming, going or changing
            self.watch = GLib.timeout_add_seconds(2, self.check)

    def check(self):
        if not self.get_mapped():
            self.watch = 0
            return False
        key = (self.win.ph["online"], getattr(self.win, "cur_phone", None))
        if key != self.seen:
            self.seen, self.albums_loaded, self.grid_for = key, False, None
            self.backup_box.set_visible(False)
            if key[0]:
                self.win.link.request({"t": "backup"}, self.got_backup)
            if self.album:
                self.open_album(self.album)
            else:
                self.view(self.mode)
        return True

    def view(self, key):
        """Photos: all of them, newest first. Albums: the phone's albums; one opens in place."""
        self.seg.select(key)
        self.mode, self.album = key, None
        self.select_btn.set_sensitive(key == "photos")
        if key == "albums":
            self.select_btn.set_active(False)
            self.content.set_visible_child_name("albums")
            if not self.albums_loaded:
                self.load_albums()
        else:
            self.content.set_visible_child_name("photos")
            if self.grid_for != "":
                self.load()
        self.sync_where()

    def open_album(self, a):
        self.album = a
        self.content.set_visible_child_name("photos")
        self.select_btn.set_sensitive(True)
        if self.grid_for != a["id"]:
            self.load()
        self.sync_where()

    def sync_where(self):
        a = self.album
        self.back.set_visible(bool(a))
        self.where.set_label(f"{a.get('name') or 'Album'} · {count(a.get('count', 0))}" if a else
                             "Albums" if self.mode == "albums" else "All photos · newest first")

    def load(self, more=False):
        """A page of thumbnails; more pages as you scroll. Each photo shows once (the ids are remembered)."""
        if more and (self.busy or self.done):
            return
        if not self.win.ph["online"]:
            if not more:
                self.say(self.photo_stack, "Connect the phone to see its photos",
                         "Open Orbit Link on the phone, on the same Wi-Fi as this computer")
            return
        album = self.album["id"] if self.album else ""
        if not more:
            self.grid_for = album
            self.say(self.photo_stack, "Getting the photos…", busy=True)
        self.busy = True
        self.win.link.request({"t": "gallery", "n": PAGE, "offset": self.offset if more else 0, "album": album},
                              lambda r: album == self.grid_for and self.got_photos(r, more))

    def got_photos(self, r, more):
        self.busy = False
        if not more:
            self.flow.remove_all()
            self.photos, self.tiles, self.offset = [], {}, 0
            self.chosen.clear()
            self.sync_sel()
            self.scroll.get_vadjustment().set_value(0)
        photos = (r.get("photos") or []) if r.get("ok") else []
        self.offset += len(photos)
        before = len(self.photos)
        for p in photos:
            if p.get("id") not in self.tiles:
                self.add_tile(p)
        # a short page is the end; a page of only repeats means the phone can't page (older Orbit): stop
        self.done = len(photos) < PAGE or len(self.photos) == before
        if self.photos:
            self.photo_stack.set_visible_child_name("grid")
            if not self.done:
                GLib.idle_add(self.fill)
        elif not r.get("ok"):
            self.say(self.photo_stack, r.get("msg") or "Couldn't read the phone's photos")
        else:
            self.say(self.photo_stack, "This album is empty" if self.album else "No photos on the phone yet")
        if self.stack.get_visible_child_name() == "viewer":
            self.next_btn.set_visible(self.idx < len(self.photos) - 1)

    def fill(self):
        """Not tall enough to scroll yet: get the next page, until it is."""
        adj = self.scroll.get_vadjustment()
        if adj.get_upper() <= adj.get_page_size() + 40:
            self.load(more=True)
        return False

    @staticmethod
    def picture(tex, w, h):
        """A thumbnail filling its tile. The empty box beneath sets the tile's size, so no photo's shape can."""
        over = Gtk.Overlay(child=Gtk.Box(width_request=w, height_request=h, css_classes=[] if tex else ["gthumb"]))
        if tex:
            over.add_overlay(Gtk.Picture(paintable=tex, content_fit=Gtk.ContentFit.COVER, can_shrink=True,
                                         css_classes=["gthumb"], overflow=Gtk.Overflow.HIDDEN))
        return over

    def add_tile(self, p):
        try:
            tex = Gdk.Texture.new_from_bytes(GLib.Bytes.new(base64.b64decode(p["thumb"])))
        except (GLib.Error, ValueError, KeyError, TypeError):
            return
        over = self.picture(tex, TILE, TILE)
        btn = Gtk.Button(child=over, css_classes=["flat", "gtile"], tooltip_text=p.get("name", ""))
        btn.update_property([Gtk.AccessibleProperty.LABEL], [f"Open {p.get('name') or 'photo'}"])
        btn.tick = Gtk.Image(icon_name="ph-check-circle-symbolic", css_classes=["gtick"], halign=Gtk.Align.END,
                             valign=Gtk.Align.START, margin_top=8, margin_end=8, can_target=False,
                             visible=self.select_btn.get_active())
        over.add_overlay(btn.tick)
        path = self.local(p)
        if path:  # here already: it drags into other apps as a file, like the home page's gallery
            self.win.make_draggable(btn, path)
        btn.connect("clicked", lambda b: self.tapped(p, b))
        self.thumbs[p["id"]] = tex
        self.tiles[p["id"]] = btn
        self.photos.append(p)
        self.flow.append(btn)

    def load_albums(self):
        if not self.win.ph["online"]:
            return self.say(self.album_stack, "Connect the phone to see its albums",
                            "Open Orbit Link on the phone, on the same Wi-Fi as this computer")
        self.say(self.album_stack, "Getting the albums…", busy=True)
        self.win.link.request({"t": "albums"}, self.got_albums)

    def got_albums(self, r):
        self.album_flow.remove_all()
        albums = (r.get("albums") or []) if r.get("ok") else []
        for a in albums:
            try:
                tex = Gdk.Texture.new_from_bytes(GLib.Bytes.new(base64.b64decode(a.get("cover") or "")))
            except (GLib.Error, ValueError):
                tex = None
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            box.append(self.picture(tex, TILE, 150))
            box.append(Gtk.Label(label=a.get("name") or "Album", xalign=0, ellipsize=Pango.EllipsizeMode.END,
                                 css_classes=["who"], margin_top=6))
            box.append(Gtk.Label(label=count(a.get("count", 0)), xalign=0, css_classes=["when"]))
            btn = Gtk.Button(child=box, css_classes=["flat", "gtile"], tooltip_text=f"Open {a.get('name') or 'album'}")
            btn.connect("clicked", lambda _b, a=a: self.open_album(a))
            self.album_flow.append(btn)
        self.albums_loaded = bool(r.get("ok"))
        if albums:
            self.album_stack.set_visible_child_name("grid")
        else:
            self.say(self.album_stack, r.get("msg") or "Couldn't read the albums" if not r.get("ok")
                     else "No albums on the phone yet")

    # ---------- getting a full photo ----------
    def local(self, p):
        """Where the full photo already is on this computer, if it is."""
        path = self.got.get(p["id"]) or os.path.join(self.O.DOWNLOADS, os.path.basename(p.get("name") or ""))
        return path if os.path.isfile(path) else None

    def fetch(self, p, done, failed):
        """done(path) once the full photo is here: at once when it already is, else when the phone has sent it
        (orbit.py calls what we leave in win.photo_wanted with the finished file's path)."""
        path = self.local(p)
        if path:
            return done(path)
        name = os.path.basename(p.get("name") or "")
        asked = name in self.waits
        self.waits.setdefault(name, []).append(done)
        if asked:  # on its way already; a second copy would land as "name (1)"
            return

        def landed(path):
            self.got[p["id"]] = path
            if p["id"] in self.tiles:
                self.win.make_draggable(self.tiles[p["id"]], path)
            for cb in self.waits.pop(name, []):
                cb(path)

        def answer(r):
            if not r.get("ok"):
                self.waits.pop(name, None)
                self.win.photo_wanted.pop(name, None)
                self.win.toast(r.get("msg") or "The phone couldn't send the photo")
                failed()
        # shortcut: matched by file name (all the "received" event has); a photo that never lands keeps its spinner
        self.win.photo_wanted[name] = landed
        self.win.link.request({"t": "photo", "photo": p["id"]}, answer)

    # ---------- the viewer ----------
    def open_viewer(self, i):
        tile = self.tiles.get(self.photos[i]["id"])
        if tile and tile.get_mapped() and self.stack.get_visible_child_name() == "grid":
            grid, thumb = morph.picture(self.stack.get_visible_child()), morph.picture(tile)
            morph.switch(self.stack, "viewer")
            self.morph.run(lambda: morph.bounds(tile, self.stack), self.win.morph_colors(), thumb,
                           morph.live(self.stack.get_visible_child()), bg=grid)
        else:
            self.stack.set_visible_child_name("viewer")
        for w in self.actions:
            w.set_visible(False)
        self.show_photo(i)
        self.canvas.grab_focus()  # so Esc and the arrow keys come here, not to the window

    def show_photo(self, i):
        self.idx, p = i, self.photos[i]
        self.photo, self.orig, self.cur, self.path, self.saved = p, None, None, None, None
        self.end_crop()
        self.canvas.show(self.thumbs.get(p["id"]))  # the thumbnail at once; the full photo follows
        self.v_name.set_label(p.get("name") or "Photo")
        self.describe()
        self.state("Getting the full photo…", busy=True)
        self.prev_btn.set_visible(i > 0)
        self.next_btn.set_visible(i < len(self.photos) - 1)
        if i >= len(self.photos) - 3:
            self.load(more=True)
        if self.fetch_timer:
            GLib.source_remove(self.fetch_timer)
        self.fetch_timer = GLib.timeout_add(200, self.fetch_shown, p)  # a held arrow key doesn't ask for every photo
        self.sync_tools()

    def fetch_shown(self, p):
        self.fetch_timer = 0
        self.fetch(p, lambda path: self.arrived(p, path),
                   lambda: self.photo is p and self.state("The phone couldn't send this photo"))
        return False

    def arrived(self, p, path):
        if self.photo is not p:
            return
        self.path = path
        try:
            stream = Gio.File.new_for_path(path).read(None)
        except GLib.Error:
            return self.state("Couldn't open the photo")
        GdkPixbuf.Pixbuf.new_from_stream_async(stream, None, lambda _s, res: self.loaded(p, res))

    def loaded(self, p, res):
        try:
            pb = GdkPixbuf.Pixbuf.new_from_stream_finish(res)
        except GLib.Error:
            pb = None
        if self.photo is not p:
            return
        if not pb:
            self.sync_tools()
            return self.state("This kind of photo can't be shown here. Open it in another app")
        self.orig = pb.apply_embedded_orientation() or pb  # phones often save photos sideways plus a note to turn them
        self.apply(self.orig)

    def describe(self):
        bits = [when(self.photo.get("time"))]
        if self.cur:
            bits.append(f"{self.cur.get_width()} × {self.cur.get_height()}")
        if self.path and os.path.isfile(self.path):
            bits.append(GLib.format_size(os.path.getsize(self.path)))
        self.v_meta.set_label(" · ".join(b for b in bits if b))

    def state(self, text, accent=False, busy=False):
        self.v_spin.set_visible(busy)
        self.v_state.set_label(text)
        self.v_state.set_css_classes(["small", "acc-ink" if accent else "sub"])

    def sync_tools(self):
        full, edited = self.cur is not None, self.cur is not self.orig
        for b in self.edit_btns + [self.copy_btn]:
            b.set_sensitive(full)
        self.open_btn.set_sensitive(bool(self.path))
        self.send_btn.set_sensitive(bool(self.path))
        self.reset_btn.set_sensitive(edited)
        self.save_btn.set_sensitive(edited and not self.saved)

    def step(self, d):
        i = self.idx + d
        if 0 <= i < len(self.photos) and not self.cropping():
            self.show_photo(i)

    def close_viewer(self):
        if self.fetch_timer:
            GLib.source_remove(self.fetch_timer)
            self.fetch_timer = 0
        self.end_crop()
        tile = self.tiles.get(self.photo["id"]) if self.photo else None
        shown = morph.picture(self.stack.get_visible_child()) if tile and self.get_mapped() else None
        self.photo = self.orig = self.cur = None  # let the big pictures go
        self.canvas.show(None)
        if shown:
            morph.switch(self.stack, "grid")
            self.morph.run(lambda: morph.bounds(tile, self.stack), self.win.morph_colors(), morph.live(tile), shown,
                           opening=False)
        else:
            self.stack.set_visible_child_name("grid")
        for w in self.actions:
            w.set_visible(True)
        if self.idx < len(self.photos) and self.photos[self.idx]["id"] in self.tiles:
            self.tiles[self.photos[self.idx]["id"]].grab_focus()  # back where you were in the grid

    # ---------- edits: on a copy in memory, until Save a copy ----------
    def apply(self, pb):
        """Show an edit (or the photo as it came): nothing is written anywhere yet."""
        self.cur, self.saved = pb, None
        self.canvas.show(Gdk.Texture.new_for_pixbuf(pb))
        edited = pb is not self.orig
        self.state("Edited · not saved yet" if edited else "", accent=edited)
        self.describe()
        self.sync_tools()

    def cropping(self):
        return self.bottom.get_visible_child_name() == "crop"

    def start_crop(self):
        self.portrait = self.cur.get_height() > self.cur.get_width()
        for key, r in RATIOS:  # a tall photo gets tall shapes: 3:4, 9:16
            if r and r != 1:
                self.ratio_seg.buttons[key].get_child().set_label(":".join(key.split(":")[::-1]) if self.portrait else key)
        self.ratio_seg.select("Free")
        self.pick_ratio("Free")
        self.bottom.set_visible_child_name("crop")

    def pick_ratio(self, key):
        r = dict(RATIOS)[key]
        self.canvas.ratio = 1 / r if r and self.portrait else r
        self.canvas.show(self.canvas.tex, crop_fit(self.cur.get_width(), self.cur.get_height(), self.canvas.ratio))

    def end_crop(self):
        self.canvas.ratio = None
        self.canvas.show(self.canvas.tex)
        self.bottom.set_visible_child_name("tools")

    def do_crop(self):
        w, h = self.cur.get_width(), self.cur.get_height()
        x, y, cw, ch = crop_box(self.canvas.crop, w, h)
        self.end_crop()
        if (cw, ch) != (w, h):
            self.apply(self.cur.new_subpixbuf(x, y, cw, ch).copy())

    def preset(self, k):
        """Fill in a size: k times the photo (k=1: as it is now; 0: Full HD's 1920 on the long side)."""
        w, h = self.cur.get_width(), self.cur.get_height()
        self.r_sync = True
        self.rw.set_range(1, w)  # smaller only: a bigger photo has no more detail, just a bigger file
        self.rh.set_range(1, h)
        nw, nh = scaled(w, h, k or 1920 / max(w, h))
        self.rw.set_value(nw)
        self.rh.set_value(nh)
        self.r_sync = False
        self.r_now.set_label(f"Now {w} × {h}")

    def follow(self, spin):
        """With the lock on, the other side keeps the photo's shape."""
        if self.r_sync or not self.lock.get_active() or not self.cur:
            return
        w, h = self.cur.get_width(), self.cur.get_height()
        self.r_sync = True
        if spin is self.rw:
            self.rh.set_value(resize_dims(w, h, new_w=spin.get_value_as_int())[1])
        else:
            self.rw.set_value(resize_dims(w, h, new_h=spin.get_value_as_int())[0])
        self.r_sync = False

    def do_resize(self):
        nw, nh = self.rw.get_value_as_int(), self.rh.get_value_as_int()
        if (nw, nh) != (self.cur.get_width(), self.cur.get_height()):
            self.apply(self.cur.scale_simple(nw, nh, GdkPixbuf.InterpType.BILINEAR))

    # ---------- handing it on ----------
    def output(self):
        """The file to hand on: the photo as it came, or (edited) a saved copy."""
        return self.path if self.cur is self.orig else self.saved or self.save()

    def save(self):
        try:
            os.makedirs(EDITS, exist_ok=True)
            path = copy_path(EDITS, self.photo.get("name"))
            opaque(self.cur).savev(path, "jpeg", ["quality"], ["92"])
        except (OSError, GLib.Error) as e:
            self.win.toast(f"Couldn't save the copy: {getattr(e, 'message', None) or e}")
            return None
        self.saved = path
        self.win.toast("Saved to Pictures/Orbit edits")
        self.state("Saved to Pictures/Orbit edits")
        self.sync_tools()
        return path

    def copy(self):
        self.get_clipboard().set(Gdk.Texture.new_for_pixbuf(self.cur))
        self.win.toast("Copied")

    def open_elsewhere(self):
        path = self.output()
        try:
            path and Gio.AppInfo.launch_default_for_uri(Gio.File.new_for_path(path).get_uri(), None)
        except GLib.Error:
            self.win.toast("No app on this computer opens this kind of photo")

    def send(self):
        path = self.output()
        if path:
            self.win.ask({"t": "send_file", "path": path}, "Sent to the phone")

    # ---------- choosing several ----------
    def tapped(self, p, btn):
        if not self.select_btn.get_active():
            return self.open_viewer(self.photos.index(p))
        self.chosen ^= {p["id"]}
        (btn.add_css_class if p["id"] in self.chosen else btn.remove_css_class)("chosen")
        self.sync_sel()

    def selecting(self, on):
        self.saving = None  # leaving stops a save after the photo on its way
        self.chosen.clear()
        for btn in self.tiles.values():
            btn.tick.set_visible(on)
            btn.remove_css_class("chosen")
        self.selbar.set_reveal_child(on)
        self.sync_sel()

    def sync_sel(self):
        n = len(self.chosen)
        self.sel_label.set_label(f"{n} selected" if n else "Tap photos to choose")
        self.sel_save.set_sensitive(n > 0 and not self.saving)
        self.sel_copy.set_sensitive(n == 1 and not self.saving)

    def save_chosen(self):
        todo = [p for p in self.photos if p["id"] in self.chosen]
        self.saving = {"todo": todo, "n": len(todo), "last": ""}
        self.sync_sel()
        self.save_next(self.saving)

    def save_next(self, job):
        """One photo at a time: the computer takes only a few files from the phone at once."""
        if job is not self.saving:
            return False
        if not job["todo"]:
            folder = os.path.dirname(job["last"]).replace(GLib.get_home_dir() + os.sep, "")
            self.win.toast(f"Saved {'the photo' if job['n'] == 1 else count(job['n'])} to {folder}")
            self.select_btn.set_active(False)
            return False
        p = job["todo"].pop(0)
        self.sel_label.set_label(f"Saving {job['n'] - len(job['todo'])} of {job['n']}…")
        self.fetch(p, lambda path: (job.update(last=path), GLib.idle_add(self.save_next, job)),
                   lambda: job is self.saving and (setattr(self, "saving", None), self.sync_sel()))
        return False

    def copy_chosen(self):
        p = next(p for p in self.photos if p["id"] in self.chosen)
        self.sel_label.set_label("Copying…")
        self.fetch(p, self.copy_file, self.sync_sel)

    def copy_file(self, path):
        try:
            pb = GdkPixbuf.Pixbuf.new_from_file(path)
            self.get_clipboard().set(Gdk.Texture.new_for_pixbuf(pb.apply_embedded_orientation() or pb))
            self.win.toast("Copied")
        except GLib.Error:
            self.win.toast("Couldn't copy this photo")
        self.sync_sel()

    # ---------- backup, keys ----------
    def got_backup(self, r):
        """The phone's answer, asked or set: {"ok", "on", "note"}. Older phones can't answer: no switch then."""
        self.backup_box.set_visible(bool(r.get("ok")))
        if not r.get("ok"):
            return
        self.syncing = True
        self.backup.set_active(bool(r.get("on")))
        self.syncing = False
        self.backup_note.set_label(r.get("note") or "")
        self.backup_note.set_visible(bool(r.get("note")))

    def set_backup(self, sw, _p):
        if self.syncing:
            return
        on = sw.get_active()

        def done(r):
            if r.get("ok"):
                return self.got_backup(r)
            self.win.toast(r.get("msg") or "The phone couldn't change photo backup")
            self.syncing = True
            sw.set_active(not on)
            self.syncing = False
        self.win.link.request({"t": "backup", "on": on}, done)

    def on_key(self, _c, key, _code, _state):
        focus = self.get_root().get_focus() if self.get_root() else None
        if focus and focus.get_ancestor(Gtk.Popover):  # typing a size: the resize box keeps its keys
            return False
        if self.stack.get_visible_child_name() == "viewer":
            if key == Gdk.KEY_Escape:
                self.end_crop() if self.cropping() else self.close_viewer()
                return True
            if key in (Gdk.KEY_Left, Gdk.KEY_Right) and not self.cropping():
                self.step(-1 if key == Gdk.KEY_Left else 1)
                return True
        elif key == Gdk.KEY_Escape and self.select_btn.get_active():
            self.select_btn.set_active(False)
            return True
        return False


def selftest():
    import tempfile
    # crop: from the corner that stays put to the pointer, always inside the photo
    assert crop_drag((10, 10), (50, 40), 100, 80) == (10, 10, 40, 30)
    assert crop_drag((50, 40), (10, 10), 100, 80) == (10, 10, 40, 30)  # dragged up and left
    assert crop_drag((90, 70), (150, 120), 100, 80) == (90, 70, 10, 10)  # stops at the edges
    assert crop_drag((-5, 200), (10, 10), 100, 80) == (0, 10, 10, 70)  # a corner outside the photo comes in
    assert crop_drag((0, 0), (40, 10), 100, 80, 1.0) == (0, 0, 40, 40)  # 1:1 grows the short side
    x, y, w, h = crop_drag((0, 0), (200, 10), 100, 80, 16 / 9)  # wider than the photo: shrinks, keeps 16:9
    assert (x, y, w) == (0, 0, 100) and abs(w / h - 16 / 9) < 1e-9
    assert crop_drag((60, 60), (0, 0), 100, 80, 4 / 3) == (0, 15, 60, 45)  # up-left, kept inside, still 4:3
    assert crop_drag((30, 30), (30, 30), 100, 80, 4 / 3) == (30, 30, 0, 0)  # a click is no box
    assert crop_move((10, 10, 40, 30), 100, -100, 100, 80) == (60, 0, 40, 30)
    assert crop_fit(400, 300) == (0, 0, 400, 300)
    assert crop_fit(400, 300, 1.0) == (50, 0, 300, 300)
    assert crop_fit(400, 300, 16 / 9) == (0, 37.5, 400, 225)
    assert crop_fit(300, 400, 9 / 16) == (37.5, 0, 225, 400)
    assert crop_box((-3.4, 2.6, 500, 10.2), 400, 300) == (0, 3, 400, 10)
    assert crop_box((399.7, 10, 0.2, 0.2), 400, 300) == (399, 10, 1, 1)
    # resize
    assert resize_dims(4000, 3000, new_w=2000) == (2000, 1500)
    assert resize_dims(4000, 3000, new_h=1000) == (1333, 1000)
    assert resize_dims(4000, 3000, new_w=10, new_h=10, keep=False) == (10, 10)
    assert resize_dims(4000, 3, new_w=10) == (10, 1)  # never 0 pixels
    assert scaled(4032, 3024, 0.5) == (2016, 1512) and scaled(4032, 3024, 0.25) == (1008, 756)
    assert scaled(4032, 3024, 1920 / 4032) == (1920, 1440)
    assert scaled(3024, 4032, 1920 / 4032) == (1440, 1920)
    assert scaled(1000, 800, 1920 / 1000) == (1000, 800)  # never bigger
    assert scaled(3, 1, 0.1) == (1, 1)
    # a saved copy never replaces a file, and the phone's name can't leave the folder
    with tempfile.TemporaryDirectory() as d:
        first = copy_path(d, "IMG_1.jpeg")
        assert os.path.basename(first) == "IMG_1 (edited).jpg"
        open(first, "w").close()
        assert os.path.basename(copy_path(d, "IMG_1.jpeg")) == "IMG_1 (edited) 2.jpg"
        open(os.path.join(d, "IMG_1 (edited) 2.jpg"), "w").close()
        assert os.path.basename(copy_path(d, "IMG_1.jpeg")) == "IMG_1 (edited) 3.jpg"
        assert os.path.dirname(copy_path(d, "../../etc/x.png")) == d
        assert os.path.basename(copy_path(d, None)) == "photo (edited).jpg"
    assert count(1) == "1 photo" and count(3) == "3 photos" and when(0) == ""
    pb = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, 4, 3)
    pb.fill(0x00000000)  # fully see-through black → white once flattened
    flat = opaque(pb)
    assert not flat.get_has_alpha() and flat.get_pixels()[:3] == b"\xff\xff\xff"
    print("gallery selftest ok")


if __name__ == "__main__" and sys.argv[1:] == ["--selftest"]:
    selftest()
