"""The notepad, full size: notes with a title, light formatting, a checklist, pictures and a reminder, plus a timer
and an alarm on the phone. Notes live on this computer (orbitd keeps them, every phone mirrors them), so editing
works with the phone away; the timer and the alarm need it connected.

Formatting is plain text with light markdown markers (**bold**, _italic_, # heading, - list): phones and other
apps show it as typed, this page draws it."""
import datetime
import os
import re
import secrets
import sys
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Adw, Gdk, GdkPixbuf, Gio, GLib, Graphene, Gtk, Pango  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))  # python -I leaves this folder out
import place  # noqa: E402

IMAGES = os.path.join(place.CONF_DIR, "note-images")  # orbitd's NOTE_IMAGES: <sha256>.jpg
SAVE_MS = 700  # typing stops this long, then the note saves
TIMERS = (1, 5, 10, 15, 25)

CSS = """
.np-side { border-right: 1px solid var(--o-line); }
.np-list, .np-list > row { background: none; }
.np-list > row { padding: 11px 12px; border-radius: 12px; margin-bottom: 2px; transition: background 120ms; }
.np-list > row:hover { background: alpha(var(--o-raise), 0.55); }
.np-list > row.on { background: var(--o-tile); box-shadow: inset 0 0 0 1px var(--o-line2); }
.np-head { font-size: 11.5px; font-weight: 600; color: var(--o-faint); padding: 12px 12px 6px 12px; }
.np-rtitle { font-weight: 600; }
.np-snip { color: var(--o-muted); font-size: 12.5px; }
.np-badge { color: var(--o-faint); font-size: 11.5px; font-weight: 500; }
.np-badge image { -gtk-icon-size: 12px; }
.np-badge.acc { color: var(--o-acc-ink); }
.np-sheet { background: var(--o-tile); box-shadow: inset 0 0 0 1px var(--o-line); border-radius: 16px; }
.np-tools { padding: 8px 10px; border-bottom: 1px solid var(--o-line); }
button.np-tool, menubutton.np-tool > button { min-width: 34px; min-height: 34px; padding: 0; border-radius: 9px;
    background: none; box-shadow: none; color: var(--o-muted); transition: all 120ms; }
button.np-tool:hover, menubutton.np-tool > button:hover { background: var(--o-raise); color: var(--o-ink); }
button.np-tool:checked, menubutton.np-tool > button:checked { background: alpha(var(--o-acc), 0.13); color: var(--o-acc-ink); }
button.np-tool.bad:hover { color: var(--o-bad); background: alpha(var(--o-bad), 0.10); }
.np-sep { min-width: 1px; background: var(--o-line2); margin: 9px 6px; }
.np-state { color: var(--o-faint); font-size: 12px; }
.np-state image { -gtk-icon-size: 13px; }
.np-state.bad { color: var(--o-bad); }
entry.np-title, entry.np-title:focus-within { background: none; box-shadow: none; outline: none; padding: 0;
    min-height: 44px; font-size: 26px; font-weight: 700; letter-spacing: -0.5px; }
textview.np-body, textview.np-body > text { background: none; color: var(--o-ink); font-size: 15px; }
.np-hint { color: var(--o-faint); font-size: 15px; }
.np-remind { font-size: 12.5px; padding: 3px 10px; min-height: 0; border-radius: 99px; background: alpha(var(--o-acc), 0.12);
    color: var(--o-acc-ink); box-shadow: none; font-weight: 600; }
.np-remind:hover { background: alpha(var(--o-acc), 0.2); }
.np-remind.past { background: var(--o-raise); color: var(--o-muted); }
.np-remind image { -gtk-icon-size: 13px; }
.np-check { padding: 1px 6px; border-radius: 10px; }
.np-check:hover { background: alpha(var(--o-raise), 0.6); }
.np-check > button { opacity: 0; transition: opacity 120ms; }
.np-check:hover > button, .np-check:focus-within > button { opacity: 1; }
entry.np-itext { background: none; box-shadow: none; outline: none; min-height: 34px; padding: 0 2px; font-size: 14.5px; }
entry.np-itext.done { color: var(--o-faint); }
entry.np-itext.done text { text-decoration-line: line-through; }
entry.np-add { background: none; box-shadow: none; min-height: 36px; padding: 0 8px; color: var(--o-muted); }
entry.np-add:focus-within { background: var(--o-bg); box-shadow: inset 0 0 0 1px var(--o-line2); }
progressbar.np-prog trough { min-height: 4px; border-radius: 2px; background: var(--o-line2); min-width: 80px; }
progressbar.np-prog progress { min-height: 4px; border-radius: 2px; background: var(--o-acc); }
button.np-thumb { padding: 0; border-radius: 12px; box-shadow: inset 0 0 0 1px var(--o-line); background: var(--o-raise); }
button.np-x { min-width: 24px; min-height: 24px; padding: 0; margin: 6px; border-radius: 99px;
    background: alpha(black, 0.6); color: white; box-shadow: none; }
button.np-x image { -gtk-icon-size: 12px; }
button.np-x:hover { background: alpha(black, 0.8); }
popover.np-pop > contents { padding: 16px; border-radius: 16px; }
.np-pop calendar { border: none; border-radius: 12px; background: var(--o-bg); padding: 4px; }
.np-pop calendar > grid > label.day-number:selected { background: var(--o-acc); color: var(--o-on); border-radius: 8px; }
.np-pop spinbutton { font-family: "JetBrains Mono", monospace; border-radius: 10px; }
.np-colon { font-size: 18px; font-weight: 600; color: var(--o-muted); }
menubutton.np-act > button { font-size: 12.5px; padding: 4px 11px; min-height: 0; border-radius: 8px;
    background: var(--o-raise); box-shadow: none; font-weight: 500; transition: all 140ms; }
menubutton.np-act > button:hover { background: alpha(var(--o-acc), 0.14); }
menubutton.np-act > button:checked { background: var(--o-acc); color: var(--o-on); }
menubutton.np-act image { -gtk-icon-size: 13px; }
.np-count { font-family: "JetBrains Mono", monospace; font-weight: 500; }
button.np-countbtn { padding: 4px 12px; min-height: 0; border-radius: 99px; background: alpha(var(--o-acc), 0.12);
    color: var(--o-acc-ink); box-shadow: inset 0 0 0 1px alpha(var(--o-acc), 0.5); }
"""


# ---------------- pure helpers (covered by --selftest) ----------------
def wrap(text, s, e, mark):
    """Bold/italic around the selection, or off again when it has the markers. -> (edits, new selection);
    edits are (at, cut, put), last first, so each one leaves the earlier offsets alone."""
    n = len(mark)
    if s >= n and text[s - n:s] == mark and text[e:e + n] == mark:
        return [(e, n, ""), (s - n, n, "")], s - n, e - n
    if e - s >= 2 * n and text[s:s + n] == mark and text[e - n:e] == mark:
        return [(e - n, n, ""), (s, n, "")], s, e - 2 * n
    return [(e, 0, mark), (s, 0, mark)], s + n, e + n


