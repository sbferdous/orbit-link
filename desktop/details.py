#!/usr/bin/env python3
"""Five of Home's cards, full size: Battery, Sound, Storage & memory, Network and Clipboard.

The window builds a page the first time its card opens (`PAGES[name](win)`), puts the page's `actions` in its top
bar and calls `refresh()` whenever new phone numbers or clips arrive while the page shows. A page only reads the
window's state (win.pstats, win.ph, win.settings) and acts through the same requests as the small cards."""
import os
import sys
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Adw, Gdk, GLib, Graphene, Gsk, Gtk, Pango  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))  # player.py sits beside this file (python -I leaves it out)
from player import rounded, stops  # noqa: E402

V = Gtk.Orientation.VERTICAL
END = Pango.EllipsizeMode.END

CSS = """
.dpage { margin-bottom: 8px; }
.dnote { padding: 13px 18px; }
.dnote image { color: var(--o-muted); -gtk-icon-size: 22px; }
.hero { padding: 20px 22px; }
.hero-num { font-size: 72px; font-weight: 500; letter-spacing: -4px; }
.hero-unit { font-size: 22px; color: var(--o-muted); }
.state { font-size: 15px; font-weight: 600; }
.warm { color: var(--o-warn); }
progressbar.meter.level trough, progressbar.meter.level progress { min-height: 8px; border-radius: 4px; }
progressbar.meter.level progress { background: var(--o-acc); }
.legend { font-size: 12.5px; color: var(--o-muted); }
.sig { background: var(--o-line2); border-radius: 2px; min-width: 7px; }
.sig.on { background: var(--o-ink); }
.vname { font-weight: 600; }
.cliptext { font-size: 14px; }
.cliptext selection { background: alpha(var(--o-acc), 0.3); }
.chip.danger { background: var(--o-bad); color: white; }
.chip.danger:hover { background: alpha(var(--o-bad), 0.85); }
.morebtn { font-size: 12.5px; color: var(--o-acc-ink); padding: 2px 6px; min-height: 0; }
.bigicon { -gtk-icon-size: 40px; color: var(--o-faint); }
.mktitle { font-size: 15px; font-weight: 700; }
.mk .btn { min-height: 32px; padding: 0 13px; font-size: 13px; }
.mk .lbig { font-size: 26px; }
.mkrow { padding: 7px 8px; border-radius: 9px; }
.mkrow:hover { background: alpha(var(--o-raise), 0.6); }
"""

# Categories next to the app's orange: blue, aqua and violet from a colour-blind-checked set, a step for each mode
SERIES = {"dark": {"blue": "#338ced", "aqua": "#00a888", "violet": "#9887ef"},
          "light": {"blue": "#257de0", "aqua": "#00b894", "violet": "#6a4ce2"}}
ROLE = {"photos": "acc", "videos": "blue", "audio": "aqua", "downloads": "violet", "other": "faint", "free": "line2",
        "used": "acc", "down": "acc", "up": "blue"}
CATS = (("photos", "Photos"), ("videos", "Videos"), ("audio", "Music"), ("downloads", "Downloads"))
STREAMS = (("media", "Media", "ph-music-notes-simple-symbolic", "Music, videos and games"),
           ("ring", "Ring", "ph-phone-incoming-symbolic", "Incoming calls"),
           ("notification", "Notifications", "ph-bell-symbolic", "Messages and app alerts"),
           ("alarm", "Alarm", "ph-alarm-symbolic", "Alarms and timers"),
           ("call", "Calls", "ph-phone-symbolic", "The other person's voice in a call"))


# ---------------- pure helpers (covered by --selftest) ----------------
def fmt_dur(s):
    """Seconds → '45 min', '1 h 10 min', '1 day 4 h'."""
    m = max(1, round(s / 60))
    if m < 60:
        return f"{m} min"
    h, m = divmod(m, 60)
    if h < 24:
        return f"{h} h {m} min" if m else f"{h} h"
    d, h = divmod(h, 24)
    days = f"{d} day{'s' if d > 1 else ''}"
    return f"{days} {h} h" if h else days


def fmt_size(n):
    """Bytes in decimal units, the way phones count them: 950 KB, 12 MB, 4.2 GB, 52 GB."""
    for unit, k in (("TB", 1e12), ("GB", 1e9), ("MB", 1e6), ("KB", 1e3)):
        if n >= k:
            v = n / k
            return f"{v:.1f} {unit}" if round(v, 1) < 10 else f"{v:.0f} {unit}"
    return f"{max(0, int(n))} B"


def clean_log(raw):
    """battery_log → [(unix time, percent 0..100, charging)] in time order; anything malformed is left out."""
    out = []
    for e in raw or ():
        try:
            out.append((float(e[0]), max(0.0, min(100.0, float(e[1]))), bool(e[2])))
        except (TypeError, ValueError, IndexError):
            pass
    return sorted(out)


