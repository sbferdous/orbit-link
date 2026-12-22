#!/usr/bin/env python3
"""Five of Home's cards, full size: Battery, Sound, Storage & memory, Network and Clipboard.

The window builds a page the first time its card opens (`PAGES[name](win)`), puts the page's `actions` in its top
bar and calls `refresh()` whenever new phone numbers or clips arrive while the page shows. A page only reads the
window's state (win.pstats, win.ph, win.settings) and acts through the same requests as the small cards."""
import math
import os
import sys
import time
from collections import deque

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
RINGER = {"normal": "Calls and notifications ring out loud", "vibrate": "Calls and notifications only buzz",
          "silent": "No sound and no buzz. Alarms still ring"}
WIFI_WORDS = ["Very weak", "Weak", "Fair", "Good", "Excellent"]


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
            "empty": "No history yet. This laptop notes every change while the phone is connected",
            "summary": f"Battery over the last {hours} hours" + (f", from {pts[0][1]:.0f}% to {pts[-1][1]:.0f}%" if pts else "")}


def fold(text, lines=5, chars=360):
    """A long clip folded to its first lines, cut at a word, with an ellipsis; None when it is short enough."""
    cut = "\n".join(text.split("\n")[:lines])
    if len(cut) > chars:
        cut = cut[:chars].rsplit(" ", 1)[0]
    return None if cut == text else cut.rstrip() + "…"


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


def wifi_bars(rssi):
    """Wi-Fi strength in dBm → 0..4 bars, as phones draw it; -1 when unknown."""
    if not rssi or rssi >= 0:
        return -1
    return 4 if rssi >= -55 else 3 if rssi >= -67 else 2 if rssi >= -75 else 1 if rssi >= -85 else 0


def nice_max(v, floor=100e3):
    """The chart's top: the next 1, 2, 2.5 or 5 × 10ⁿ at or above v (at least `floor`)."""
    v = max(v, floor)
    k = 10 ** math.floor(math.log10(v))
    return next(m * k for m in (1, 2, 2.5, 5, 10) if v <= m * k + 1e-9)


class Speeds:
    """The phone's download and upload speed over the last `span` seconds (one sample per poll), and how much went
    each way while samples came in. Gaps longer than 10 s (the page was closed) aren't counted."""

    def __init__(self, span=60):
        self.span, self.pts, self.down, self.up = span, deque(), 0.0, 0.0

    def add(self, t, rx, tx):
        if self.pts:
            t0, rx0, tx0 = self.pts[-1]
            if t <= t0:
                return
            if t - t0 <= 10:
                self.down += (rx + rx0) / 2 * (t - t0)
                self.up += (tx + tx0) / 2 * (t - t0)
        self.pts.append((t, max(0, rx), max(0, tx)))
        while self.pts[0][0] < t - self.span:
            self.pts.popleft()


def speed_model(pts, now, rate, span=60):
    """What the speed chart draws: download and upload as 0..1 fractions of a round top speed. rate(b) → '2 MB/s'."""
    start = now - span
    pts = [p for p in pts if p[0] >= start]
    top = nice_max(max([max(rx, tx) for _t, rx, tx in pts] or [0]))
    down = [((t - start) / span, rx / top) for t, rx, _tx in pts]
    up = [((t - start) / span, tx / top) for t, _rx, tx in pts]

    def describe(f):
        if not pts:
            return None
        t, rx, tx = min(pts, key=lambda p: abs((p[0] - start) / span - f))
        ago = round(now - t)
        return f"{'now' if ago < 2 else f'{ago} s ago'} · ↓ {rate(rx)} · ↑ {rate(tx)}"
    return {"series": [{"pts": down, "role": "down", "fill": True}, {"pts": up, "role": "up", "fill": False}],
            "yticks": [(0, "0"), (0.5, rate(top / 2)), (1, rate(top))], "dot": True, "describe": describe,
            "xticks": [(0, "1 min ago"), (0.5, "30 s ago"), (1, "now")],
            "empty": "Speeds show up here every few seconds", "summary": "Download and upload speed, last minute"}


# ---------------- drawing ----------------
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