def prefix_lines(text, s, e, prefix):
    """Heading/list: `prefix` at the start of every selected line, or off again when they all have it."""
    starts = [text.rfind("\n", 0, s) + 1] + [i + 1 for i in range(s, max(s, e - 1)) if text[i] == "\n"]
    on = all(text.startswith(prefix, i) for i in starts)
    n = len(prefix)
    edits = [(i, n, "") if on else (i, 0, prefix) for i in reversed(starts)]
    if on:
        return edits, max(starts[0], s - n), max(starts[0], e - n * len(starts))
    return edits, s + n, e + n * len(starts)


def apply_edits(text, edits):
    for at, cut, put in edits:
        text = text[:at] + put + text[at + cut:]
    return text


MD = (("h", re.compile(r"^#{1,3} .*$", re.M)), ("b", re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*")),
      ("i", re.compile(r"(?<![\w*])_(?=\S)(.+?)(?<=\S)_(?!\w)")))


def spans(text):
    """Where the editor draws bold, italic and headings: [(tag, start, end)]; "m" dims the markers themselves."""
    out = []
    for tag, rx in MD:
        for m in rx.finditer(text):
            out.append((tag, m.start(), m.end()))
            if tag == "h":
                out.append(("m", m.start(), text.index(" ", m.start()) + 1))
            else:
                out += [("m", m.start(), m.start(1)), ("m", m.end(1), m.end())]
    return out


def plain_line(line):
    return re.sub(r"^\s*(#{1,3}|[-*])\s+|\*\*|(?<!\w)_|_(?!\w)", "", line).strip()


def heading(n):
    """A note's name in the list: its title, else its first line, else its first checklist item."""
    if str(n.get("title") or "").strip():
        return str(n["title"]).strip()
    lines = [plain_line(l) for l in str(n.get("text") or "").splitlines()]
    items = [i.get("text", "") for i in n.get("items") or []]
    return next((l for l in lines if l), "") or (items[0] if items else "") or "Untitled"


def snippet(n, limit=140):
    """The line under the name: the body (less the line already used as the name), else what's left to do."""
    lines = [l for l in (plain_line(l) for l in str(n.get("text") or "").splitlines()) if l]
    if not str(n.get("title") or "").strip():
        lines = lines[1:]
    s = " · ".join(lines) or ", ".join(i.get("text", "") for i in n.get("items") or [] if not i.get("done"))
    return s[:limit]


def progress(items):
    return f"{sum(1 for i in items if i.get('done'))}/{len(items)}" if items else ""


def sink(items):
    """Done items go to the bottom; each group keeps its order."""
    return [i for i in items if not i["done"]] + [i for i in items if i["done"]]


def matches(n, q):
    hay = " ".join([str(n.get("title") or ""), str(n.get("text") or "")] + [i.get("text", "") for i in n.get("items") or []])
    return q.strip().lower() in hay.lower()


def order(notes):
    return sorted(notes, key=lambda n: (not n.get("pinned"), -(n.get("time") or 0)))


def text_of(n):
    """The whole note as plain text, for the clipboard."""
    parts = [str(n.get("title") or "").strip(), str(n.get("text") or "").strip(),
             "\n".join(f"- [{'x' if i['done'] else ' '}] {i['text']}" for i in n.get("items") or [])]
    return "\n\n".join(p for p in parts if p)


def hm(d):
    return f"{d.hour}:{d.minute:02d}"


def quick_time(kind, now):
    """The reminder chips: 'hour' (in an hour), 'tonight' (8 pm; None once that has passed), 'tomorrow' (9 am)."""
    d = datetime.datetime.fromtimestamp(now).replace(second=0, microsecond=0)
    if kind == "hour":
        return int(now // 60 * 60 + 3600)
    if kind == "tonight":
        t = d.replace(hour=20, minute=0).timestamp()
        return int(t) if t > now else None
    return int((d + datetime.timedelta(days=1)).replace(hour=9, minute=0).timestamp())


def when_label(ts, now):
    """A reminder's time: 'Today 20:00', 'Tomorrow 9:00', 'Fri 9:00', '3 Jan, 9:00'."""
    d, today = datetime.datetime.fromtimestamp(ts), datetime.datetime.fromtimestamp(now).date()
    days = (d.date() - today).days
    day = {0: "Today", 1: "Tomorrow", -1: "Yesterday"}.get(days)
    if day:
        return f"{day} {hm(d)}"
    if 1 < days < 7:
        return f"{d:%a} {hm(d)}"
    return f"{d.day} {d:%b}{'' if d.year == today.year else f' {d.year}'}, {hm(d)}"


def ago(ts, now):
    """When a note last changed, short: 'now', '5 min', '14:20', 'Yesterday', 'Mon', '12 Dec'."""
    if not ts:
        return ""
    if now - ts < 60:
        return "now"
    if now - ts < 3600:
        return f"{int((now - ts) // 60)} min"
    d, today = datetime.datetime.fromtimestamp(ts), datetime.datetime.fromtimestamp(now).date()
    days = (today - d.date()).days
    if days == 0:
        return hm(d)
    if days == 1:
        return "Yesterday"
    if days < 7:
        return f"{d:%a}"
    return f"{d.day} {d:%b}" + ("" if d.year == today.year else f" {d.year}")


def countdown(secs):
    h, r = divmod(max(0, int(secs)), 3600)
    return f"{h}:{r // 60:02d}:{r % 60:02d}" if h else f"{r // 60:02d}:{r % 60:02d}"


def phone_said(r, ok_text, fail_text, what):
    """The phone's own words about a timer or an alarm; phone apps from before these ask to be updated."""
    if "unknown request" in str(r.get("msg", "")).lower():
        return f"Update Orbit Link on the phone to set {what}"
    return r.get("msg") or (ok_text if r.get("ok") else fail_text)


# ---------------- small widgets ----------------
def icon_button(icon, label, cb, classes=("flat", "circular")):
    """Like orbit.py's: the name shows as a tooltip and to screen readers."""
    b = Gtk.Button(icon_name=icon, tooltip_text=label, valign=Gtk.Align.CENTER, css_classes=list(classes),
                   focus_on_click=False)
    b.update_property([Gtk.AccessibleProperty.LABEL], [label])
    b.connect("clicked", lambda *_: cb())
    return b


def menu_button(icon, label, popover, classes, text=None):
    b = Gtk.MenuButton(popover=popover, tooltip_text=label, css_classes=list(classes), valign=Gtk.Align.CENTER)
    b.set_child(Adw.ButtonContent(icon_name=icon, label=text) if text else Gtk.Image(icon_name=icon))
    b.update_property([Gtk.AccessibleProperty.LABEL], [label])
    return b


def spin(lo, hi, step=1, label=""):
    s = Gtk.SpinButton.new_with_range(lo, hi, step)
    s.set_numeric(True)
    s.connect("output", lambda w: w.set_text(f"{int(w.get_value()):02d}") or True)
    s.update_property([Gtk.AccessibleProperty.LABEL], [label])
    return s


def pop_box(title):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    box.append(Gtk.Label(label=title, xalign=0, css_classes=["sechead"]))
    return box


def clock_row(icon, hour, minute):
    row = Gtk.Box(spacing=6)
    row.append(Gtk.Image(icon_name=icon, css_classes=["sub"], margin_end=4))
    row.append(hour)
    row.append(Gtk.Label(label=":", css_classes=["np-colon"]))
    row.append(minute)
    return row


class Notepad(Gtk.Box):
    """Left: the notes, searchable, pinned first. Right: the open note. The window shows `actions` in its top bar."""

    def __init__(self, win):
        super().__init__(vexpand=True, css_classes=["notepad"])
        self.win = win
        self.cur = None  # the open note as edited here: id, items, images, remind, pinned (title and text: the widgets)
        self.base = None  # the stored copy of it as last seen; None while it's a new note not saved yet
        self.dirty = self.saving = self.loading = False
        self.save_src = self.hl_src = self.tick_src = 0
        self.thumbs, self.pinned_any, self.timer_end = {}, False, 0

        # ----- left: search, new, the list
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, width_request=320, css_classes=["np-side"])
        bar = Gtk.Box(spacing=8, margin_start=18, margin_end=14, margin_top=10, margin_bottom=8)
        self.search = Gtk.SearchEntry(placeholder_text="Search notes", hexpand=True)
        self.search.update_property([Gtk.AccessibleProperty.LABEL], ["Search notes"])
        self.search.connect("search-changed", lambda *_: self.render_list())
        bar.append(self.search)
        new = Gtk.Button(css_classes=["btn", "primary"], tooltip_text="New note (Ctrl+N)",
                         child=Adw.ButtonContent(icon_name="ph-plus-symbolic", label="New"))
        new.connect("clicked", lambda *_: self.new_note())
        bar.append(new)
        left.append(bar)
        self.list = Gtk.ListBox(css_classes=["np-list"], selection_mode=Gtk.SelectionMode.NONE,
                                margin_start=12, margin_end=10, margin_bottom=12)
        self.list.connect("row-activated", lambda _l, row: self.open(row.nid))
        self.list.set_header_func(self.list_header)
        self.empty = Gtk.Label(css_classes=["empty"], wrap=True, justify=Gtk.Justification.CENTER, margin_top=40)
        self.list.set_placeholder(self.empty)
        left.append(Gtk.ScrolledWindow(child=self.list, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER))
        self.append(left)

        # ----- right: the open note, or a word on what to do
        self.right = Gtk.Stack(hexpand=True, transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=120)
        start = Gtk.Button(label="New note", css_classes=["btn", "primary"], halign=Gtk.Align.CENTER)
        start.connect("clicked", lambda *_: self.new_note())
        self.right.add_named(Adw.StatusPage(icon_name="ph-notepad-symbolic", title="No note open", child=start,
                                            description="Pick one on the left, or start a new one. Notes are kept on "
                                                        "this computer and show on your phone too.",
                                            css_classes=["compact"]), "none")
        self.right.add_named(self.build_editor(), "note")
        self.append(self.right)

        # ----- the top bar: a running timer, then timer and alarm for the phone
        self.count_btn = Gtk.Button(css_classes=["np-countbtn"], visible=False, valign=Gtk.Align.CENTER,
                                    tooltip_text="Timer running on the phone")
        cb = Gtk.Box(spacing=6)
        cb.append(Gtk.Image(icon_name="ph-timer-symbolic"))
        self.count_lbl = Gtk.Label(css_classes=["np-count"])
        cb.append(self.count_lbl)
        self.count_btn.set_child(cb)
        self.count_btn.connect("clicked", lambda *_: self.timer_btn.popup())
        self.timer_btn = menu_button("ph-timer-symbolic", "Timer on the phone", self.build_timer(), ["np-act"], "Timer")
        self.alarm_btn = menu_button("ph-alarm-symbolic", "Alarm on the phone", self.build_alarm(), ["np-act"], "Alarm")
        self.actions = [self.count_btn, self.timer_btn, self.alarm_btn]

        keys = Gtk.ShortcutController(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        for trigger, fn in (("<Control>n", self.new_note), ("<Control>f", self.search.grab_focus),
                            ("<Control>b", lambda: self.format("b")), ("<Control>i", lambda: self.format("i"))):
            keys.add_shortcut(Gtk.Shortcut(trigger=Gtk.ShortcutTrigger.parse_string(trigger),
                                           action=Gtk.CallbackAction.new(lambda *_a, fn=fn: fn() or True)))
        self.add_controller(keys)
        self.connect("map", lambda *_: self.refresh())
        self.connect("unmap", lambda *_: self.flush())
        win.connect("close-request", lambda *_: self.flush() or False)
        Adw.StyleManager.get_default().connect("notify::dark", lambda *_: self.highlight())
        self.refresh()

    # ---------------- the editor ----------------
    def build_editor(self):
        sheet = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["np-sheet"], margin_start=22, margin_end=22,
                        margin_top=8, margin_bottom=22)
        tools = Gtk.Box(spacing=2, css_classes=["np-tools"])

        def tool(icon, label, cb):
            b = icon_button(icon, label, cb, ("np-tool",))
            tools.append(b)
            return b

        def sep():
            tools.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL, css_classes=["np-sep"]))
        tool("ph-text-b-symbolic", "Bold (Ctrl+B)", lambda: self.format("b"))
        tool("ph-text-italic-symbolic", "Italic (Ctrl+I)", lambda: self.format("i"))
        tool("ph-text-h-symbolic", "Heading", lambda: self.format("h"))
        tool("ph-list-bullets-symbolic", "Bulleted list", lambda: self.format("l"))
        sep()
        tool("ph-list-checks-symbolic", "Add a checklist item", self.show_checklist)
        tool("ph-paperclip-symbolic", "Attach pictures", self.attach)
        self.remind_btn = menu_button("ph-bell-symbolic", "Reminder", self.build_reminder(), ["np-tool"])
        tools.append(self.remind_btn)
        self.pin_btn = Gtk.ToggleButton(icon_name="ph-push-pin-symbolic", css_classes=["np-tool"], tooltip_text="Pin to the top",
                                        focus_on_click=False, valign=Gtk.Align.CENTER)
        self.pin_btn.update_property([Gtk.AccessibleProperty.LABEL], ["Pin to the top"])
        self.pin_btn.connect("toggled", self.pinned)
        tools.append(self.pin_btn)
        self.state = Gtk.Box(spacing=5, css_classes=["np-state"], hexpand=True, halign=Gtk.Align.END, margin_end=8)
        self.state_icon = Gtk.Image()
        self.state_lbl = Gtk.Label()
        self.state.append(self.state_icon)
        self.state.append(self.state_lbl)
        tools.append(self.state)
        tool("ph-copy-symbolic", "Copy all text", self.copy)
        tool("ph-trash-symbolic", "Delete note", self.delete).add_css_class("bad")
        sheet.append(tools)

        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_start=34, margin_end=34, margin_top=20,
                      margin_bottom=28)
        self.title = Gtk.Entry(placeholder_text="Title", css_classes=["np-title"], max_length=200)
        self.title.update_property([Gtk.AccessibleProperty.LABEL], ["Title"])
        self.title.connect("changed", self.changed)
        self.title.connect("activate", lambda *_: self.body.grab_focus())
        col.append(self.title)
        meta = Gtk.Box(spacing=10, margin_bottom=6)
        self.remind_chip = Gtk.Button(css_classes=["np-remind"], visible=False, tooltip_text="Change the reminder")
        self.remind_chip.connect("clicked", lambda *_: self.remind_btn.popup())
        meta.append(self.remind_chip)
        self.edited = Gtk.Label(css_classes=["faint", "small"], xalign=0)
        meta.append(self.edited)
        col.append(meta)

        self.buf = Gtk.TextBuffer()
        for name, props in (("b", {"weight": Pango.Weight.BOLD}), ("i", {"style": Pango.Style.ITALIC}),
                            ("h", {"weight": Pango.Weight.BOLD, "scale": 1.3}), ("m", {})):
            self.buf.create_tag(name, **props)
        self.buf.connect("changed", self.changed)
        self.buf.connect("changed", lambda *_: self.later_highlight())
        self.buf.connect("notify::cursor-position", lambda *_: GLib.idle_add(self.follow_cursor))
        self.body = Gtk.TextView(buffer=self.buf, wrap_mode=Gtk.WrapMode.WORD_CHAR, css_classes=["np-body"],
                                 pixels_below_lines=6, pixels_inside_wrap=3, top_margin=6, bottom_margin=10,
                                 height_request=110)
        self.body.update_property([Gtk.AccessibleProperty.LABEL], ["Note"])
        over = Gtk.Overlay(child=self.body)
        self.hint = Gtk.Label(label="Write something…", css_classes=["np-hint"], halign=Gtk.Align.START,
                              valign=Gtk.Align.START, margin_top=6, can_target=False)
        over.add_overlay(self.hint)
        col.append(over)

        # the checklist: tick, text, remove; done ones sink
        self.checks = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_top=14, visible=False)
        head = Gtk.Box(spacing=8, css_classes=["sechead"], margin_bottom=4)
        head.append(Gtk.Image(icon_name="ph-list-checks-symbolic"))
        head.append(Gtk.Label(label="Checklist", xalign=0))
        self.prog_lbl = Gtk.Label(css_classes=["faint", "small"], hexpand=True, xalign=0)
        head.append(self.prog_lbl)
        self.prog = Gtk.ProgressBar(css_classes=["np-prog"], valign=Gtk.Align.CENTER)
        head.append(self.prog)
        self.checks.append(head)
        self.items_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        self.checks.append(self.items_box)
        self.add_item = Gtk.Entry(placeholder_text="Add an item", primary_icon_name="ph-plus-symbolic",
                                  css_classes=["np-add"], max_length=500)
        self.add_item.update_property([Gtk.AccessibleProperty.LABEL], ["Add a checklist item"])
        self.add_item.connect("activate", self.item_added)
        self.checks.append(self.add_item)
        col.append(self.checks)

        # pictures: click opens one in the default app, x takes it out of the note
        self.pics = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, column_spacing=10, row_spacing=10, margin_top=16,
                                max_children_per_line=8, min_children_per_line=2, homogeneous=True, visible=False,
                                halign=Gtk.Align.START)
        col.append(self.pics)

        self.scroller = Gtk.ScrolledWindow(child=col, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.scroller.get_vadjustment().connect("changed", lambda *_: self.follow_cursor())  # the body grew: look again
        sheet.append(self.scroller)
        return Adw.Clamp(maximum_size=900, child=sheet, tightening_threshold=700)

    def build_reminder(self):
        pop = Gtk.Popover(css_classes=["np-pop"])
        box = pop_box("Remind me")
        chips = Gtk.Box(spacing=6)
        self.quick = {}
        for kind, label in (("hour", "In 1 hour"), ("tonight", "Tonight 8 pm"), ("tomorrow", "Tomorrow 9 am")):
            b = Gtk.Button(label=label, css_classes=["chip"])
            b.connect("clicked", lambda _b, k=kind: self.set_remind(quick_time(k, time.time())))
            self.quick[kind] = b
            chips.append(b)
        box.append(chips)
        self.cal = Gtk.Calendar()
        box.append(self.cal)
        self.r_hour, self.r_min = spin(0, 23, 1, "Hour"), spin(0, 59, 5, "Minute")
        row = clock_row("ph-clock-symbolic", self.r_hour, self.r_min)
        ok = Gtk.Button(label="Set", css_classes=["btn", "primary"], hexpand=True, halign=Gtk.Align.END)
        ok.connect("clicked", lambda *_: self.remind_picked())
        row.append(ok)
        box.append(row)
        self.unremind = Gtk.Button(css_classes=["flat"], child=Adw.ButtonContent(icon_name="ph-bell-slash-symbolic",
                                                                                 label="Remove reminder"))
        self.unremind.connect("clicked", lambda *_: self.set_remind(0))
        box.append(self.unremind)
        box.append(Gtk.Label(label="Rings on this computer and on your phone", css_classes=["faint", "small"], xalign=0))
        pop.set_child(box)
        pop.connect("show", lambda *_: self.reminder_shown())
        return pop

    # ---------------- the list ----------------
    def notes(self):
        return [n for n in self.win.ph.get("notes") or [] if isinstance(n, dict) and n.get("id")]

    def stored(self, nid):
        return next((n for n in self.notes() if n["id"] == nid), None)

    def refresh(self):
        """The notes changed (here, on a phone, or the page just opened): redraw the list, and the open note when
        it was changed somewhere else and isn't being edited here."""
        self.render_list()
        if self.cur is None:
            first = order(self.notes())
            return first and self.open(first[0]["id"])
        n = self.stored(self.cur["id"])
        if self.dirty or self.saving:
            return
        if n is None and self.base is not None:  # deleted on a phone
            self.cur = self.base = None
            self.right.set_visible_child_name("none")
            return self.refresh()
        if n is not None and n != self.base:
            self.load(n)
            self.render_list()

    def render_list(self):
        notes = self.notes()
        if self.cur and self.base is None and not self.stored(self.cur["id"]):
            notes = [{**self.payload(), "draft": True}] + notes  # a new note shows at once, before it's saved
        q = self.search.get_text()
        shown = [n for n in order(notes) if n.get("draft") or matches(n, q)]
        self.empty.set_label("Nothing matches" if q.strip() else "No notes yet")
        self.pinned_any = any(n.get("pinned") for n in shown)
        while (c := self.list.get_first_child()):
            self.list.remove(c)
        now = time.time()
        for n in shown:
            self.list.append(self.row(n, now))

    def row(self, n, now):
        row = Gtk.ListBoxRow(css_classes=["on"] if self.cur and n["id"] == self.cur["id"] else [])
        row.nid, row.pin = n["id"], bool(n.get("pinned"))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        top = Gtk.Box(spacing=7)
        if n.get("pinned"):
            top.append(Gtk.Image(icon_name="ph-push-pin-symbolic", css_classes=["acc-ink"], pixel_size=13))
        name = heading(n)
        if n.get("draft") and name == "Untitled":
            name = "New note"
        top.append(Gtk.Label(label=name, xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END, max_width_chars=1,
                             css_classes=["np-rtitle"] + (["done"] if n.get("done") else [])))
        top.append(Gtk.Label(label="" if n.get("draft") else ago(n.get("time"), now), css_classes=["when"]))
        box.append(top)
        snip = snippet(n)
        if snip:
            box.append(Gtk.Label(label=snip, xalign=0, ellipsize=Pango.EllipsizeMode.END, lines=2, wrap=True, max_width_chars=1,
                                 wrap_mode=Pango.WrapMode.WORD_CHAR, css_classes=["np-snip"]))
        badges = Gtk.Box(spacing=12, margin_top=3)
        r = n.get("remind") or 0
        if r and not n.get("reminded"):
            badges.append(self.badge("ph-bell-symbolic", when_label(r, now), "acc"))
        if n.get("items"):
            badges.append(self.badge("ph-list-checks-symbolic", progress(n["items"])))
        if n.get("images"):
            badges.append(self.badge("ph-paperclip-symbolic", str(len(n["images"]))))
        if badges.get_first_child():
            box.append(badges)
        row.set_child(box)
        return row

    @staticmethod
    def badge(icon, text, tone=""):
        b = Gtk.Box(spacing=4, css_classes=["np-badge"] + ([tone] if tone else []))
        b.append(Gtk.Image(icon_name=icon))
        b.append(Gtk.Label(label=text))
        return b

    def list_header(self, row, before):
        title = ("Pinned" if row.pin else "Notes") if self.pinned_any and (before is None or before.pin != row.pin) else None
        row.set_header(Gtk.Label(label=title, xalign=0, css_classes=["np-head"]) if title else None)

    # ---------------- opening, editing, saving ----------------
    def open(self, nid):
        if self.cur and nid == self.cur["id"]:
            return
        self.flush()
        n = self.stored(nid)
        if n:
            self.load(n)
            self.render_list()

    def new_note(self):
        self.flush()
        self.load({"id": secrets.token_hex(6)}, new=True)  # orbitd keeps a well-formed id: it's this note's for good
        self.search.set_text("")
        self.render_list()
        self.title.grab_focus()

    def load(self, n, new=False):
        """Fill the editor from a note: one from the list, a new one, or the open one changed on a phone."""
        same = self.cur and self.cur["id"] == n["id"]
        self.loading = True
        self.cur = {"id": n["id"], "items": sink([{"text": str(i.get("text", "")), "done": bool(i.get("done"))}
                                                  for i in n.get("items") or [] if isinstance(i, dict)]),
                    "images": list(n.get("images") or []), "remind": n.get("remind") or 0, "pinned": bool(n.get("pinned"))}
        self.base = None if new else n
        self.dirty = False
        if self.title.get_text() != (n.get("title") or ""):
            self.title.set_text(n.get("title") or "")
        at = self.buf.get_property("cursor-position") if same else 0
        self.buf.begin_irreversible_action()  # undo never reaches into another note
        self.buf.set_text(n.get("text") or "")
        self.buf.end_irreversible_action()
        self.buf.place_cursor(self.buf.get_iter_at_offset(min(at, self.buf.get_char_count())))
        self.pin_btn.set_active(self.cur["pinned"])
        self.checks.set_visible(bool(self.cur["items"]))
        self.render_items()
        self.render_images()
        self.render_meta()
        self.highlight()
        self.set_state("" if new else "saved")
        self.right.set_visible_child_name("note")
        self.loading = False
        if not same:
            self.scroller.get_vadjustment().set_value(0)

    def payload(self):
        """What a save sends: only what this page edits; orbitd keeps the rest (done, reminded) as stored."""
        c = self.cur
        return {"id": c["id"], "title": self.title.get_text(),
                "text": self.buf.get_text(self.buf.get_start_iter(), self.buf.get_end_iter(), True),
                "items": [dict(i) for i in c["items"]], "images": list(c["images"]), "remind": c["remind"],
                "pinned": c["pinned"], "time": int(time.time())}

    def changed(self, *_):
        if self.loading or not self.cur:
            return
        self.dirty = True
        self.hint.set_visible(self.buf.get_char_count() == 0)
        self.set_state("")
        if self.save_src:
            GLib.source_remove(self.save_src)
        self.save_src = GLib.timeout_add(SAVE_MS, self.flush)

    def flush(self, *_):
        """Save the open note now if it has changes. Also runs when the page closes or another note opens."""
        if self.save_src:
            GLib.source_remove(self.save_src)
            self.save_src = 0
        if not (self.cur and self.dirty):
            return False
        p = self.payload()
        if not (p["title"].strip() or p["text"].strip() or any(i["text"].strip() for i in p["items"]) or p["images"]):
            self.set_state("empty")  # nothing to keep yet; an emptied note keeps its last words until deleted
            return False
        self.dirty, self.saving = False, True
        self.set_state("saving")

        def done(r):
            self.saving = False
            mine = self.cur is not None and self.cur["id"] == p["id"]
            if not r.get("ok"):
                self.dirty = self.dirty or mine  # the words stay here; the next change, or leaving, tries again
                if mine:
                    self.set_state("bad", r.get("msg") or "Not saved")
                else:
                    self.win.toast(f"Couldn't save “{heading(p)}”: {r.get('msg') or 'try again'}")
                return
            if r.get("notes") is not None:
                self.win.ph["notes"] = r["notes"]
            if mine:
                self.base = self.stored(p["id"])
                if not self.dirty:
                    self.set_state("saved")
                self.render_meta()
            self.render_list()
        self.win.link.request({"t": "note_save", "note": p}, done)
        return False

    def save_now(self):
        self.changed()
        self.flush()

    def set_state(self, kind, msg=""):
        icon, text = {"saved": ("ph-check-circle-symbolic", "Saved"), "saving": ("ph-arrows-clockwise-symbolic", "Saving…"),
                      "empty": ("ph-note-symbolic", "Empty notes aren't kept"),
                      "bad": ("ph-warning-circle-symbolic", msg)}.get(kind, (None, ""))
        (self.state.add_css_class if kind == "bad" else self.state.remove_css_class)("bad")
        self.state_icon.set_from_icon_name(icon)
        self.state_icon.set_visible(bool(icon))
        self.state_lbl.set_label(text)

    def render_meta(self):
        c, now, base = self.cur, time.time(), self.base or {}
        self.hint.set_visible(self.buf.get_char_count() == 0)
        stamp = base.get("time")
        a = ago(stamp, now)
        self.edited.set_label("New note: it saves as you type" if not stamp else "Edited just now" if a == "now" else
                              f"Edited {a} ago" if a.endswith("min") else f"Edited today at {a}" if ":" in a else
                              f"Edited {a.replace('Yesterday', 'yesterday')}")
        r = c["remind"]
        self.remind_chip.set_visible(bool(r))
        if r:
            fired = base.get("reminded") and base.get("remind") == r
            self.remind_chip.set_child(Adw.ButtonContent(icon_name="ph-bell-symbolic",
                                                         label=("Reminded " if fired else "") + when_label(r, now)))
            (self.remind_chip.add_css_class if fired or r < now else self.remind_chip.remove_css_class)("past")

    # ---------------- formatting ----------------
    def format(self, kind):
        if not self.cur:
            return
        b = self.buf
        sel = b.get_selection_bounds()
        s, e = (sel[0].get_offset(), sel[1].get_offset()) if sel else (b.get_property("cursor-position"),) * 2
        text = b.get_text(b.get_start_iter(), b.get_end_iter(), True)
        edits, ns, ne = (wrap(text, s, e, {"b": "**", "i": "_"}[kind]) if kind in "bi"
                         else prefix_lines(text, s, e, {"h": "# ", "l": "- "}[kind]))
        b.begin_user_action()  # one step for undo
        for at, cut, put in edits:
            if cut:
                b.delete(b.get_iter_at_offset(at), b.get_iter_at_offset(at + cut))
            if put:
                b.insert(b.get_iter_at_offset(at), put)
        b.end_user_action()
        b.select_range(b.get_iter_at_offset(ns), b.get_iter_at_offset(ne))
        self.body.grab_focus()

    def later_highlight(self):
        if not self.hl_src:
            self.hl_src = GLib.timeout_add(120, self.highlight)

    def highlight(self):
        self.hl_src = 0
        b = self.buf
        start, end = b.get_bounds()
        b.remove_all_tags(start, end)
        ink = self.body.get_color()
        ink.alpha = 0.38
        b.get_tag_table().lookup("m").set_property("foreground-rgba", ink)
        for tag, s, e in spans(b.get_text(start, end, True)):
            b.apply_tag_by_name(tag, b.get_iter_at_offset(s), b.get_iter_at_offset(e))
        return False

    def follow_cursor(self):
        """The body grows inside the page's scroller, so the scroller keeps the cursor in view itself."""
        if not self.body.is_focus():
            return False
        strong, _weak = self.body.get_cursor_locations(None)
        x, y = self.body.buffer_to_window_coords(Gtk.TextWindowType.WIDGET, strong.x, strong.y)
        ok, pt = self.body.compute_point(self.scroller.get_child(), Graphene.Point().init(x, y))
        if ok:
            adj = self.scroller.get_vadjustment()
            top, bottom = pt.y - 30, pt.y + strong.height + 30
            if top < adj.get_value():
                adj.set_value(top)
            elif bottom > adj.get_value() + adj.get_page_size():
                adj.set_value(bottom - adj.get_page_size())
        return False

    # ---------------- checklist ----------------
    def show_checklist(self):
        if self.cur:
            self.checks.set_visible(True)
            self.fit()
            self.add_item.grab_focus()

    def item_added(self, entry):
        text = entry.get_text().strip()
        if not text or not self.cur:
            return
        if len(self.cur["items"]) >= 200:
            return self.win.toast("A checklist holds up to 200 items")
        undone = sum(1 for i in self.cur["items"] if not i["done"])
        self.cur["items"].insert(undone, {"text": text, "done": False})  # above the done ones
        entry.set_text("")
        self.render_items()
        self.save_now()

    def render_items(self):
        box, items = self.items_box, self.cur["items"]
        while (c := box.get_first_child()):
            box.remove(c)
        for it in items:
            row = Gtk.Box(spacing=8, css_classes=["np-check"])
            chk = Gtk.CheckButton(active=it["done"], valign=Gtk.Align.CENTER)
            chk.update_property([Gtk.AccessibleProperty.LABEL], [f"Done: {it['text']}"])
            chk.connect("toggled", lambda w, it=it: self.item_done(it, w.get_active()))
            row.append(chk)
            ent = Gtk.Entry(text=it["text"], hexpand=True, max_length=500,
                            css_classes=["np-itext"] + (["done"] if it["done"] else []))
            ent.update_property([Gtk.AccessibleProperty.LABEL], ["Checklist item"])
            ent.connect("changed", lambda e, it=it: (it.update(text=e.get_text()), self.changed()))
            ent.connect("activate", lambda *_: self.add_item.grab_focus())
            row.append(ent)
            row.append(icon_button("ph-x-symbolic", "Remove item", lambda it=it: self.item_gone(it)))
            box.append(row)
        done = sum(1 for i in items if i["done"])
        self.prog_lbl.set_label(f"{done} of {len(items)} done" if items else "")
        self.prog.set_visible(bool(items))
        self.prog.set_fraction(done / len(items) if items else 0)

    def item_done(self, it, on):
        it["done"] = on
        self.cur["items"] = sink(self.cur["items"])
        GLib.idle_add(lambda: self.cur and self.render_items() and False)  # not inside the click's own handler
        self.save_now()

    def item_gone(self, it):
        self.cur["items"] = [i for i in self.cur["items"] if i is not it]
        self.render_items()
        self.save_now()

    # ---------------- pictures ----------------
    def attach(self):
        if not self.cur:
            return
        f = Gtk.FileFilter(name="Pictures")
        f.add_mime_type("image/*")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(f)
        nid = self.cur["id"]

        def picked(d, res):
            try:
                files = d.open_multiple_finish(res)
            except GLib.Error:
                return  # cancelled
            for i in range(files.get_n_items()):
                self.win.link.request({"t": "note_image_put", "path": files.get_item(i).get_path() or ""},
                                      lambda r: self.stored_image(nid, r))
        Gtk.FileDialog(title="Attach pictures", filters=filters, default_filter=f).open_multiple(self.win, None, picked)

    def stored_image(self, nid, r):
        if not r.get("ok"):
            return self.win.toast(r.get("msg") or "Couldn't attach that picture")
        if not self.cur or self.cur["id"] != nid or r["sha"] in self.cur["images"]:
            return
        if len(self.cur["images"]) >= 10:
            return self.win.toast("A note holds up to 10 pictures")
        self.cur["images"].append(r["sha"])
        self.render_images()
        self.save_now()

    def thumb(self, sha):
        if sha not in self.thumbs:
            try:
                path = os.path.join(IMAGES, sha + ".jpg")
                _f, w, h = GdkPixbuf.Pixbuf.get_file_info(path)
                k = 240 / min(w, h)  # the short side 240 px, then the middle square: like CSS "cover"
                pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, max(240, round(w * k)), max(240, round(h * k)), False)
                s = min(pb.get_width(), pb.get_height())
                pb = pb.new_subpixbuf((pb.get_width() - s) // 2, (pb.get_height() - s) // 2, s, s)
                self.thumbs[sha] = Gdk.Texture.new_for_pixbuf(pb)
            except (GLib.Error, TypeError, ZeroDivisionError):
                self.thumbs[sha] = None
        return self.thumbs[sha]

    def render_images(self):
        self.pics.remove_all()
        for sha in self.cur["images"]:
            tex = self.thumb(sha)
            btn = Gtk.Button(css_classes=["np-thumb"], tooltip_text="Open the picture", overflow=Gtk.Overflow.HIDDEN,
                             child=Gtk.Image(paintable=tex, pixel_size=128) if tex
                             else Gtk.Image(icon_name="ph-image-symbolic", pixel_size=128))
            btn.update_property([Gtk.AccessibleProperty.LABEL], ["Open the picture"])
            btn.connect("clicked", lambda _b, s=sha: Gtk.FileLauncher.new(
                Gio.File.new_for_path(os.path.join(IMAGES, s + ".jpg"))).launch(self.win, None, None))
            over = Gtk.Overlay(child=btn)
            x = icon_button("ph-x-symbolic", "Take the picture out of the note", lambda s=sha: self.image_gone(s), ("np-x",))
            x.set_halign(Gtk.Align.END)
            x.set_valign(Gtk.Align.START)
            over.add_overlay(x)
            self.pics.append(over)
        self.pics.set_visible(bool(self.cur["images"]))
        self.fit()

    def fit(self):
        """The body fills the sheet, unless a checklist or pictures come under it."""
        self.body.set_vexpand(not (self.checks.get_visible() or self.pics.get_visible()))

    def image_gone(self, sha):
        self.cur["images"] = [s for s in self.cur["images"] if s != sha]
        self.render_images()
        self.save_now()

    # ---------------- reminder, pin, copy, delete ----------------
    def reminder_shown(self):
        now = time.time()
        r = (self.cur or {}).get("remind") or quick_time("hour", now)
        d = datetime.datetime.fromtimestamp(r)
        self.cal.select_day(GLib.DateTime.new_local(d.year, d.month, d.day, 0, 0, 0))
        self.r_hour.set_value(d.hour)
        self.r_min.set_value(d.minute)
        self.quick["tonight"].set_sensitive(quick_time("tonight", now) is not None)
        self.unremind.set_visible(bool((self.cur or {}).get("remind")))

    def remind_picked(self):
        y, m, d = self.cal.get_date().get_ymd()
        ts = datetime.datetime(y, m, d, int(self.r_hour.get_value()), int(self.r_min.get_value())).timestamp()
        if ts <= time.time():
            return self.win.toast("Pick a time that hasn't passed yet")
        self.set_remind(int(ts))

    def set_remind(self, ts):
        self.remind_btn.popdown()
        if not self.cur or not (ts or self.cur["remind"]):
            return
        self.cur["remind"] = ts or 0
        self.render_meta()
        self.save_now()
        if ts:
            self.win.toast(f"Reminder set for {when_label(ts, time.time())}")

    def pinned(self, btn):
        if self.loading or not self.cur:
            return
        self.cur["pinned"] = btn.get_active()
        self.save_now()

    def copy(self):
        if self.cur:
            self.get_clipboard().set(text_of(self.payload()))
            self.win.toast("Copied the note")

    def delete(self):
        if not self.cur:
            return
        gone = {**(self.base or {}), **self.payload()}  # with what wasn't saved yet: Undo brings all of it back
        was_saved = self.base is not None
        if self.save_src:
            GLib.source_remove(self.save_src)
            self.save_src = 0
        self.cur = self.base = None
        self.dirty = False
        rest = order([n for n in self.notes() if n["id"] != gone["id"]])
        if rest:
            self.load(rest[0])
        else:
            self.right.set_visible_child_name("none")
        self.render_list()
        if was_saved:
            self.win.link.request({"t": "note_delete", "nid": gone["id"]}, lambda r: self.deleted(r, gone))

    def deleted(self, r, gone):
        if not r.get("ok"):
            return self.win.toast(r.get("msg") or "Couldn't delete the note")
        if r.get("notes") is not None:
            self.win.ph["notes"] = r["notes"]
            self.refresh()
        t = Adw.Toast(title="Note deleted", button_label="Undo", timeout=6)
        t.connect("button-clicked", lambda *_: self.win.link.request({"t": "note_save", "note": gone},
                                                                     lambda r: self.restored(r, gone["id"])))
        self.win.toasts.add_toast(t)

    def restored(self, r, nid):
        if not r.get("ok"):
            return self.win.toast(r.get("msg") or "Couldn't bring it back")
        if r.get("notes") is not None:
            self.win.ph["notes"] = r["notes"]
        self.open(nid)
        self.render_list()

    # ---------------- timer and alarm, on the phone (one of each: a new one replaces the old) ----------------
    def build_timer(self):
        pop = Gtk.Popover(css_classes=["np-pop"], halign=Gtk.Align.END)  # its button sits at the window's right edge
        box = pop_box("Timer on the phone")
        self.run_box = Gtk.Box(spacing=10, css_classes=["pcard"], visible=False)
        self.run_lbl = Gtk.Label(css_classes=["lbig"], xalign=0, hexpand=True)
        self.run_box.append(self.run_lbl)
        hide = Gtk.Button(label="Hide", css_classes=["btn"], valign=Gtk.Align.CENTER,
                          tooltip_text="Hides this countdown only; the timer keeps running on the phone")
        hide.connect("clicked", lambda *_: self.stop_countdown())
        self.run_box.append(hide)
        box.append(self.run_box)
        chips = Gtk.Box(spacing=6)
        self.mins = spin(1, 1440, 1, "Minutes")
        self.chip_for = {}
        for m in TIMERS:
            b = Gtk.ToggleButton(label=f"{m} min", css_classes=["chip"])
            b.connect("toggled", lambda w, m=m: self.chip_picked(w, m))
            self.chip_for[m] = b
            chips.append(b)
        self.mins.connect("value-changed", lambda w: [b.set_active(m == int(w.get_value())) for m, b in self.chip_for.items()])
        self.mins.set_value(5)
        box.append(chips)
        row = Gtk.Box(spacing=8)
        row.append(Gtk.Label(label="Minutes", css_classes=["sub"]))
        row.append(self.mins)
        go = Gtk.Button(css_classes=["btn", "primary"], hexpand=True, halign=Gtk.Align.END,
                        child=Adw.ButtonContent(icon_name="ph-play-symbolic", label="Start"))
        go.connect("clicked", lambda *_: self.start_timer(int(self.mins.get_value()) * 60))
        row.append(go)
        box.append(row)
        box.append(Gtk.Label(label="The phone's clock app runs it and rings", css_classes=["faint", "small"], xalign=0))
        pop.set_child(box)
        return pop

    def chip_picked(self, chip, m):
        if chip.get_active():
            self.mins.set_value(m)
        elif int(self.mins.get_value()) == m:
            chip.set_active(True)  # clicking the chosen chip again keeps it chosen

    def build_alarm(self):
        pop = Gtk.Popover(css_classes=["np-pop"], halign=Gtk.Align.END)
        box = pop_box("Alarm on the phone")
        self.a_hour, self.a_min = spin(0, 23, 1, "Hour"), spin(0, 59, 5, "Minute")
        self.a_hour.set_value(7)
        self.a_min.set_value(30)
        box.append(clock_row("ph-alarm-symbolic", self.a_hour, self.a_min))
        self.a_label = Gtk.Entry(placeholder_text="Label (optional)", max_length=60)
        self.a_label.update_property([Gtk.AccessibleProperty.LABEL], ["Alarm label"])
        box.append(self.a_label)
        go = Gtk.Button(label="Set alarm", css_classes=["btn", "primary"])
        go.connect("clicked", lambda *_: self.set_alarm())
        box.append(go)
        pop.set_child(box)
        return pop

    def online(self, btn):
        btn.popdown()
        if not self.win.ph.get("online"):
            self.win.toast("Connect the phone first")
        return self.win.ph.get("online")

    def start_timer(self, secs):
        if not self.online(self.timer_btn):
            return

        def done(r):
            self.win.toast(phone_said(r, "Timer set on the phone", "The phone couldn't start the timer", "timers"))
            if r.get("ok"):
                self.timer_end = time.monotonic() + secs  # the phone keeps one timer: this replaces the last
                self.tick()
                self.tick_src = self.tick_src or GLib.timeout_add(250, self.tick)
        self.win.link.request({"t": "timer", "secs": secs, "label": "Orbit timer"}, done)

    def tick(self):
        left = self.timer_end - time.monotonic()
        text = countdown(-(-left // 1)) if left > 0 else "Time's up"
        self.count_lbl.set_label(text)
        self.run_lbl.set_label(text)
        self.count_btn.set_visible(True)
        self.run_box.set_visible(True)
        return True if left > -8 else self.stop_countdown()  # "Time's up" stays a few seconds

    def stop_countdown(self):
        if self.tick_src:
            GLib.source_remove(self.tick_src)
            self.tick_src = 0
        self.count_btn.set_visible(False)
        self.run_box.set_visible(False)
        return False

    def set_alarm(self):
        if not self.online(self.alarm_btn):
            return
        h, m = int(self.a_hour.get_value()), int(self.a_min.get_value())
        self.win.link.request({"t": "alarm", "hour": h, "minute": m, "label": self.a_label.get_text().strip() or "Orbit alarm"},
                              lambda r: self.win.toast(phone_said(r, f"Alarm set on the phone for {h}:{m:02d}",
                                                                  "The phone couldn't set the alarm", "alarms")))


# ---------------- self-check ----------------
def selftest():
    t = "say hello world"
    edits, s, e = wrap(t, 4, 9, "**")
    t2 = apply_edits(t, edits)
    assert t2 == "say **hello** world" and (s, e) == (6, 11)
    edits, s, e = wrap(t2, 6, 11, "**")  # again: off
    assert apply_edits(t2, edits) == t and (s, e) == (4, 9)
    edits, s, e = wrap(t2, 4, 13, "**")  # the markers selected too: off
    assert apply_edits(t2, edits) == t and (s, e) == (4, 9)
    edits, s, e = wrap("ab", 1, 1, "_")  # nothing selected: a pair, the cursor between
    assert apply_edits("ab", edits) == "a__b" and (s, e) == (2, 2)
    t = "one\ntwo\nthree"
    edits, s, e = prefix_lines(t, 1, 6, "- ")
    t2 = apply_edits(t, edits)
    assert t2 == "- one\n- two\nthree" and (s, e) == (3, 10) and t2[s:e] == "ne\n- tw"
    edits, s, e = prefix_lines(t2, s, e, "- ")
    assert apply_edits(t2, edits) == t and (s, e) == (1, 6)
    assert apply_edits(t, prefix_lines(t, 0, 4, "# ")[0]) == "# one\ntwo\nthree"  # a selection ending at a line's start
    assert apply_edits(t, prefix_lines(t, 9, 9, "# ")[0]) == "one\ntwo\n# three"
    sp = spans("# Shop\nbuy **milk** and _eggs_ snake_case")
    assert ("h", 0, 6) in sp and ("m", 0, 2) in sp and ("b", 11, 19) in sp and ("i", 24, 30) in sp
    assert ("m", 11, 13) in sp and len([x for x in sp if x[0] == "i"]) == 1
    n = {"text": "# Groceries\n**Saturday** market\n\n", "items": [{"text": "eggs", "done": True}, {"text": "milk", "done": False}]}
    assert heading(n) == "Groceries" and snippet(n) == "Saturday market" and progress(n["items"]) == "1/2"
    assert heading({"title": " Trip ", "text": "pack"}) == "Trip" and snippet({"title": "Trip", "text": "pack\nbags"}) == "pack · bags"
    assert heading({"items": [{"text": "call mum"}]}) == "call mum" and heading({}) == "Untitled"
    assert snippet({"title": "Shop", "items": n["items"]}) == "milk"
    assert sink(n["items"]) == [{"text": "milk", "done": False}, {"text": "eggs", "done": True}]
    assert matches(n, "MILK") and matches(n, "  ") and not matches(n, "bread")
    assert [x["id"] for x in order([{"id": "a", "time": 5}, {"id": "b", "time": 9}, {"id": "c", "time": 1, "pinned": True}])] == ["c", "b", "a"]
    assert text_of({"title": "T", "text": "body", "items": n["items"]}) == "T\n\nbody\n\n- [x] eggs\n- [ ] milk"
    now = datetime.datetime(2026, 12, 22, 14, 30, 20).timestamp()
    assert quick_time("hour", now) == datetime.datetime(2026, 12, 22, 15, 30).timestamp()
    assert quick_time("tonight", now) == datetime.datetime(2026, 12, 22, 20, 0).timestamp()
    assert quick_time("tonight", datetime.datetime(2026, 12, 22, 21, 0).timestamp()) is None
    assert quick_time("tomorrow", now) == datetime.datetime(2026, 12, 23, 9, 0).timestamp()
    assert quick_time("tomorrow", datetime.datetime(2026, 12, 31, 23, 0).timestamp()) == datetime.datetime(2027, 1, 1, 9).timestamp()
    assert when_label(quick_time("tomorrow", now), now) == "Tomorrow 9:00"
    assert when_label(quick_time("tonight", now), now) == "Today 20:00"
    assert when_label(datetime.datetime(2027, 1, 3, 9, 5).timestamp(), now) == "3 Jan 2027, 9:05"
    assert ago(now - 10, now) == "now" and ago(now - 300, now) == "5 min" and ago(now - 4 * 3600, now) == "10:30"
    assert ago(now - 86400, now) == "Yesterday" and ago(0, now) == ""
    assert countdown(272) == "04:32" and countdown(3723) == "1:02:03" and countdown(-5) == "00:00" and countdown(60) == "01:00"
    assert phone_said({"ok": True, "msg": "Timer set on the phone (may ring late)"}, "x", "y", "timers").endswith("late)")
    assert phone_said({"ok": False, "msg": "Unknown request"}, "x", "y", "timers") == "Update Orbit Link on the phone to set timers"
    assert phone_said({"ok": True}, "x", "y", "t") == "x" and phone_said({"ok": False}, "x", "y", "t") == "y"
    icons = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "assets", "icons", "hicolor", "scalable", "actions")
    for name in set(re.findall(r'"(ph-[a-z-]+-symbolic)"', open(__file__).read())):
        assert os.path.exists(os.path.join(icons, name + ".svg")), name
    print("notepad selftest ok")


if __name__ == "__main__" and sys.argv[1:] == ["--selftest"]:
    selftest()