def window_points(log, now, hours, live=None):
    """The log inside the last `hours`: the level held at the window's start is carried in at its left edge, and
    the line runs on to `now` (at `live` = (percent, charging) when the phone is connected)."""
    start = now - hours * 3600
    inside = [p for p in log if start <= p[0] <= now]
    before = [p for p in log if p[0] < start]
    if before:
        inside.insert(0, (start, before[-1][1], before[-1][2]))
    if live and live[0] >= 0:
        inside.append((now, float(live[0]), bool(live[1])))
    elif inside:
        inside.append((now, inside[-1][1], inside[-1][2]))
    return inside


def run_of(log, charging):
    """The log's last stretch with this charging state, newest first (empty when the log says otherwise)."""
    out = []
    for e in reversed(log):
        if e[2] != charging:
            break
        out.append(e)
    return out


def estimate(log, now, pct, charging, full_in=-1):
    """Seconds until full (charging) or empty, or None without a sensible guess. While charging Android's own guess
    wins; otherwise the slope since this charge (or discharge) began, over at most the last 2 h (6 h on battery)."""
    if pct is None or pct < 0 or (charging and pct >= 100):
        return None
    if charging and full_in and full_in > 0:
        return int(full_in)
    recent = [e for e in run_of(log, charging) if e[0] >= now - (2 if charging else 6) * 3600]
    first = recent[-1] if recent else None
    if not first or now - first[0] < 15 * 60 or abs(pct - first[1]) < 2:
        return None  # too little to go on: a guess would jump about
    rate = (pct - first[1]) / (now - first[0])
    left = (100 - pct) / rate if charging and rate > 0 else pct / -rate if not charging and rate < 0 else None
    return int(left) if left and 60 <= left <= 4 * 86400 else None


def hour_ticks(start, end, step):
    """Local clock hours divisible by `step` between start and end → [(0..1, '15:00')]; midnight shows the day."""
    lt = time.localtime(start)
    t = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, lt.tm_hour, 0, 0, 0, 0, -1)) + 3600
    out = []
    while t <= end:
        h = time.localtime(t).tm_hour
        if h % step == 0:
            out.append(((t - start) / (end - start), time.strftime("%a" if h == 0 else "%H:%M", time.localtime(t))))
        t += 3600
    return out


def interp(pts, f):
    """The y of a polyline [(x, y)] at x = f, or None outside it."""
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x0 <= f <= x1:
            return y0 if x1 == x0 else y0 + (y1 - y0) * (f - x0) / (x1 - x0)
    return None


def battery_model(log, now, hours, live=None):
    """What the battery chart draws, as 0..1 fractions: the level line, charging stretches, hour ticks."""
    span, start = hours * 3600, now - hours * 3600
    pts = window_points(log, now, hours, live)
    xy = [((t - start) / span, p / 100) for t, p, _c in pts]
    bands = []  # a point's charging state holds until the next point
    for i in range(len(xy) - 1):
        x0, x1 = xy[i][0], xy[i + 1][0]
        if pts[i][2] and x1 > x0:
            if bands and abs(bands[-1][1] - x0) < 1e-9:
                bands[-1] = (bands[-1][0], x1)
            else:
                bands.append((x0, x1))

    def describe(f):
        y = interp(xy, f)
        if y is None:
            return None
        i = max(i for i, (x, _y) in enumerate(xy) if x <= f)
        t = time.localtime(start + f * span)
        return f"{time.strftime('%a %H:%M' if hours > 24 else '%H:%M', t)} · {y * 100:.0f}%" \
            + (" · charging" if pts[i][2] else "")
    low_high = (min(p for _t, p, _c in pts), max(p for _t, p, _c in pts)) if pts else None
    return {"series": [{"pts": xy, "role": "acc", "fill": True}], "bands": bands, "dot": bool(live and live[0] >= 0),
            "xticks": hour_ticks(start, now, 3 if hours <= 24 else 6), "describe": describe, "low_high": low_high,
            "yticks": [(0, "0%"), (0.5, "50%"), (1, "100%")],
            "empty": "No history yet. This computer notes every change while the phone is connected",
            "summary": f"Battery over the last {hours} hours" + (f", from {pts[0][1]:.0f}% to {pts[-1][1]:.0f}%" if pts else "")}


def storage_parts(d):
    """{total, free, photos?, videos?, audio?, downloads?} → [(key, label, bytes)]: the kinds, Other (the rest of
    what is used) and Free; just Used and Free without the kinds. Kinds can overlap (a downloaded photo counts
    twice), so they are scaled down to never add up to more than what is used."""
    total = max(0, int(d.get("total") or 0))
    free = min(total, max(0, int(d.get("free") or 0)))
    used = total - free
    if not total:
        return []
    known = [(k, label, max(0, int(d.get(k) or 0))) for k, label in CATS if k in d]
    if not known:
        return [("used", "Used", used), ("free", "Free", free)]
    s = sum(n for _k, _l, n in known)
    k = used / s if s > used else 1
    parts = [(key, label, int(n * k)) for key, label, n in known]
    return parts + [("other", "Other", used - sum(n for _k, _l, n in parts)), ("free", "Free", free)]


