"""The phone's music, full size: a big cover, the controls, synced lyrics, and sound bars drawn from what the
phone is really playing (it sends 32 loudness bands a few dozen times a second while this page is open).

Lyrics are off until the person turns them on: they come from lrclib.net, a free lyrics library, so the song's
name, artist and length leave this computer (README: "no cloud" otherwise). Found lyrics are kept in ~/.cache."""
import hashlib
import json
import math
import os
import re
import sys
import threading
import time
import urllib.parse
import urllib.request

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Graphene, Gsk, Gtk  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))  # python -I leaves this folder out
import live  # noqa: E402

UA = "Orbit Link (https://github.com/sbferdous/orbit-link)"  # LRCLIB asks for the app's name and home page
CACHE = os.path.join(GLib.get_user_cache_dir(), "orbit-link", "lyrics")
API = "https://lrclib.net/api"
BANDS = 32

CSS = """
.player { padding: 8px 26px 0 26px; }
.player .cover { border-radius: 18px; box-shadow: 0 28px 60px -24px alpha(black, 0.6); }
.player .pl-title { font-size: 30px; font-weight: 700; letter-spacing: -0.8px; }
.player .pl-artist { font-size: 17px; color: var(--o-muted); }
.player .pl-from { font-size: 12.5px; color: var(--o-faint); }
.player .pp { min-width: 64px; min-height: 64px; }
.player .pp image { -gtk-icon-size: 26px; }
.player .skip image { -gtk-icon-size: 22px; }
.lyrics, .lyrics > viewport { background: none; }
.lyrics undershoot { background: none; box-shadow: none; }
.ly { font-size: 30px; font-weight: 700; letter-spacing: -0.4px; color: alpha(var(--o-ink), 0.28);
      padding: 7px 4px; transition: color 300ms; }
.ly.past { color: alpha(var(--o-ink), 0.42); }
.ly.now { color: var(--o-ink); }
.ly.plain { font-size: 19px; font-weight: 500; color: var(--o-muted); padding: 3px 4px; }
button.lyline { padding: 0; background: none; box-shadow: none; border-radius: 10px; }
button.lyline:hover .ly { color: alpha(var(--o-ink), 0.7); }
.ly-note { font-size: 15px; color: var(--o-muted); }
.ly-ask { background: var(--o-tile); box-shadow: inset 0 0 0 1px var(--o-line); border-radius: 16px; padding: 18px 20px; }
"""


# ---------------- lyrics ----------------

def parse_lrc(text):
    """'[01:02.50] words' lines → [(ms, words)], in time order; a line may carry several times."""
    out = []
    for raw in (text or "").splitlines():
        stamps = re.findall(r"\[(\d+):(\d+(?:[.:]\d+)?)\]", raw)
        words = re.sub(r"\[[^\]]*\]", "", raw).strip()
        for m, s in stamps:
            out.append((int(m) * 60000 + round(float(s.replace(":", ".")) * 1000), words))
    return sorted(out, key=lambda x: x[0])


def line_at(lines, ms):
    """The line being sung at `ms`: the last one that has started, or -1 before the first."""
    lo, hi = 0, len(lines)
    while lo < hi:
        mid = (lo + hi) // 2
        if lines[mid][0] <= ms:
            lo = mid + 1
        else:
            hi = mid
    return lo - 1


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def lookup(artist, title, album, dur_ms):
    """{"synced": [(ms, words)], "plain": str, "instrumental": bool}, or None when the library doesn't have it.
    Raises OSError when it can't be reached (then nothing is cached and it is tried again next time)."""
    key = hashlib.sha1(f"{artist}\n{title}\n{round((dur_ms or 0) / 1000)}".encode()).hexdigest()
    path = os.path.join(CACHE, key + ".json")
    try:
        with open(path) as f:
            got = json.load(f)
        if got or time.time() - os.path.getmtime(path) < 86400:  # "not found" is asked again after a day
            return got and {**got, "synced": [tuple(x) for x in got["synced"]]}
    except (OSError, ValueError, KeyError):
        pass
    q = {"artist_name": artist, "track_name": title}
    hit = None
    if dur_ms:
        hit = _get(f"{API}/get?" + urllib.parse.urlencode({**q, "album_name": album or "", "duration": round(dur_ms / 1000)}))
    if not hit:  # the length or album differ a little: the closest search result instead
        found = _get(f"{API}/search?" + urllib.parse.urlencode(q)) or []
        found = [x for x in found if not dur_ms or abs((x.get("duration") or 0) - dur_ms / 1000) < 4] or found[:1]
        hit = next((x for x in found if x.get("syncedLyrics")), found[0] if found else None)
    got = hit and {"synced": parse_lrc(hit.get("syncedLyrics") or ""), "plain": hit.get("plainLyrics") or "",
                   "instrumental": bool(hit.get("instrumental"))}
    os.makedirs(CACHE, exist_ok=True)
    with open(path + ".tmp", "w") as f:
        json.dump(got, f)
    os.replace(path + ".tmp", path)
    return got