def keyed(look, key, text, alpha=1.0):
    """A legend entry: colour key + name."""
    box = Gtk.Box(spacing=7, css_classes=["legend"])
    box.append(Swatch(look, key, alpha))
    box.append(label(text))
    return box


# ---------------- the pages ----------------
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


class Battery(Page):
    def __init__(self, win):
        super().__init__(win, "Connect the phone to see its battery",
                         "Open Orbit Link on the phone. The chart shows what this laptop noted while it was connected")
        self.log, self.log_at, self.hours, self.live_pct = [], 0.0, 24, None
        top = Gtk.Box(spacing=14)
        hero = Gtk.Box(orientation=V, css_classes=["pcard", "hero"], width_request=330)
        num = Gtk.Box()
        self.big = label("–", ["hero-num", "mono"])
        num.append(self.big)
        self.unit = Gtk.Label(label="%", css_classes=["hero-unit"], valign=Gtk.Align.END, margin_bottom=14, margin_start=4)
        num.append(self.unit)
        hero.append(num)
        self.state = label("", ["state"], wrap=True)
        self.since = label("", ["sub", "small"], wrap=True, margin_top=4)
        self.level = Gtk.ProgressBar(css_classes=["meter", "level"], margin_top=18)
        self.range = label("", ["faint", "small"], wrap=True, vexpand=True, valign=Gtk.Align.END, margin_top=14)
        for w in (self.state, self.since, self.level, self.range):
            hero.append(w)
        top.append(hero)
        grid = Gtk.Box(orientation=V, spacing=14, hexpand=True, homogeneous=True)
        pair = None
        self.tiles = {}
        for i, (key, title, icon) in enumerate((("health", "Health", "ph-shield-check-symbolic"),
                                                ("temp", "Temperature", "ph-sun-symbolic"),
                                                ("watts", "Charging power", "ph-battery-charging-symbolic"),
                                                ("cycles", "Charge cycles", "ph-arrows-clockwise-symbolic"))):
            c = win.card(title, icon)
            c.val = label("–", ["lbig", "mono"], margin_top=8, ellipsize=END)
            c.hint = label("", ["faint", "small"], wrap=True, margin_top=2)
            c.append(c.val)
            c.append(c.hint)
            self.tiles[key] = c
            if i % 2 == 0:
                pair = Gtk.Box(spacing=14, homogeneous=True)
                grid.append(pair)
            pair.append(c)
        top.append(grid)
        self.box.append(top)

        chart = Gtk.Box(orientation=V, spacing=12, css_classes=["pcard"])
        legend = Gtk.Box(spacing=16, margin_end=8)
        legend.append(keyed(self.look, "acc", "Charge level"))
        legend.append(keyed(self.look, "ok", "Charging"))
        self.seg = win.segmented((("24", "24 hours", None), ("48", "48 hours", None)), self.set_hours)
        self.seg.add_css_class("small-seg")
        self.seg.select("24")
        head = self.heading("Last 24 hours", legend)
        self.chart_title = head.get_first_child()
        head.append(self.seg)
        chart.append(head)
        self.chart = Chart(self.look, 250)
        chart.append(self.chart)
        self.box.append(chart)

        self.box.append(label("Alerts on this laptop", ["sechead"], margin_top=6))
        alerts = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
        self.alerts = {}
        for key, title, sub in (("bat_hi", "Tell me at 80%", "A notification here when the phone reaches 80% while "
                                 "charging. Unplugging around 80% helps a battery last for years"),
                                ("bat_lo", "Tell me at 20%", "A notification here when the phone drops to 20%, so you "
                                 "can plug it in before it runs out")):
            row = Adw.SwitchRow(title=title, subtitle=sub)
            row.connect("notify::active", lambda r, _p, k=key: self.alert(k, r.get_active()))
            alerts.append(row)
            self.alerts[key] = row
        self.box.append(alerts)

    def shown(self):
        self.log_at = 0.0  # fresh history each time the page opens
        super().shown()

    def set_hours(self, key):
        self.hours = int(key)
        self.chart_title.set_label(f"Last {self.hours} hours")
        self.draw()

    def alert(self, key, on):
        if self.sync:
            return
        self.win.save(key, on)
        chip = getattr(self.win, key, None)  # the small card's chip says the same
        if chip and chip.get_active() != on:
            chip.set_active(on)

    def fetch(self):
        self.log_at = time.monotonic()
        self.win.link.request({"t": "battery_log"}, self.got_log)

    def got_log(self, r):
        if r.get("ok"):
            self.log = clean_log(r.get("log"))
            self.refresh()

    def draw(self):
        model = battery_model(self.log, time.time(), self.hours, self.live_pct)
        self.chart.set_model(model)
        lo_hi = model["low_high"]
        self.range.set_label(f"Last {self.hours} hours: between {lo_hi[0]:.0f}% and {lo_hi[1]:.0f}%" if lo_hi else "")

    def update(self, on, p):
        if time.monotonic() - self.log_at > 60:
            self.fetch()
        for key, row in self.alerts.items():
            row.set_active(bool(self.win.settings.get(key)))
        info = self.win.ph.get("info") or {}
        pct = p.get("battery", info.get("battery", -1)) if on else -1
        chg = bool(p.get("charging", info.get("charging"))) if on else False
        self.live_pct = (pct, chg) if pct >= 0 else None
        self.big.set_label(str(pct) if pct >= 0 else "–")
        self.unit.set_visible(pct >= 0)
        self.level.set_visible(pct >= 0)
        self.level.set_fraction(max(0, pct) / 100)
        run = run_of(self.log, chg) if pct >= 0 else []
        if run and run[-1] is not self.log[0]:  # (when the log starts mid-way, when it began is unknown)
            t, p0 = run[-1][0], run[-1][1]
            at = time.strftime("%H:%M" if time.time() - t < 20 * 3600 else "%a %H:%M", time.localtime(t))
            d = round(pct - p0)
            self.since.set_label(f"Plugged in at {at}" + (f" · +{d}% so far" if d > 0 else "") if chg else
                                 f"Unplugged at {at}" + (f" · {d}% since".replace("-", "−") if d < 0 else ""))
        else:
            self.since.set_label("")
        self.since.set_visible(bool(self.since.get_label()))
        left = estimate(self.log, time.time(), pct, chg, p.get("full_in", -1))
        if pct < 0:
            self.state.set_label("Not connected")
        elif chg and pct >= 100:
            self.state.set_label("Full · still plugged in")
        elif chg:
            self.state.set_label("Charging" + (f" · full in about {fmt_dur(left)}" if left else ""))
        else:
            self.state.set_label("On battery" + (f" · about {fmt_dur(left)} left" if left else ""))
        t = self.tiles
        health = p.get("health") or ""
        t["health"].val.set_label(health or "–")
        t["health"].hint.set_label("" if not on else "This phone doesn't say" if not health or health == "Unknown"
                                   else "No problems reported" if health == "Good"
                                   else "The phone reports a problem with its battery")
        temp = p.get("temp")
        t["temp"].val.set_label(f"{temp:.0f} °C" if temp else "–")
        hot = bool(temp and temp >= 40)
        t["temp"].val.set_css_classes(["lbig", "mono"] + (["warm"] if hot else []))
        t["temp"].hint.set_label("" if not temp else "Hot: unplug it and let it cool down" if temp >= 45
                                 else "Warm: normal while charging or gaming" if hot else "Normal")
        watts = p.get("watts") or 0
        t["watts"].val.set_label(f"{watts:.1f} W" if chg and 0 < watts < 10 else f"{watts:.0f} W" if chg and watts
                                 else "Charging" if chg else "–")
        t["watts"].hint.set_label("" if not on else "Fast charging" if chg and watts >= 15 else "Charging power right now"
                                  if chg and watts else "This phone doesn't report it" if chg else "Shows while the phone charges")
        cycles = p.get("cycles", -1)
        t["cycles"].val.set_label(str(cycles) if cycles is not None and cycles >= 0 else "–")
        t["cycles"].hint.set_label("" if not on else "A battery usually stays healthy for 500 or more"
                                   if cycles is not None and cycles >= 0 else "This phone doesn't share it")
        self.draw()