def blocks(parts, width, gap=2, least=3):
    """[(key, label, bytes)] → [(x, w, key, label, bytes)] across `width` px: in proportion, parts at zero left out,
    each at least `least` px so a small one still shows (the biggest gives up the difference)."""
    shown = [p for p in parts if p[2] > 0]
    if not shown or width <= 0:
        return []
    room, total = width - gap * (len(shown) - 1), sum(p[2] for p in shown)
    ws = [max(least, room * p[2] / total) for p in shown]
    big = ws.index(max(ws))
    ws[big] -= sum(ws) - room
    out, x = [], 0.0
    for p, w in zip(shown, ws):
        out.append((x, w) + tuple(p))
        x += w + gap
    return out


def clean_items(raw):
    """cleanup's videos or downloads → [(id, name, bytes, ms)], biggest first; anything malformed left out.
    Times are taken as seconds (MediaStore's), or as ms when they're that big."""
    out = []
    for f in raw if isinstance(raw, list) else []:
        try:
            t = float(f.get("time") or 0)
            out.append((f["id"], str(f.get("name") or "?"), max(0, int(f.get("size") or 0)), int(t if t > 1e11 else t * 1000)))
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
    return sorted(out, key=lambda f: -f[2])


def tone(look, key, alpha=1.0):
    """A colour of the app's look (or a series colour) for the current light/dark mode."""
    mode = "dark" if Adw.StyleManager.get_default().get_dark() else "light"
    key = ROLE.get(key, key)
    c = Gdk.RGBA()
    c.parse(SERIES[mode].get(key) or look[mode][key])
    c.alpha = alpha
    return c


def rect(x, y, w, h):
    return Graphene.Rect().init(x, y, w, h)


def follow_mode(widget):
    """Custom-drawn widgets pick their colours in code: redraw when the app turns light or dark."""
    Adw.StyleManager.get_default().connect("notify::dark", lambda *_: widget.queue_draw())


class Chart(Gtk.Widget):
    """A time chart: area and line series, tinted stretches, a recessive grid, axis labels, a dot at "now", and a
    hover line with a tooltip. The model (battery_model, speed_model) hands everything in as 0..1 fractions."""

    def __init__(self, look, height):
        super().__init__(hexpand=True, height_request=height, has_tooltip=True, accessible_role=Gtk.AccessibleRole.IMG)
        self.look, self.model, self.hx, self.left = look, {}, None, 40
        self.font = Pango.FontDescription.from_string(f"{look['mono']} 8.5")
        self.sans = Pango.FontDescription.from_string(f"{look['sans']} 10")
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", lambda _c, x, _y: self.hover(x))
        motion.connect("leave", lambda *_: self.hover(None))
        self.add_controller(motion)
        self.connect("query-tooltip", self.tip)
        follow_mode(self)

    def set_model(self, model):
        self.model = model
        widths = [self.create_pango_layout(t) for _f, t in model.get("yticks", ())]
        for lay in widths:
            lay.set_font_description(self.font)
        self.left = max([lay.get_pixel_size()[0] for lay in widths] or [0]) + 16
        self.update_property([Gtk.AccessibleProperty.LABEL], [model.get("summary", "")])
        self.queue_draw()

    def frame(self):
        return self.left, 10, max(1, self.get_width() - self.left - 8), max(1, self.get_height() - 10 - 26)

    def hover(self, x):
        self.hx = x
        self.queue_draw()

    def at(self, x):
        L, _T, W, _H = self.frame()
        f = (x - L) / W
        say = self.model.get("describe")
        return f, (say(f) if say and 0 <= f <= 1 else None)

    def tip(self, _w, x, _y, _keyboard, tooltip):
        text = self.at(x)[1]
        if text:
            tooltip.set_text(text)
        return bool(text)

    def text(self, snap, s, x, y, color, align=0.5, font=None):
        lay = self.create_pango_layout(s)
        lay.set_font_description(font or self.font)
        tw, th = lay.get_pixel_size()
        x = min(max(x - tw * align, 0), self.get_width() - tw)  # labels at the edges stay whole
        snap.save()
        snap.translate(Graphene.Point().init(x, y - th / 2))
        snap.append_layout(lay, color)
        snap.restore()

    def circle(self, snap, x, y, r, color):
        b = Gsk.PathBuilder.new()
        b.add_circle(Graphene.Point().init(x, y), r)
        snap.append_fill(b.to_path(), Gsk.FillRule.WINDING, color)

    def do_snapshot(self, snap):
        m, look = self.model, self.look
        L, T, W, H = self.frame()
        X = lambda f: L + f * W  # noqa: E731
        Y = lambda f: T + (1 - f) * H  # noqa: E731
        faint = tone(look, "faint")
        drawn = [s for s in m.get("series", ()) if len(s["pts"]) >= 2]
        if not drawn:  # nothing to show yet: a baseline and a word, no scale
            snap.append_color(tone(look, "line2"), rect(L, T + H, W, 1))
            self.text(snap, m.get("empty", ""), L + W / 2, T + H / 2, tone(look, "muted"), font=self.sans)
            return
        for x0, x1 in m.get("bands", ()):  # charging: a soft green stretch, and a firm strip along the bottom
            snap.append_color(tone(look, "ok", 0.09), rect(X(x0), T, X(x1) - X(x0), H))
            snap.append_color(tone(look, "ok", 0.85), rect(X(x0), T + H - 3, X(x1) - X(x0), 3))
        for f, label in m.get("yticks", ()):
            snap.append_color(tone(look, "line2" if f == 0 else "line"), rect(L, round(Y(f)), W, 1))
            self.text(snap, label, L - 10, Y(f), faint, align=1)
        for f, label in m.get("xticks", ()):
            snap.append_color(tone(look, "line2"), rect(round(X(f)), T + H, 1, 4))
            self.text(snap, label, X(f), T + H + 15, faint)
        stroke = Gsk.Stroke.new(2)
        stroke.set_line_join(Gsk.LineJoin.ROUND)
        stroke.set_line_cap(Gsk.LineCap.ROUND)
        for s in reversed(drawn):  # the first series is the main one: drawn last, on top
            pts = [(X(x), Y(y)) for x, y in s["pts"]]
            line = Gsk.PathBuilder.new()
            line.move_to(*pts[0])
            for p in pts[1:]:
                line.line_to(*p)
            if s.get("fill"):
                area = Gsk.PathBuilder.new()
                area.move_to(pts[0][0], T + H)
                for p in pts:
                    area.line_to(*p)
                area.line_to(pts[-1][0], T + H)
                area.close()
                snap.push_fill(area.to_path(), Gsk.FillRule.WINDING)
                snap.append_linear_gradient(rect(L, T, W, H), Graphene.Point().init(0, T), Graphene.Point().init(0, T + H),
                                            stops((0, tone(look, s["role"], 0.30)), (1, tone(look, s["role"], 0.02))))
                snap.pop()
            snap.append_stroke(line.to_path(), stroke, tone(look, s["role"]))
            if m.get("dot"):
                x, y = pts[-1]
                self.circle(snap, x, y, 9, tone(look, s["role"], 0.18))
                self.circle(snap, x, y, 6, tone(look, "tile"))
                self.circle(snap, x, y, 4, tone(look, s["role"]))
        if self.hx is not None:
            f, said = self.at(self.hx)
            if said:
                snap.append_color(tone(look, "ink", 0.22), rect(round(self.hx), T, 1, H))
                y = interp(drawn[0]["pts"], f)
                if y is not None:
                    self.circle(snap, self.hx, Y(y), 5, tone(look, "tile"))
                    self.circle(snap, self.hx, Y(y), 3.5, tone(look, "ink"))