# ---------------- sound bars ----------------

def rounded(r, radius):
    rr = Gsk.RoundedRect()  # filled in place: what init_from_rect returns is not usable from Python
    rr.init_from_rect(r, radius)
    return rr


def stops(*pairs):
    """Gradient stops from (offset, colour) pairs."""
    out = []
    for offset, color in pairs:
        st = Gsk.ColorStop()
        st.offset, st.color = offset, color
        out.append(st)
    return out

def pattern(t):
    """Bands that rise and fall like music (louder lows, two slow waves crossing), for songs whose levels we
    can't hear."""
    return [max(0.04, (0.95 - i / BANDS * 0.6) * (0.35 + 0.65 * (0.5 + 0.5 * math.sin(t * 2.3 + i * 0.47))
                                                   * (0.5 + 0.5 * math.sin(t * 1.1 - i * 0.23 + math.sin(t * 0.7)))))
            for i in range(BANDS)]


class Cava:
    """This computer's sound as 32 bands, read from cava (if installed) while the player shows. Silence isn't
    passed on, so music on the phone keeps its pattern."""
    CONF = ("[general]\nbars = 32\nframerate = 30\nautosens = 1\n[output]\nmethod = raw\nraw_target = /dev/stdout\n"
            "data_format = ascii\nascii_max_range = 255\nbar_delimiter = 59\nframe_delimiter = 10\n")

    def __init__(self, feed):
        self.feed, self.proc = feed, None

    def start(self):
        if self.proc or not GLib.find_program_in_path("cava"):
            return
        conf = os.path.join(GLib.get_user_runtime_dir(), "orbit-link-cava.conf")
        with open(conf, "w") as f:
            f.write(self.CONF)
        try:
            self.proc = Gio.Subprocess.new(["cava", "-p", conf], Gio.SubprocessFlags.STDOUT_PIPE
                                           | Gio.SubprocessFlags.STDERR_SILENCE)
        except GLib.Error:
            return
        self.read(Gio.DataInputStream.new(self.proc.get_stdout_pipe()), self.proc)

    def read(self, data, proc):
        def got(src, res):
            try:
                line, _n = src.read_line_finish_utf8(res)
            except GLib.Error:
                line = None
            if line is None or proc is not self.proc:
                return
            bands = parse_cava(line)
            if any(bands):
                self.feed(bands)
            self.read(data, proc)
        data.read_line_async(GLib.PRIORITY_DEFAULT, None, got)

    def stop(self):
        if self.proc:
            self.proc.force_exit()
            self.proc = None


def parse_cava(line):
    return [int(x) for x in line.strip().strip(";").split(";") if x.isdigit()][:BANDS]