class Sound(Page):
    def __init__(self, win):
        super().__init__(win, "Connect the phone to change its sound", width=1000)
        self.want = {}
        vols = Gtk.Box(orientation=V, spacing=18, css_classes=["pcard"])
        vols.append(self.heading("Volume"))
        self.rows = {}
        for key, name, icon, hint in STREAMS:
            row = Gtk.Box(spacing=14)
            row.append(self.O.badge_icon(icon))
            words = Gtk.Box(orientation=V, width_request=230, valign=Gtk.Align.CENTER)
            words.append(label(name, ["vname"]))
            words.append(label(hint, ["faint", "small"], ellipsize=END))
            row.append(words)
            row.scale = Gtk.Scale(draw_value=False, hexpand=True, css_classes=["thin"], valign=Gtk.Align.CENTER)
            row.scale.set_range(0, 100)
            row.scale.set_increments(1, 10)
            row.scale.update_property([Gtk.AccessibleProperty.LABEL], [f"{name} volume"])
            row.scale.connect("change-value", lambda _s, _t, v, k=key: self.set_vol(k, v) or False)
            row.append(row.scale)
            row.pct = label("", ["mono", "sub", "small"], width_chars=4, xalign=1)
            row.append(row.pct)
            vols.append(row)
            self.rows[key] = row
            self.live.append(row)
        self.old = label("This phone shares only its media volume. Update Orbit Link on the phone for the others",
                         ["faint", "small"], wrap=True, visible=False)
        vols.append(self.old)

        side = Gtk.Box(spacing=14, homogeneous=True)
        ring = Gtk.Box(orientation=V, spacing=12, css_classes=["pcard"])
        ring.append(self.heading("Ringer"))
        self.ringer = win.segmented((("normal", "Ring", "ph-bell-symbolic"), ("vibrate", "Vibrate", "ph-vibrate-symbolic"),
                                     ("silent", "Silent", "ph-bell-slash-symbolic")),
                                    lambda k: win.phone_set({"t": "ringer", "mode": k}, "ringer", k))
        ring.append(self.ringer)
        self.ring_hint = label("", ["sub", "small"], wrap=True)
        ring.append(self.ring_hint)
        self.live.append(self.ringer)
        side.append(ring)
        toggles = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE, valign=Gtk.Align.START)
        self.dnd = Adw.SwitchRow(title="Do not disturb", subtitle="Hushes calls and notifications. Alarms still ring")
        self.torch = Adw.SwitchRow(title="Flashlight", subtitle="The light on the back of the phone")
        for row, key, icon in ((self.dnd, "dnd", "ph-moon-symbolic"), (self.torch, "torch", "ph-flashlight-symbolic")):
            row.add_prefix(self.O.badge_icon(icon))
            row.connect("notify::active", lambda r, _p, k=key: self.sync or win.phone_set({"t": k, "on": r.get_active()},
                                                                                          k, r.get_active()))
            toggles.append(row)
            self.live.append(row)
        side.append(toggles)
        self.box.append(side)
        self.box.append(vols)

    def set_vol(self, key, v):
        v = int(max(0, min(100, v)))
        self.rows[key].pct.set_label(f"{v}%")
        if key == "media":  # the card's own path: its slider and number stay in step
            self.win.set_phone_vol(v)
            return
        self.want[key] = v
        self.win.touched["vol_" + key] = GLib.get_monotonic_time()
        self.win.later("vol_" + key, lambda: self.win.link.request(
            {"t": "stream_vol", "stream": key, "v": self.want[key]}, lambda r: self.vol_done(key, r)), 120)

    def vol_done(self, key, r):
        if r.get("ok"):
            self.win.pstats.setdefault("volumes", {})[key] = self.want[key]
            return
        self.win.toast(r.get("msg") or "The phone couldn't change that volume")
        self.win.touched.pop("vol_" + key, None)  # show the phone's real level again
        self.win.poll_phone(force=True)

    def update(self, on, p):
        if p:
            self.ringer.select(p.get("ringer"))
            self.dnd.set_active(bool(p.get("dnd")))
            self.torch.set_active(bool(p.get("torch")))
            self.torch.set_visible(p.get("has_torch", True))
        self.ring_hint.set_label(RINGER.get(p.get("ringer"), "") if p else "")
        vols, now = p.get("volumes") or {}, GLib.get_monotonic_time()
        for key, row in self.rows.items():
            v = p.get("vol", vols.get("media")) if key == "media" else vols.get(key)
            if p:
                row.set_visible(key == "media" or key in vols)  # older phones send the media volume only
                self.old.set_visible(not vols)
            if now - self.win.touched.get("vol" if key == "media" else "vol_" + key, 0) > 3_000_000:
                row.scale.set_value(v or 0)
                row.pct.set_label(f"{v}%" if v is not None else "–")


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

        row = Gtk.Box(spacing=14)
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
        row.append(ram)
        go = win.card("Make room", "ph-broom-symbolic")
        go.set_size_request(380, -1)
        go.append(label("Big videos and apps you don't use are the quickest to clear.", ["sub", "small"], wrap=True,
                        margin_top=10))
        btns = Gtk.Box(spacing=8, margin_top=16, homogeneous=True)
        for icon, text, page in (("ph-folder-open-symbolic", "Browse files", "files"),
                                 ("ph-squares-four-symbolic", "Phone apps", "apps")):
            b = Gtk.Button(css_classes=["btn", "wide"], child=Adw.ButtonContent(icon_name=icon, label=text))
            b.connect("clicked", lambda _b, n=page: (self.win.unfocus(), self.win.show_page(n)))
            btns.append(b)
        go.append(btns)
        row.append(go)
        self.box.append(row)

    def shown(self):
        if self.win.ph.get("online"):  # what fills the phone, counted afresh each time the page opens
            self.win.link.request({"t": "storage_detail"}, self.got_detail)
        super().shown()

    def got_detail(self, r):
        self.detail = r if r.get("ok") else {}
        self.refresh()

    def update(self, on, p):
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