class Shares(Gtk.Widget):
    """One whole split into its parts, each its own rounded block with a 2 px gap; pointing at one names it."""

    def __init__(self, look):
        super().__init__(hexpand=True, height_request=26, has_tooltip=True, accessible_role=Gtk.AccessibleRole.IMG)
        self.look, self.parts = look, []
        self.connect("query-tooltip", self.tip)
        follow_mode(self)

    def set_parts(self, parts):
        self.parts = parts
        self.update_property([Gtk.AccessibleProperty.LABEL],
                             ["Storage: " + ", ".join(f"{label} {fmt_size(n)}" for _k, label, n in parts)])
        self.queue_draw()

    def tip(self, _w, x, _y, _keyboard, tooltip):
        total = sum(p[2] for p in self.parts) or 1
        for x0, w, _key, label, n in blocks(self.parts, self.get_width()):
            if x0 <= x <= x0 + w:
                tooltip.set_text(f"{label} · {fmt_size(n)} · {n * 100 / total:.0f}%")
                return True
        return False

    def do_snapshot(self, snap):
        h = self.get_height()
        for x, w, key, _label, _n in blocks(self.parts or [("free", "", 1)], self.get_width()):  # empty: a bare track
            r = rect(x, 0, w, h)
            snap.push_rounded_clip(rounded(r, min(6, w / 2)))
            snap.append_color(tone(self.look, key), r)
            snap.pop()


class Swatch(Gtk.Widget):
    """A small colour key for a legend."""

    def __init__(self, look, key, alpha=1.0, w=10, h=10):
        super().__init__(width_request=w, height_request=h, valign=Gtk.Align.CENTER)
        self.look, self.key, self.alpha = look, key, alpha
        follow_mode(self)

    def do_snapshot(self, snap):
        r = rect(0, 0, self.get_width(), self.get_height())
        snap.push_rounded_clip(rounded(r, 3))
        snap.append_color(tone(self.look, self.key, self.alpha), r)
        snap.pop()


def label(text="", classes=(), **kw):
    return Gtk.Label(label=text, css_classes=list(classes), **{"xalign": 0, **kw})