class Bars(Gtk.Widget):
    """Bars that follow the music, like cava: each band rises fast and falls slowly, with a cap that floats
    down after a peak. "wave" draws the same bands as a smooth mirrored shape."""

    def __init__(self):
        super().__init__(hexpand=True)
        self.want = [0.0] * BANDS
        self.now = [0.0] * BANDS  # one per bar drawn: the 32 bands spread over as many thin bars as fit
        self.caps = [0.0] * BANDS
        self.heard = 0.0
        self.playing = False  # with no levels coming in, a playing song still moves the bars (a pattern)
        self.t = 0.0
        self.style = "bars"
        self.colors = (Gdk.RGBA(), Gdk.RGBA())
        self.colors[0].parse("#ff5a1f")
        self.colors[1].parse("#ff9a5a")
        self.tick = 0

    def do_measure(self, orientation, _for_size):
        return (0, 0, -1, -1) if orientation == Gtk.Orientation.HORIZONTAL else (48, 120, -1, -1)  # low screens: lower bars

    def feed(self, bands):
        self.want = [max(0.0, min(1.0, b / 255)) for b in bands[:BANDS]] + [0.0] * (BANDS - len(bands[:BANDS]))
        self.heard = time.monotonic()
        self.wake()

    def play(self, on):
        self.playing = on
        self.wake()

    def wake(self):
        if not self.tick:
            self.tick = self.add_tick_callback(self.step)

    def step(self, *_):
        quiet = time.monotonic() - self.heard > 0.6  # no levels from this computer's sound: let the bars fall
        if quiet and self.playing:  # music on the phone: Android won't share its levels, so a calm moving pattern
            self.t += 1 / 60
            self.want = pattern(self.t)
            quiet = False
        n_bars = max(BANDS, self.get_width() // (7 if self.style == "wave" else 14))
        if len(self.now) != n_bars:
            self.now, self.caps = [0.0] * n_bars, [0.0] * n_bars
        moving = False
        for i in range(n_bars):
            f = i * (BANDS - 1) / max(1, n_bars - 1)  # between two bands: a straight line from one to the next
            lo = int(f)
            w = 0.0 if quiet else self.want[lo] + (self.want[min(lo + 1, BANDS - 1)] - self.want[lo]) * (f - lo)
            n = self.now[i]
            n += (w - n) * (0.55 if w > n else 0.14)
            self.now[i] = n
            self.caps[i] = max(n, self.caps[i] - 0.012)
            moving |= self.caps[i] > 0.004
        self.queue_draw()
        if not moving and quiet and not self.playing:
            self.tick = 0
            return False
        return True

    def do_snapshot(self, snap):
        w, h = self.get_width(), self.get_height()
        if w <= 0 or h <= 0:
            return
        top, bottom = self.colors
        if self.style == "wave":
            # mirrored around the middle: each band a rounded column, narrow gaps, centre line
            gap = 2
            bw = (w - gap * (len(self.now) - 1)) / len(self.now)
            for i, v in enumerate(self.now):
                bh = max(3.0, v * (h - 6))
                r = Graphene.Rect().init(i * (bw + gap), (h - bh) / 2, bw, bh)
                snap.push_rounded_clip(rounded(r, min(bw, bh) / 2))
                snap.append_linear_gradient(r, Graphene.Point().init(0, (h - bh) / 2), Graphene.Point().init(0, h / 2),
                                            stops((0, top), (1, bottom)))
                snap.pop()
            return
        gap = 4
        bw = (w - gap * (len(self.now) - 1)) / len(self.now)
        for i, v in enumerate(self.now):
            bh = max(2.0, v * (h - 10))
            x = i * (bw + gap)
            r = Graphene.Rect().init(x, h - bh, bw, bh)
            snap.push_rounded_clip(rounded(r, min(3.0, bw / 2)))
            snap.append_linear_gradient(r, Graphene.Point().init(0, h - bh), Graphene.Point().init(0, h),
                                        stops((0, top), (1, bottom)))
            snap.pop()
            cy = h - 6 - self.caps[i] * (h - 10)
            snap.append_color(top, Graphene.Rect().init(x, max(0, cy), bw, 3))


def stamp(path):
    """What tells one cover from the next: the service writes every song's cover to the same file."""
    try:
        s = os.stat(path)
    except (OSError, TypeError):
        return None
    return path, s.st_mtime_ns, s.st_size


def art_colors(path):
    """Two colours from the cover (its top and bottom halves), for the bars and the glow behind the page."""
    try:
        pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, 2, 2, False)
    except (GLib.Error, TypeError):
        return None
    px, rs, n = pb.get_pixels(), pb.get_rowstride(), pb.get_n_channels()
    out = []
    for y in (0, 1):
        r, g, b = ((px[y * rs + c] + px[y * rs + n + c]) / 2 for c in range(3))
        lo, hi = min(r, g, b), max(r, g, b)
        if hi - lo < 40:  # a grey cover: the app's own orange reads better than grey bars
            return None
        k = 255 / max(hi, 1)  # as bright as it goes, same hue
        c = Gdk.RGBA()
        c.red, c.green, c.blue, c.alpha = min(1, r * k / 255), min(1, g * k / 255), min(1, b * k / 255), 1
        out.append(c)
    return tuple(out)