class Network(Page):
    def __init__(self, win):
        super().__init__(win, "Connect the phone to see its network")
        self.speeds, self.seen = Speeds(), None
        conn = Gtk.Box(orientation=V, spacing=4, css_classes=["pcard"])
        conn.append(self.heading("Connection"))
        row = Gtk.Box(spacing=40, margin_top=8)
        left = Gtk.Box(orientation=V, hexpand=True)
        top = Gtk.Box(spacing=16)
        self.kind = label("–", ["lbig", "mono"], ellipsize=END)
        top.append(self.kind)
        self.sig = Gtk.Box(spacing=3, valign=Gtk.Align.END, margin_bottom=7)
        for i in range(4):
            self.sig.append(Gtk.Box(css_classes=["sig"], height_request=7 + i * 5, valign=Gtk.Align.END))
        top.append(self.sig)
        left.append(top)
        self.strength = label("", ["sub", "small"])
        left.append(self.strength)
        self.plain = label("", ["sub", "small"], wrap=True, margin_top=12)
        left.append(self.plain)
        row.append(left)
        grid = Gtk.Grid(column_spacing=14, row_spacing=10, valign=Gtk.Align.CENTER, width_request=420)
        self.facts = {}
        for i, (key, name) in enumerate((("ip", "Address"), ("wifi", "Wi-Fi"), ("mobile", "Mobile network"))):
            grid.attach(label(name, ["sub", "small"], valign=Gtk.Align.CENTER), 0, i, 1, 1)
            self.facts[key] = label("–", ["mono", "small"] if key == "ip" else [], hexpand=True, ellipsize=END,
                                    selectable=key == "ip", valign=Gtk.Align.CENTER)
            grid.attach(self.facts[key], 1, i, 1, 1)
        self.copy = self.O.icon_button("ph-copy-symbolic", "Copy the phone's address", win.copy_ip)
        grid.attach(self.copy, 2, 0, 1, 1)
        self.live.append(self.copy)
        row.append(grid)
        conn.append(row)
        self.box.append(conn)

        speed = Gtk.Box(orientation=V, spacing=12, css_classes=["pcard"])
        speed.append(self.heading("Speed", label("last minute", ["faint", "small"])))
        nums = Gtk.Box(spacing=40)
        self.rates = {}
        for key, name in (("down", "Download"), ("up", "Upload")):
            col = Gtk.Box(orientation=V, spacing=2)
            col.append(keyed(self.look, key, name))
            self.rates[key] = label("–", ["lbig", "mono"])
            col.append(self.rates[key])
            nums.append(col)
        speed.append(nums)
        self.chart = Chart(self.look, 230)
        speed.append(self.chart)
        self.total = label("", ["faint", "small"])
        speed.append(self.total)
        self.box.append(speed)

    def update(self, on, p):
        info, rate = self.win.ph.get("info") or {}, self.O.human_rate
        if p and p is not self.seen:  # each new reading once (refresh also runs for clips and on opening)
            self.seen = p
            self.speeds.add(time.monotonic(), p.get("rx", 0), p.get("tx", 0))
        wifi = bool(p.get("wifi", info.get("wifi"))) if on else False
        net, bars = info.get("net") or "", info.get("signal", -1)
        rssi = p.get("rssi") if wifi else None
        wb = wifi_bars(rssi)
        if not on:
            self.kind.set_label("Offline")
            self.strength.set_label("")
            self.plain.set_label("")
        elif wifi:
            self.kind.set_label("Wi-Fi")
            self.strength.set_label(f"{WIFI_WORDS[wb]} signal" if wb >= 0 else "Connected")
            self.plain.set_label("Using Wi-Fi: downloads don't count against your mobile data.")
        else:
            self.kind.set_label(net or "Mobile data")
            self.strength.set_label(f"{bars} of 4 bars" if bars >= 0 else "No signal")
            self.plain.set_label("Using mobile data: big downloads count against your plan.")
        lit = (wb if wifi else bars) if on else -1
        for i, b in enumerate(self.bar_boxes()):
            b.set_css_classes(["sig"] + (["on"] if i < lit else []))
        self.facts["ip"].set_label((self.win.ph.get("ip") or "–") if on else "–")
        self.facts["wifi"].set_label(("Connected" + (f" · {rssi} dBm".replace("-", "−") if wb >= 0 else "")) if wifi
                                     else "Not connected" if on else "–")
        self.facts["mobile"].set_label(" · ".join(x for x in (net, f"{bars} of 4 bars" if bars >= 0 else "") if x)
                                       if on and net else "No mobile network" if on and bars < 0 else "–")
        pts = list(self.speeds.pts) if on else []
        now = pts[-1][0] if pts else time.monotonic()
        self.chart.set_model(speed_model(pts, now, rate))
        self.rates["down"].set_label(rate(p.get("rx", 0)) if p else "–")
        self.rates["up"].set_label(rate(p.get("tx", 0)) if p else "–")
        s = self.speeds
        self.total.set_label(f"While this page was open: {fmt_size(s.down)} down · {fmt_size(s.up)} up"
                             if s.down or s.up else "")

    def bar_boxes(self):
        c = self.sig.get_first_child()
        while c:
            yield c
            c = c.get_next_sibling()