class Page(Gtk.ScrolledWindow):
    """What every page shares: scrolling, a calm width, the "phone not connected" note, and greying out what needs
    the phone (`self.live`) while it's away. Subclasses fill `self.box` and implement update(online, pstats)."""
    actions = ()

    def __init__(self, win, away, sub="Open Orbit Link on the phone, on the same Wi-Fi", width=1160):
        super().__init__(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.win, self.live, self.sync = win, [], False
        self.O = sys.modules[type(win).__module__]  # orbit.py: __main__ in the app, `orbit` when imported
        self.look = self.O.LOOK
        self.box = Gtk.Box(orientation=V, spacing=16, css_classes=["dpage"])
        self.away = Gtk.Box(spacing=14, css_classes=["pcard", "dnote"], visible=False)
        self.away.append(Gtk.Image(icon_name="ph-device-mobile-symbolic"))
        words = Gtk.Box(orientation=V, spacing=2, valign=Gtk.Align.CENTER)
        words.append(label(away, ["who"], wrap=True))
        words.append(label(sub, ["sub", "small"], wrap=True))
        self.away.append(words)
        self.box.append(self.away)
        self.set_child(Adw.Clamp(maximum_size=width, child=self.box, margin_start=26, margin_end=26, margin_top=10,
                                 margin_bottom=22))
        self.connect("map", lambda *_: self.shown())

    def shown(self):
        self.refresh()

    def refresh(self):
        on = bool(self.win.ph.get("online"))
        self.away.set_visible(not on)
        for w in self.live:
            w.set_sensitive(on)
        was, self.sync = self.sync, True  # what update() sets is the phone's state, not someone asking for a change
        try:
            self.update(on, self.win.pstats if on else {})
        finally:
            self.sync = was

    def update(self, on, p):
        pass

    def heading(self, text, extra=None):
        head = Gtk.Box(spacing=10, css_classes=["sechead"])
        head.append(label(text, hexpand=True))
        if extra:
            head.append(extra)
        return head


class Storage(Page):
    def __init__(self, win):
        super().__init__(win, "Connect the phone to see what fills it")
        self.detail = {}
        card = Gtk.Box(orientation=V, spacing=14, css_classes=["pcard"])
        card.append(self.heading("Storage"))
        nums = Gtk.Box(spacing=8)
        self.used = label("–", ["lbig", "mono"])
        nums.append(self.used)
        self.of = label("", ["unit"], valign=Gtk.Align.END, margin_bottom=4, hexpand=True)
        nums.append(self.of)
        self.free = label("", ["sub", "mono"], valign=Gtk.Align.END, margin_bottom=4)
        nums.append(self.free)
        card.append(nums)
        self.bar = Shares(self.look)
        card.append(self.bar)
        self.legend = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, min_children_per_line=3, max_children_per_line=6,
                                  column_spacing=18, row_spacing=12, homogeneous=True, margin_top=4)
        card.append(self.legend)
        self.msg = Gtk.Box(spacing=10, visible=False, css_classes=["sub", "small"])
        self.msg.append(Gtk.Image(icon_name="ph-info-symbolic"))
        self.msg_text = label("", wrap=True, hexpand=True)
        self.msg.append(self.msg_text)
        card.append(self.msg)
        self.box.append(card)

        # Make room: the phone counts, you pick, and Android's own dialog on the phone asks before anything goes
        self.clean, self.items, self.open_list, self.picked, self.asked, self.was_on = None, {}, None, set(), set(), False
        head = Gtk.Box(spacing=8, margin_top=8, margin_start=2)
        head.append(Gtk.Image(icon_name="ph-broom-symbolic"))
        head.append(label("Make room", ["mktitle"]))
        head.append(label("· you pick, the phone asks before anything goes", ["sub"], hexpand=True))
        self.spin = Adw.Spinner(visible=False)
        head.append(self.spin)
        self.box.append(head)
        grid = Gtk.Grid(column_spacing=14, row_spacing=14, column_homogeneous=True, css_classes=["mk"],
                        vexpand=False)  # set, so the cards' bottom-aligned buttons don't stretch the page
        self.cards = {}
        for col, (key, icon, title) in enumerate((("backed_up", "ph-images-symbolic", "Already backed up here"),
                                                  ("videos", "ph-file-video-symbolic", "Big videos"),
                                                  ("downloads", "ph-download-simple-symbolic", "Old downloads & installers"))):
            c = self.cards[key] = self.tile(icon, title)
            c.btn.connect("clicked", lambda _b, k=key: self.let_go(k, {"t": "cleanup_free", "what": "backed_up"})
                          if k == "backed_up" else self.toggle(k))
            grid.attach(c, col, 0, 1, 1)
        self.cards["backed_up"].btn.add_css_class("primary")
        self.note = Gtk.Box(spacing=14, css_classes=["pcard", "dnote"], visible=False)
        self.note.append(Gtk.Image(icon_name="ph-info-symbolic"))
        self.note_text = label("", ["sub"], wrap=True, hexpand=True, valign=Gtk.Align.CENTER)
        self.note.append(self.note_text)
        grid.attach(self.note, 0, 0, 3, 1)  # takes the three cards' place when the phone can't count
        self.review = Gtk.Box(orientation=V, spacing=2, css_classes=["pcard"], visible=False)
        grid.attach(self.review, 0, 1, 3, 1)
        apps = self.tile("ph-squares-four-symbolic", "Apps and their caches")
        apps.num.set_visible(False)
        apps.line.set_label("Android lets only you clear other apps' data. Its settings list every app by size, "
                            "each with its own Clear cache.")
        apps.line.set_margin_top(10)
        apps.btn.set_child(Adw.ButtonContent(icon_name="ph-gear-six-symbolic", label="Open the phone's storage settings",
                                               can_shrink=True))
        apps.btn.set_visible(True)
        apps.btn.connect("clicked", lambda *_: win.link.request({"t": "storage_settings"}, lambda r: win.toast(
            r.get("msg") or ("Storage settings are open on the phone" if r.get("ok") else "The phone couldn't open its settings"))))
        grid.attach(apps, 0, 2, 1, 1)

        ram = win.card("Memory (RAM)", "ph-cpu-symbolic")
        ram.set_hexpand(True)
        nums = Gtk.Box(spacing=8, margin_top=10)
        self.ram_used = label("–", ["lbig", "mono"])
        nums.append(self.ram_used)
        self.ram_of = label("", ["unit"], valign=Gtk.Align.END, margin_bottom=4)
        nums.append(self.ram_of)
        ram.append(nums)
        self.ram_bar = Gtk.ProgressBar(css_classes=["meter"], margin_top=12)
        ram.append(self.ram_bar)
        ram.append(label("Android keeps recently used apps in memory so they open fast, and frees it on its own when "
                         "something needs it. There's nothing to clean.", ["faint", "small"], wrap=True, margin_top=12))
        grid.attach(ram, 1, 2, 2, 1)
        self.box.append(grid)
        self.live.append(grid)
        self.render_clean()

    def tile(self, icon, title):
        """A Make room card: a number, a line under it, a button at the bottom."""
        c = self.win.card(title, icon)
        c.num = label("–", ["lbig", "mono"], margin_top=10)
        c.line = label("", ["sub", "small"], wrap=True, margin_top=2)
        c.btn = Gtk.Button(css_classes=["btn"], halign=Gtk.Align.START, margin_top=14, visible=False)
        for w in (c.num, c.line, Gtk.Box(vexpand=True), c.btn):
            c.append(w)
        return c

    def shown(self):
        self.was_on = False  # what fills the phone, counted afresh each time the page opens
        super().shown()

    def ask(self):
        self.spin.set_visible(True)
        self.win.link.request({"t": "storage_detail"}, self.got_detail)
        self.win.link.request({"t": "cleanup"}, self.got_cleanup)
        if self.clean is None:
            self.render_clean()

    def got_detail(self, r):
        self.detail = r if r.get("ok") else {}
        self.refresh()

    def got_cleanup(self, r):
        for k in list(self.asked):  # what the phone asked about changed: the person answered it
            if (self.clean or {}).get(k) != r.get(k):
                self.asked.discard(k)
        self.clean = r
        self.spin.set_visible(False)
        self.render_clean()

    def render_clean(self):
        r, cards = self.clean, self.cards
        ok = bool(r and r.get("ok"))
        self.note.set_visible(r is not None and not ok)
        self.note_text.set_label((r or {}).get("msg") or "The phone couldn't look through its storage")
        for c in cards.values():
            c.set_visible(r is None or ok)
            c.btn.set_visible(False)
            c.num.set_label("–")
            c.num.set_css_classes(["lbig", "mono"])
            c.line.set_label("Counting…" if self.spin.get_visible() else "")
        self.items = {k: clean_items(r.get(k)) for k in ("videos", "downloads")} if ok else {}
        if not ok:
            self.render_list()
            return
        b = r.get("backed_up") if isinstance(r.get("backed_up"), dict) else {}
        n, size = int(b.get("count") or 0), int(b.get("bytes") or 0)
        c = cards["backed_up"]
        c.num.set_label(fmt_size(size))
        c.num.set_css_classes(["lbig", "mono"] + ([] if n else ["faint"]))  # nothing to clear: calm, not a zero to fix
        c.line.set_label(f"{n:,} photo{'s are' if n != 1 else ' is'} safe on this computer" if n else
                         "Photos backed up to this computer show up here, ready to clear from the phone")
        self.button(c.btn, "backed_up", "ph-broom-symbolic", f"Free {fmt_size(size)} on the phone", n > 0)
        for key, some, none in (("videos", "video{} over 300 MB", "No videos over 300 MB"),
                                ("downloads", "old download{} and installers", "No old downloads or installers")):
            items, c = self.items[key], cards[key]
            c.num.set_label(fmt_size(sum(f[2] for f in items)))
            c.num.set_css_classes(["lbig", "mono"] + ([] if items else ["faint"]))
            c.line.set_label(f"{len(items):,} " + some.format("s" if len(items) != 1 else "") if items else none)
            self.button(c.btn, None, "ph-list-checks-symbolic", "Hide the list" if self.open_list == key else "Review",
                        bool(items))
        self.render_list()

    def button(self, btn, key, icon, text, show):
        """A card's button; "Confirm on the phone" while the phone's own delete dialog waits for an answer."""
        waiting = key in self.asked
        btn.set_child(Adw.ButtonContent(icon_name="ph-device-mobile-symbolic" if waiting else icon, can_shrink=True,
                                        label="Confirm on the phone" if waiting else text))
        btn.set_sensitive(not waiting)
        btn.set_visible(show)

    def toggle(self, key):
        self.open_list = None if self.open_list == key else key
        self.render_clean()

    def render_list(self):
        """The open card's files, in place under the cards, each with a box to tick."""
        while (c := self.review.get_first_child()):
            self.review.remove(c)
        key = self.open_list
        items = self.items.get(key) or []
        self.review.set_visible(bool(items))
        if not items:
            self.open_list = None
            return
        head = Gtk.Box(spacing=10, margin_bottom=6)
        head.append(label("Big videos, biggest first" if key == "videos" else "Old downloads & installers, biggest first",
                          ["sechead"], hexpand=True))
        every = Gtk.Button(css_classes=["chip"])
        head.append(every)
        self.review.append(head)
        checks = []
        for fid, name, size, ms in items:
            row = Gtk.Box(spacing=14)
            row.append(label(name, ellipsize=END, hexpand=True))
            row.append(label(self.O.when(ms) if ms else "", ["when"]))
            row.append(label(fmt_size(size), ["mono", "sub", "small"], width_chars=7, xalign=1))
            chk = Gtk.CheckButton(child=row, active=fid in self.picked, css_classes=["mkrow"])
            chk.connect("toggled", lambda b, i=fid: ((self.picked.add if b.get_active() else self.picked.discard)(i),
                                                     self.sum_up(key, every, foot_text, rm)))
            checks.append(chk)
            self.review.append(chk)
        foot = Gtk.Box(spacing=10, margin_top=8)
        foot_text = label("", ["sub", "small"], hexpand=True)
        foot.append(foot_text)
        rm = Gtk.Button(css_classes=["chip", "danger"])
        rm.connect("clicked", lambda *_: self.let_go(key, {"t": "cleanup_free",
                                                          "ids": [f[0] for f in items if f[0] in self.picked]}))
        foot.append(rm)
        self.review.append(foot)
        def pick_all(_b):
            on = not all(c.get_active() for c in checks)
            for c in checks:
                c.set_active(on)
        every.connect("clicked", pick_all)
        self.sum_up(key, every, foot_text, rm)

    def sum_up(self, key, every, foot_text, rm):
        mine = [f for f in self.items.get(key) or [] if f[0] in self.picked]
        every.set_label("Pick none" if len(mine) == len(self.items.get(key) or []) else "Pick all")
        foot_text.set_label(f"{len(mine)} picked · {fmt_size(sum(f[2] for f in mine))}" if mine else
                            "Tick what to remove. The phone shows its own delete dialog first")
        self.button(rm, key, "ph-trash-symbolic", "Remove from the phone", True)
        rm.set_sensitive(bool(mine) and key not in self.asked)

    def let_go(self, key, msg):
        def done(r):
            if not r.get("ok"):
                self.win.toast(r.get("msg") or "The phone couldn't do that")
                return
            if r.get("asked"):
                self.asked.add(key)
            elif r.get("msg"):
                self.win.toast(r["msg"])
            self.render_clean()
            for secs in (8, 20):  # count again once the person has had time to answer on the phone
                GLib.timeout_add_seconds(secs, lambda last=secs == 20: self.recount(key if last else None) and False)
        self.win.link.request(msg, done)

    def recount(self, key=None):
        self.asked.discard(key)  # the last try: whatever the answer, the button is free again
        if self.win.ph.get("online"):
            self.ask()
        else:
            self.render_clean()

    def update(self, on, p):
        if on and not self.was_on:
            self.ask()
        self.was_on = on
        d = {**self.detail, **({"total": p["storage_total"], "free": p.get("storage_free", 0)} if p.get("storage_total") else {})}
        parts = storage_parts(d) if on else []
        total = sum(n for _k, _l, n in parts)
        free = next((n for k, _l, n in parts if k == "free"), 0)
        self.used.set_label(fmt_size(total - free) if parts else "–")
        self.of.set_label(f"used of {fmt_size(total)}" if parts else "")
        self.free.set_label(f"{fmt_size(free)} free" if parts else "")
        self.bar.set_parts(parts)
        while (c := self.legend.get_first_child()):
            self.legend.remove(c)
        for key, name, n in parts:
            cell = Gtk.Box(spacing=10)
            cell.append(Swatch(self.look, key))
            words = Gtk.Box(orientation=V)
            words.append(label(name, ["sub", "small"]))
            words.append(label(fmt_size(n), ["mono"]))
            cell.append(words)
            self.legend.append(cell)
        msg = self.detail.get("msg") if on else ""
        self.msg.set_visible(bool(msg))
        self.msg_text.set_label(msg or "")
        rt, rf = p.get("ram_total", 0), p.get("ram_free", 0)
        self.ram_used.set_label(fmt_size(rt - rf) if rt else "–")
        self.ram_of.set_label(f"in use of {fmt_size(rt)}" if rt else "")
        self.ram_bar.set_fraction((rt - rf) / rt if rt else 0)