class Glow(Gtk.Widget):
    """The cover's colour, softly behind the whole page."""

    def __init__(self):
        super().__init__(hexpand=True, vexpand=True, can_target=False)
        self.color = None

    def do_snapshot(self, snap):
        if not self.color:
            return
        w, h = self.get_width(), self.get_height()
        c = self.color.copy()
        c.alpha = 0.22
        clear = c.copy()
        clear.alpha = 0
        snap.append_radial_gradient(Graphene.Rect().init(0, 0, w, h), Graphene.Point().init(w * 0.22, h * 0.3),
                                    w * 0.6, h * 0.8, 0, 1, stops((0, c), (1, clear)))


# ---------------- the page ----------------

class Square(Gtk.Widget):
    """A square as big as there's room for, up to `most`: on a low screen the cover gives way, so the volume and the
    bars under it stay in the window."""

    def __init__(self, child, least, most):
        super().__init__()
        self.child, self.least, self.most = child, least, most
        child.set_parent(self)

    def do_measure(self, _orientation, _for_size):
        return self.least, self.most, -1, -1

    def do_size_allocate(self, w, h, _baseline):
        side = min(w, h, self.most)
        self.child.allocate(side, side, -1, None)

    def do_dispose(self):
        if self.child.get_parent():
            self.child.unparent()