class Clipboard(Page):
    def __init__(self, win):
        super().__init__(win, "The phone isn't connected",
                         "You can still copy from the history here. Sending to the phone waits until it's back",
                         width=900)
        self.opened, self.shown_as, self.asking = set(), None, 0
        top = Gtk.Box(spacing=10)
        self.search = Gtk.SearchEntry(placeholder_text="Search the history", hexpand=True)
        self.search.connect("search-changed", lambda *_: self.render(force=True))
        top.append(self.search)
        send = Gtk.Button(css_classes=["btn"], tooltip_text="Send what's on this laptop's clipboard to the phone",
                          child=Adw.ButtonContent(icon_name="ph-paper-plane-tilt-symbolic", label="Send this laptop's clipboard"))
        send.connect("clicked", lambda *_: win.send_clipboard())
        top.append(send)
        self.live.append(send)
        self.box.append(top)
        note = Gtk.Box(spacing=8, css_classes=["faint", "small"], margin_start=4)
        note.append(Gtk.Image(icon_name="ph-lock-symbolic"))
        self.count = label("", hexpand=True, wrap=True)
        note.append(self.count)
        self.box.append(note)
        self.list = Gtk.Box(orientation=V, spacing=10)
        self.box.append(self.list)

        # Clear history, asked once in place: the button turns into "Clear all? Clear · Keep"
        self.clear = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, hhomogeneous=False,
                               interpolate_size=True, valign=Gtk.Align.CENTER)
        ask = Gtk.Button(css_classes=["chip"], child=Adw.ButtonContent(icon_name="ph-broom-symbolic", label="Clear history"),
                         tooltip_text="Forget every item in the history")
        ask.connect("clicked", lambda *_: self.confirm(True))
        self.clear.add_named(ask, "ask")
        sure = Gtk.Box(spacing=8)
        self.sure_text = label("", ["sub", "small"])
        sure.append(self.sure_text)
        yes = Gtk.Button(label="Clear", css_classes=["chip", "danger"])
        yes.connect("clicked", lambda *_: (self.confirm(False), win.ask({"t": "clip_clear"}, "Clipboard history cleared")))
        no = Gtk.Button(label="Keep", css_classes=["chip"])
        no.connect("clicked", lambda *_: self.confirm(False))
        sure.append(yes)
        sure.append(no)
        self.clear.add_named(sure, "sure")
        self.actions = [self.clear]

    def confirm(self, on):
        self.asking += 1
        self.clear.set_visible_child_name("sure" if on else "ask")
        if on:
            n = len(self.win.ph.get("clips") or [])
            self.sure_text.set_label(f"Clear all {n}?" if n > 1 else "Clear it?")
            token = self.asking
            GLib.timeout_add_seconds(6, lambda: token == self.asking and self.confirm(False) and False)

    def update(self, on, p):
        clips = self.win.ph.get("clips") or []
        self.clear.set_sensitive(bool(clips))
        if not clips and self.clear.get_visible_child_name() == "sure":
            self.confirm(False)
        n = len(clips)
        self.count.set_label((f"{n} item{'s' if n != 1 else ''} · " if n else "")
                             + "Kept in memory only, never saved to disk. Restarting Orbit Link wipes it.")
        self.render()

    def render(self, force=False):
        clips = self.win.ph.get("clips") or []
        q = self.search.get_text().strip().casefold()
        on = bool(self.win.ph.get("online"))
        key = (tuple((c.get("text"), c.get("time"), c.get("from")) for c in clips), q, on)
        if key == self.shown_as and not force:
            return  # nothing changed: keep what's open and where the reader is
        self.shown_as = key
        while (c := self.list.get_first_child()):
            self.list.remove(c)
        hits = [c for c in clips if q in (c.get("text") or "").casefold()]
        if not hits:
            empty = Gtk.Box(orientation=V, spacing=6, margin_top=50, halign=Gtk.Align.CENTER)
            empty.append(Gtk.Image(icon_name="ph-clipboard-text-symbolic", css_classes=["bigicon"], margin_bottom=6))
            empty.append(Gtk.Label(label=f"Nothing matches “{self.search.get_text().strip()}”" if clips else "Nothing copied yet",
                                   css_classes=["np-title"]))
            if not clips:
                empty.append(Gtk.Label(label="Copy text on the phone or on this laptop and it shows up here",
                                       css_classes=["sub"]))
            self.list.append(empty)
        for c in hits:
            self.list.append(self.item(c, on))

    def item(self, c, on):
        text = c.get("text") or ""
        card = Gtk.Box(orientation=V, spacing=8, css_classes=["ncard"])
        head = Gtk.Box(spacing=8)
        phone = c.get("from") == "phone"
        head.append(Gtk.Image(icon_name="ph-device-mobile-symbolic" if phone else "ph-laptop-symbolic", css_classes=["sub"]))
        head.append(label("From the phone" if phone else "From this laptop", ["sub", "small"], hexpand=True))
        head.append(Gtk.Label(label=self.O.when(int(c.get("time") or 0) * 1000), css_classes=["when"]))
        card.append(head)
        body = label(text, ["cliptext"], wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, selectable=True)
        card.append(body)
        foot = Gtk.Box(spacing=8)
        short, key = fold(text), (text, c.get("time"))
        if short:
            more = Gtk.Button(css_classes=["flat", "morebtn"], valign=Gtk.Align.CENTER)

            def show(full):
                body.set_label(text if full else short)
                more.set_label("Show less" if full else f"Show all · {len(text):,} characters")
                (self.opened.add if full else self.opened.discard)(key)
            more.connect("clicked", lambda *_: show(key not in self.opened))
            show(key in self.opened)
            foot.append(more)
        foot.append(Gtk.Box(hexpand=True))
        for icon, name, tip, act, needs_phone in (
                ("ph-copy-symbolic", "Copy here", "Put it on this laptop's clipboard", lambda: self.copy(text), False),
                ("ph-paper-plane-tilt-symbolic", "Send to phone", "Put it on the phone's clipboard",
                 lambda: self.win.ask({"t": "clip_set", "text": text}, "Sent to the phone"), True),
                ("ph-x-symbolic", "Forget", "Remove it from the history",
                 lambda: self.win.ask({"t": "clip_forget", "text": text}), False)):
            b = Gtk.Button(css_classes=["chip"], tooltip_text=tip, child=Adw.ButtonContent(icon_name=icon, label=name),
                           sensitive=on or not needs_phone)
            b.connect("clicked", lambda _b, a=act: a())
            foot.append(b)
        card.append(foot)
        return card

    def copy(self, text):
        Gdk.Display.get_default().get_clipboard().set(text)
        self.win.toast("Copied on this laptop")