PAGES = {"storage": Storage}  # battery, sound, network and the clipboard open on the home page itself (hover.py)


def selftest():
    assert [fmt_dur(s) for s in (20, 45 * 60, 4200, 7200, 86400 + 4 * 3600, 2 * 86400)] == \
        ["1 min", "45 min", "1 h 10 min", "2 h", "1 day 4 h", "2 days"]
    assert [fmt_size(n) for n in (0, 950e3, 12.4e6, 4.24e9, 9.96e9, 52.3e9, 128e9)] == \
        ["0 B", "950 KB", "12 MB", "4.2 GB", "10 GB", "52 GB", "128 GB"]
    assert clean_log([[30, 50, 0], [10, 140, 1], ["x"], None, [20, -3, True]]) == \
        [(10.0, 100.0, True), (20.0, 0.0, True), (30.0, 50.0, False)]
    # time windows: the level at the start is carried in, the line runs on to now (live when connected)
    now, h = 1_800_000_000.0, 3600
    log = [(now - 30 * h, 90.0, False), (now - 20 * h, 60.0, False), (now - 10 * h, 40.0, True), (now - 9 * h, 80.0, False)]
    pts = window_points(log, now, 24)
    assert pts[0] == (now - 24 * h, 90.0, False) and pts[-1] == (now, 80.0, False) and len(pts) == 5
    assert window_points(log, now, 48)[0] == log[0] and window_points([], now, 24) == []
    assert window_points(log, now, 24, live=(72, True))[-1] == (now, 72.0, True)
    m = battery_model(log, now, 24, live=(72, True))
    xs = [x for x, _y in m["series"][0]["pts"]]
    assert xs[0] == 0 and xs[-1] == 1 and xs == sorted(xs) and all(0 <= y <= 1 for _x, y in m["series"][0]["pts"])
    assert m["bands"] == [(14 / 24, 15 / 24)] and m["low_high"] == (40.0, 90.0)
    assert 7 <= len(m["xticks"]) <= 8 and all(0 < f <= 1 for f, _l in m["xticks"])
    assert 7 <= len(battery_model(log, now, 48)["xticks"]) <= 8
    assert m["describe"](14.5 / 24).endswith("60% · charging") and m["describe"](1.5) is None
    assert [e[1] for e in run_of(log, False)] == [80.0] and run_of(log, True) == [] and run_of([], True) == []
    assert interp([(0, 0), (1, 1)], 0.25) == 0.25 and interp([(0, 0), (1, 1)], 2) is None
    # estimates: the phone's own while charging, else the slope since this charge began; nothing when unsure
    assert estimate([], now, 64, True, full_in=4200) == 4200
    chg = [(now - 30 * 60, 40.0, True)]
    assert estimate(chg, now, 55, True) == 90 * 60  # 15 % in 30 min: the last 45 % takes 90 min
    assert estimate(chg, now, 41, True) is None and estimate(chg, now, 100, True) is None
    assert estimate([(now - 5 * 60, 40.0, True)], now, 45, True) is None  # too short to tell
    bat = [(now - 3 * h, 80.0, True), (now - 2 * h, 80.0, False)]
    assert estimate(bat, now, 70, False) == 14 * h  # 10 % in 2 h: 70 % lasts 14 h
    assert estimate(bat, now, 70, True) is None and estimate(bat, now, -1, False) is None
    assert estimate([(now - 20 * h, 99.0, False)], now, 98, False) is None  # older than 6 h: not this discharge
    # storage: kinds scaled to what's used, Other is the rest; just Used/Free without photo access
    parts = storage_parts({"total": 128e9, "free": 48e9, "photos": 20e9, "videos": 30e9, "audio": 2e9, "downloads": 4e9})
    assert [k for k, _l, _n in parts] == ["photos", "videos", "audio", "downloads", "other", "free"]
    assert dict((k, n) for k, _l, n in parts)["other"] == 24e9 and sum(n for _k, _l, n in parts) == 128e9
    over = storage_parts({"total": 100, "free": 40, "photos": 50, "videos": 70})
    assert sum(n for k, _l, n in over if k != "free") == 60 and all(n >= 0 for _k, _l, n in over)
    assert storage_parts({"total": 100, "free": 30, "msg": "Allow…"}) == [("used", "Used", 70), ("free", "Free", 30)]
    assert storage_parts({}) == [] and storage_parts({"total": 10, "free": 50})[-1] == ("free", "Free", 10)
    bl = blocks([("a", "A", 1), ("b", "B", 0), ("c", "C", 999)], 402)
    assert [b[2] for b in bl] == ["a", "c"] and bl[0][1] == 3 and abs(bl[-1][0] + bl[-1][1] - 402) < 1e-6
    assert blocks([], 100) == [] and blocks([("a", "A", 5)], 0) == []
    # make room: the phone's lists, biggest first, seconds or ms, junk left out
    got = clean_items([{"id": 1, "name": "a.mp4", "size": 5, "time": 1_700_000_000}, {"name": "no id"}, "junk",
                       {"id": 2, "name": "b.apk", "size": "9", "time": 1_700_000_000_000}, {"id": 3, "size": "x"},
                       {"id": 4, "name": None, "size": -3}])
    assert got == [(2, "b.apk", 9, 1_700_000_000_000), (1, "a.mp4", 5, 1_700_000_000_000), (4, "?", 0, 0)]
    assert clean_items(None) == [] and clean_items({"id": 1}) == []
    icons = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "assets", "icons", "hicolor", "scalable", "actions")
    import re
    for name in set(re.findall(r'"(ph-[a-z-]+-symbolic)"', open(__file__).read())):
        assert os.path.exists(os.path.join(icons, name + ".svg")), name
    print("details selftest ok")


if __name__ == "__main__" and sys.argv[1:] == ["--selftest"]:
    selftest()