class Player(Gtk.Overlay):
    """`act(name)` plays/pauses/skips, `seek(ms)` and `volume(0..100)` reach the phone, `cover(path, w, h)` makes
    a paintable, `settings` is the window's (saved by `save`)."""

    def __init__(self, act, seek, volume, cover, settings, save, icon_button):
        super().__init__()
        self.act, self.seek_to, self.set_volume, self.cover = act, seek, volume, cover
        self.settings, self.save, self.md, self.now_ms = settings, save, None, None
        self.lines, self.plain, self.song, self.cur, self.art = [], "", None, -2, None
        self.glow = Glow()
        self.set_child(self.glow)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, css_classes=["player"])
        body = Gtk.Box(spacing=48, vexpand=True, margin_top=10)

        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, valign=Gtk.Align.CENTER, width_request=360)
        self.pic = Gtk.Picture(css_classes=["cover"], content_fit=Gtk.ContentFit.COVER, overflow=Gtk.Overflow.HIDDEN,
                               can_shrink=True)
        left.append(Square(self.pic, 160, 340))
        self.title = Gtk.Label(xalign=0, css_classes=["pl-title"], ellipsize=3, margin_top=20, max_width_chars=22)
        self.artist = Gtk.Label(xalign=0, css_classes=["pl-artist"], ellipsize=3, max_width_chars=30)
        self.source = Gtk.Label(xalign=0, css_classes=["pl-from"], ellipsize=3, max_width_chars=30)
        for w in (self.title, self.artist, self.source):
            left.append(w)
        seek = Gtk.Box(spacing=10, margin_top=16)
        self.t0 = Gtk.Label(css_classes=["mono", "sub", "small"], width_chars=5, xalign=0)
        self.pos = Gtk.Scale(draw_value=False, hexpand=True, css_classes=["thin", "acc"])
        self.pos.set_range(0, 1)
        self.pos.connect("change-value", self.on_seek)
        self.t1 = Gtk.Label(css_classes=["mono", "sub", "small"], width_chars=5, xalign=1)
        for w in (self.t0, self.pos, self.t1):
            seek.append(w)
        left.append(seek)
        ctl = Gtk.Box(spacing=26, halign=Gtk.Align.CENTER, margin_top=8)
        self.btns = [icon_button("ph-skip-back-fill-symbolic", "Previous", lambda: act("Previous"), ("flat", "circular", "skip")),
                     icon_button("ph-play-fill-symbolic", "Play or pause", lambda: act("PlayPause"), ("pp",)),
                     icon_button("ph-skip-forward-fill-symbolic", "Next", lambda: act("Next"), ("flat", "circular", "skip"))]
        for b in self.btns:
            ctl.append(b)
        left.append(ctl)
        vol = Gtk.Box(spacing=10, margin_top=14)
        self.vol = live.Wave(lambda: self.vol.get_color(), 30)
        self.vol.set_range(0, 100)
        self.vol.connect("change-value", self.on_volume)
        vol.append(self.vol)
        vol.append(Gtk.Image(icon_name="ph-speaker-high-symbolic", css_classes=["sub"], valign=Gtk.Align.END,
                             margin_bottom=2))
        left.append(vol)
        body.append(left)

        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, hexpand=True)
        self.ly_stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, vexpand=True)
        self.ly_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_top=160, margin_bottom=260)
        self.ly_scroll = Gtk.ScrolledWindow(child=self.ly_box, css_classes=["lyrics"], vexpand=True,
                                            hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.ly_stack.add_named(self.ly_scroll, "lines")
        self.ly_note = Gtk.Label(css_classes=["ly-note"], wrap=True, valign=Gtk.Align.CENTER, halign=Gtk.Align.START)
        self.ly_stack.add_named(self.ly_note, "note")
        ask = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, css_classes=["ly-ask"], valign=Gtk.Align.CENTER,
                      halign=Gtk.Align.START, width_request=420)
        ask.append(Gtk.Label(label="Show the words as they're sung?", xalign=0, css_classes=["np-title"]))
        ask.append(Gtk.Label(label="Lyrics come from lrclib.net, a free lyrics library. To find them, the song's name, "
                                   "artist and length are sent there. Nothing else leaves this computer.",
                             xalign=0, wrap=True, css_classes=["sub"]))
        yes = Gtk.Button(label="Show lyrics", css_classes=["btn", "primary"], halign=Gtk.Align.START, margin_top=6)
        yes.connect("clicked", lambda *_: self.lyrics_on(True))
        ask.append(yes)
        self.ly_stack.add_named(ask, "ask")
        right.append(self.ly_stack)
        self.credit = Gtk.Label(label="Lyrics from LRCLIB", xalign=0, css_classes=["faint", "small"], visible=False)
        right.append(self.credit)
        body.append(right)
        page.append(body)

        foot = Gtk.Box(spacing=12, margin_bottom=18)
        self.bars = Bars()
        self.cava = Cava(self.bars.feed)
        foot.append(self.bars)
        self.style_btn = Gtk.Button(css_classes=["chip"], tooltip_text="Bars or wave. They follow the sound itself when music plays on "
                                                                     "this computer and cava is installed")
        self.style_btn.connect("clicked", lambda *_: self.restyle())
        self.ly_btn = Gtk.ToggleButton(label="Lyrics", css_classes=["chip"], active=bool(settings.get("lyrics")))
        self.ly_btn.connect("toggled", lambda b: self.lyrics_on(b.get_active()))
        self.actions = [self.ly_btn, self.style_btn]  # shown in the page's top bar
        page.append(foot)
        self.add_overlay(page)
        self.bars.style = settings.get("bars", "bars")
        self.style_btn.set_label("Wave" if self.bars.style == "wave" else "Bars")

        self.connect("map", lambda *_: self.shown(True))
        self.connect("unmap", lambda *_: self.shown(False))
        self.ticker = 0

    # this computer's sound is listened to only while someone looks
    def shown(self, on):
        if on:
            self.cava.start()
            self.ticker = self.add_tick_callback(self.follow)
        else:
            if self.ticker:
                self.remove_tick_callback(self.ticker)
            self.ticker = 0
            self.cava.stop()

    def restyle(self):
        self.bars.style = "wave" if self.bars.style == "bars" else "bars"
        self.style_btn.set_label("Wave" if self.bars.style == "wave" else "Bars")
        self.settings["bars"] = self.bars.style
        self.save()
        self.bars.queue_draw()

    def lyrics_on(self, on):
        self.settings["lyrics"] = on
        self.save()
        if self.ly_btn.get_active() != on:
            self.ly_btn.set_active(on)
        self.song = None
        self.update(self.md, self.now_ms)

    def feed(self, bands):
        self.bars.feed(bands)

    def update(self, md, now_ms):
        """md: the phone's media (title, artist, album, playing, pos, dur, seek, vol, app, art: a file path);
        now_ms(md): where the track is at this moment."""
        self.md, self.now_ms = md, now_ms
        has = bool(md and (md.get("title") or md.get("app")))
        self.title.set_label((md.get("title") or "Unknown") if has else "Nothing playing")
        self.artist.set_label(" · ".join(x for x in (md.get("artist"), md.get("album")) if x) if has else
                              "Play something on the phone and it shows here")
        self.source.set_label(f"{md.get('app')} on the phone" if has and md.get("app") else "")
        self.btns[1].set_icon_name("ph-pause-fill-symbolic" if has and md.get("playing") else "ph-play-fill-symbolic")
        self.bars.play(bool(has and md.get("playing")))
        for b in self.btns:
            b.set_sensitive(has)
        art = md.get("art") if has else None
        if stamp(art) != self.art:
            self.art = stamp(art)
            self.pic.set_paintable(self.cover(art, 340, 340) if art else None)
            colors = art_colors(art) if art else None
            self.glow.color = colors[0] if colors else None
            self.glow.queue_draw()
            if colors:
                self.bars.colors = colors
            else:
                self.bars.colors[0].parse("#ff5a1f")
                self.bars.colors[1].parse("#ff9a5a")
        dur = md.get("dur", 0) if has else 0
        self.pos.set_range(0, max(dur, 1))
        self.pos.set_sensitive(has and bool(md.get("seek")) and dur > 0)
        if has and md.get("vol") is not None and time.monotonic() - getattr(self, "voled", 0) > 1.5:
            self.vol.set_value(md.get("vol", 0))
        song = (md.get("artist", ""), md.get("title", ""), md.get("album", ""), dur) if has else None
        if not self.settings.get("lyrics"):
            self.ly_stack.set_visible_child_name("ask" if has else "note")
            if not has:
                self.ly_note.set_label("")
        elif song != self.song:
            self.song = song
            self.show_lines([], "")
            if not song or not song[1]:
                self.note("")
            else:
                self.note("Looking for the words…")
                threading.Thread(target=self.find, args=(song,), daemon=True).start()
        self.follow()

    def find(self, song):
        try:
            got = lookup(song[0], song[1], song[2], song[3])
            err = None
        except (OSError, ValueError) as e:
            got, err = None, e
        GLib.idle_add(self.found, song, got, err)

    def found(self, song, got, err):
        if song != self.song:
            return False  # the next song started meanwhile
        if err:
            self.note("Couldn't reach the lyrics library. They'll be looked up again on the next song.")
        elif not got:
            self.note("No lyrics found for this song.")
        elif got["instrumental"]:
            self.note("Instrumental: no words to show.")
        else:
            self.show_lines(got["synced"], got["plain"])
        return False

    def note(self, text):
        self.credit.set_visible(False)
        self.ly_note.set_label(text)
        self.ly_stack.set_visible_child_name("note")

    def show_lines(self, lines, plain):
        self.lines, self.plain, self.cur = lines, plain, -2
        self.credit.set_visible(bool(lines or plain))
        while (c := self.ly_box.get_first_child()):
            self.ly_box.remove(c)
        if lines:
            for ms, words in lines:
                b = Gtk.Button(css_classes=["lyline"], halign=Gtk.Align.START)
                b.set_child(Gtk.Label(label=words or "♪", xalign=0, wrap=True, wrap_mode=2, css_classes=["ly"], max_width_chars=38))
                b.connect("clicked", lambda _b, t=ms: self.md and self.md.get("seek") and self.seek_to(t))
                self.ly_box.append(b)
            self.ly_stack.set_visible_child_name("lines")
        elif plain:
            for words in plain.splitlines():
                self.ly_box.append(Gtk.Label(label=words or " ", xalign=0, wrap=True, wrap_mode=2, css_classes=["ly", "plain"]))
            self.ly_stack.set_visible_child_name("lines")
            self.ly_scroll.get_vadjustment().set_value(0)

    def follow(self, *_):
        """Every frame while shown: the clock, the seek bar, and the line being sung (kept a little above the middle)."""
        md = self.md
        if not md or not self.now_ms:
            return True
        ms = self.now_ms(md)
        fmt = lambda t: f"{int(t // 60000)}:{int(t // 1000 % 60):02d}"  # noqa: E731
        dur = md.get("dur", 0)
        self.t0.set_label(fmt(ms) if dur else "")
        self.t1.set_label(fmt(dur) if dur else "")
        if time.monotonic() - getattr(self, "seeked", 0) > 1.5:
            self.pos.set_value(ms)
        if self.lines:
            i = line_at(self.lines, ms + 250)  # a quarter second early reads as on time
            if i != self.cur:
                self.cur = i
                for n, b in enumerate(self.btn_lines()):
                    lab = b.get_child()
                    lab.set_css_classes(["ly"] + (["now"] if n == i else ["past"] if n < i else []))
                self.scroll_to(i)
        return True

    def btn_lines(self):
        c = self.ly_box.get_first_child()
        while c:
            yield c
            c = c.get_next_sibling()

    def scroll_to(self, i):
        if i < 0:
            target = 0.0
        else:
            row = next((b for n, b in enumerate(self.btn_lines()) if n == i), None)
            if not row:
                return
            ok, pt = row.compute_point(self.ly_box, Graphene.Point().init(0, 0))
            if not ok:
                return
            target = pt.y - self.ly_scroll.get_height() * 0.38
        adj = self.ly_scroll.get_vadjustment()
        target = max(0.0, min(target, adj.get_upper() - adj.get_page_size()))
        start, t0 = adj.get_value(), time.monotonic()

        def glide(*_):  # eased, a third of a second
            k = min(1.0, (time.monotonic() - t0) / 0.35)
            adj.set_value(start + (target - start) * (1 - (1 - k) ** 3))
            return k < 1.0
        if getattr(self, "glider", 0):
            self.ly_scroll.remove_tick_callback(self.glider)
        self.glider = self.ly_scroll.add_tick_callback(glide)

    def on_volume(self, _s, _t, value):
        self.voled = time.monotonic()
        self.set_volume(int(max(0, min(100, value))))
        return False

    def on_seek(self, _s, _t, value):
        md = self.md
        if not md or not md.get("seek"):
            return True
        self.seeked = time.monotonic()
        self.seek_to(int(max(0, min(value, md.get("dur", 0)))))
        return False


def selftest():
    lines = parse_lrc("[ar:x]\n[00:01.00]one\n[00:03.50][00:10.00]two\n[01:02.25] three \n")
    assert lines == [(1000, "one"), (3500, "two"), (10000, "two"), (62250, "three")], lines
    assert [line_at(lines, t) for t in (0, 1000, 3499, 3500, 99999)] == [-1, 0, 0, 1, 3]
    assert line_at([], 5) == -1
    import tempfile
    with tempfile.NamedTemporaryFile() as f:  # a new cover in the old file is a new cover
        first = stamp(f.name)
        f.write(b"next")
        f.flush()
        assert first and stamp(f.name) != first
    assert stamp("") is None and stamp(None) is None
    assert parse_cava("0;12;255;\n") == [0, 12, 255] and parse_cava("") == []
    assert all(0.04 <= v <= 1 for t in (0, 1.7, 99) for v in pattern(t)) and len(pattern(0)) == BANDS
    print("player selftest ok")


if __name__ == "__main__" and sys.argv[1:] == ["--selftest"]:
    selftest()