PAGES = {"battery": Battery, "sound": Sound, "storage": Storage, "network": Network, "clipboard": Clipboard}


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
    assert fold("short") is None and fold("a\nb\nc\nd\ne\nf\ng") == "a\nb\nc\nd\ne…"
    assert fold("word " * 200).endswith("word…") and len(fold("word " * 200)) <= 361 and len(fold("x" * 999)) == 361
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
    # network: bars, the ring buffer, the totals, the chart's scale
    assert [wifi_bars(r) for r in (-50, -60, -70, -80, -90, 0, None)] == [4, 3, 2, 1, 0, -1, -1]
    assert nice_max(2.4e6) == 2.5e6 and nice_max(0) == 100e3 and nice_max(5e5) == 5e5 and nice_max(5.1e5) == 1e6
    s = Speeds(span=60)
    for i in range(30):
        s.add(i * 3.0, 1000, 10)
    s.add(87.0, 5, 5)  # the same moment again: ignored
    assert len(s.pts) == 21 and s.pts[0][0] == 27.0 and s.down == 87_000 and s.up == 870
    s.add(200.0, 1000, 10)  # after a long gap: not counted as traffic
    assert s.down == 87_000 and len(s.pts) == 1
    sm = speed_model([(0.0, 0, 0), (30.0, 2.4e6, 1e5), (60.0, 1.2e6, 0)], 60.0, lambda b: f"{b:.0f}")
    assert all(abs(a - b) < 1e-9 for p, q in zip(sm["series"][0]["pts"], [(0, 0), (0.5, 0.96), (1, 0.48)]) for a, b in zip(p, q))
    assert sm["yticks"][-1] == (1, "2500000") and sm["series"][1]["pts"][1] == (0.5, 0.04)
    assert sm["describe"](0.98).startswith("now") and "30 s ago" in sm["describe"](0.5)
    assert speed_model([], 5.0, str)["series"][0]["pts"] == []
    assert set(PAGES) == {"battery", "sound", "storage", "network", "clipboard"}
    icons = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "assets", "icons", "hicolor", "scalable", "actions")
    import re
    for name in set(re.findall(r'"(ph-[a-z-]+-symbolic)"', open(__file__).read())):
        assert os.path.exists(os.path.join(icons, name + ".svg")), name
    print("details selftest ok")


if __name__ == "__main__" and sys.argv[1:] == ["--selftest"]:
    selftest()
