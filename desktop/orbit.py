#!/usr/bin/env python3
"""Orbit: your Android phone and your Linux laptop, as one. The desktop window.

orbitd (the background service) = the encrypted link to the Orbit phone app: status, notifications, SMS, calls,
media, files, clipboard, notes, gallery. This window talks to it over a unix socket.
scrcpy (adb wireless debugging) = mirroring, single apps in their own window, phone webcam.
Idle cost is ~0: the window reacts to orbitd's events; timers run only while their page shows."""
import glob
import math
import html
import base64
import json
import os
import io
import re
import secrets
import subprocess
import sys
import threading
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Adw, Gdk, GdkPixbuf, Gio, GLib, GObject, Graphene, Gsk, Gtk, Pango  # noqa: E402

APP_ID = "io.github.sbferdous.OrbitLink"
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)  # the app's other files live next to this one (python -I leaves the script's folder out)
import place  # noqa: E402
from place import CONF_DIR, SOCK, WIN  # noqa: E402
ICONS = os.path.join(place.RUN_DIR, "icons")
CONF = os.path.join(CONF_DIR, "settings.json")
WALLPAPER = os.path.join(CONF_DIR, "wallpaper")
DOWNLOADS = os.path.join(GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD) or os.path.expanduser("~/Downloads"),
                         "Orbit")  # where orbitd saves what the phone sends (downloads_dir there)
DEVICES = os.path.join(CONF_DIR, "devices.json")
PAIRING = os.path.join(CONF_DIR, "pairing.json")
import guide  # noqa: E402
import orbitmenu  # noqa: E402
import phones  # noqa: E402
import camera  # noqa: E402
import details  # noqa: E402
import hover  # noqa: E402
import live  # noqa: E402
import morph  # noqa: E402
import gallery  # noqa: E402
import notepad  # noqa: E402
import player  # noqa: E402
import system  # noqa: E402
system.use_local_tools()  # a scrcpy/adb the setup guide downloaded wins over an old system one
ORBITD = os.path.join(HERE, "orbitd.py")
ASSETS = os.path.join(HERE, "..", "assets")
LOGO = os.path.join(ASSETS, "io.github.sbferdous.OrbitLink.svg")
DEFAULTS = {"mode": "system", "hotspot": "", "hotspot_ask": True, "bat_hi": False, "bat_lo": False, "quality": 1, "fps": 1, "screen_off": False, "audio": True, "cam_facing": 0, "cam_size": 0, "cam_rot": 0, "cam_mirror": False, "cam_zoom": 0, "wash": "music", "adb_tcp": False, "mirror_adb": False}
QUALITY = [("Data saver", 1024), ("Balanced", 1600), ("Full resolution", 0)]
FPS = [30, 60, 120]
CAM_SIZE = [("720p", 1280), ("1080p", 1920)]
CAM_ROT = ["0", "90", "180", "270"]
CAM_ZOOM = [("1×", 1), ("1.5×", 1.5), ("2×", 2)]


# ---------------- pure helpers (covered by --selftest) ----------------
def plain(text):
    """Notification/SMS text may carry light HTML (<b>, <br/>); show it as plain text."""
    text = re.sub(r"<br\s*/?>", " ", text or "")
    return " ".join(html.unescape(re.sub(r"<[^>]+>", "", text)).split())


def adb_serial(devices_out, ip):
    """The adb serial to use: the one on the phone's IP, else the only connected device."""
    ready = [l.split("\t")[0] for l in devices_out.splitlines() if l.endswith("\tdevice")]
    for s in ready:
        if ip and s.startswith(ip + ":"):
            return s
    return ready[0] if len(ready) == 1 else None


def mdns_connect_addr(mdns_out, ip):
    for host, port in re.findall(r"_adb-tls-connect\._tcp\.?\s+([\d.]+):(\d+)", mdns_out):
        if ip is None or host == ip:
            return f"{host}:{port}"
    return None


def parse_apps(out):
    """scrcpy --list-apps lines: ' * System App   com.pkg' / ' - User App   com.pkg'."""
    apps = []
    for line in out.splitlines():
        m = re.match(r"^\s*([*-]) (.+?)\s{2,}([\w.]+)\s*$", line)
        if m:
            apps.append({"name": m.group(2).strip(), "pkg": m.group(3), "system": m.group(1) == "*"})
    return sorted(apps, key=lambda a: (a["system"], a["name"].lower()))


def battery_icon(pct, charging=False):
    if charging:
        return "ph-battery-charging-symbolic"
    if pct < 0:
        return "ph-battery-empty-symbolic"
    return f"ph-battery-{'full' if pct >= 90 else 'high' if pct >= 60 else 'medium' if pct >= 30 else 'low' if pct >= 10 else 'empty'}-symbolic"


def signal_icon(strength):
    """KDE Connect reports 0..4 bars, -1 when there's no cellular network."""
    if strength < 0:
        return "ph-cell-signal-x-symbolic"
    return f"ph-cell-signal-{['none', 'low', 'medium', 'high', 'full'][min(strength, 4)]}-symbolic"


def sms_dict(m, thread, addr):
    """An SMS as the phone sends it -> the dict the Messages page renders."""
    return {"body": m.get("body") or m.get("snippet") or "", "addr": addr, "date": int(m.get("date") or 0),
            "out": bool(m.get("out")), "read": not m.get("unread"), "thread": thread,
            "uid": f"{m.get('date')}:{hash(m.get('body') or m.get('snippet'))}"}


def tidy_name(name):
    """Android reports maker + model, which often repeats the maker: 'Samsung samsung Galaxy S24'."""
    w = str(name or "").split()
    return " ".join(w[:1] + w[2:] if len(w) > 1 and w[0].lower() == w[1].lower() else w)


def when(ms):
    d = GLib.DateTime.new_from_unix_local(ms // 1000)
    now = GLib.DateTime.new_now_local()
    if d.get_ymd() == now.get_ymd():
        return d.format("%H:%M")
    return d.format("%d %b" if d.get_year() == now.get_year() else "%d %b %Y")


def pairing_uri(info, code, join=""):
    """The QR's text. `join`: the service's core pairing link, for a phone that can't reach this computer directly."""
    from urllib.parse import urlencode
    return "orbit://pair?" + urlencode({"h": info["host"], "p": info["port"], "f": info["fp"], "c": code,
                                         "n": info["name"], **({"j": join} if join else {})})


def new_code():
    return "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(6))


def selftest():
    icons = os.path.join(ASSETS, "icons", "hicolor", "scalable", "actions")
    for name in [battery_icon(p, c) for p in (-1, 5, 20, 45, 70, 95) for c in (False, True)] + \
            [signal_icon(v) for v in range(-1, 6)] + re.findall(r'"(ph-[a-z-]+-symbolic)"', open(__file__).read() + open(os.path.join(HERE, "guide.py")).read()):
        assert os.path.exists(os.path.join(icons, name + ".svg")), name
    assert battery_icon(95) == "ph-battery-full-symbolic" and signal_icon(-1) == "ph-cell-signal-x-symbolic"
    assert plain("<b>~Sam</b><br/>hi &amp; bye") == "~Sam hi & bye"
    devs = "List of devices attached\n192.168.0.103:4111\tdevice\nemulator-5554\toffline\n"
    assert adb_serial(devs, "192.168.0.103") == "192.168.0.103:4111"
    assert adb_serial("List of devices attached\nZY22\tdevice\n", "10.0.0.2") == "ZY22"
    assert adb_serial("List of devices attached\n", None) is None
    mdns = "adb-ZY22-abc\t_adb-tls-connect._tcp\t192.168.0.103:37123\n"
    assert mdns_connect_addr(mdns, "192.168.0.103") == "192.168.0.103:37123"
    assert mdns_connect_addr(mdns, "10.0.0.9") is None
    apps = parse_apps("[server] INFO: List of apps:\n * Settings      com.android.settings\n"
                      " - WhatsApp      com.whatsapp\n - YT Music   com.google.android.apps.youtube.music\n")
    assert [a["pkg"] for a in apps] == ["com.whatsapp", "com.google.android.apps.youtube.music", "com.android.settings"]
    m = sms_dict({"snippet": "hi", "date": 1796647157934, "out": True, "unread": 0}, 7, "CITYBANK")
    assert m["addr"] == "CITYBANK" and m["out"] and m["thread"] == 7 and m["read"] and m["body"] == "hi"
    assert set(LOOK["dark"]) == set(LOOK["light"]) and "--o-acc" in style_css(True)
    for f in (LOOK["sans"], LOOK["mono"]):
        assert glob.glob(os.path.join(ASSETS, "fonts", f.lower().replace(" ", "_") + "*.ttf")), f
    assert human_rate(2_400_000) == "2.4 MB/s" and human_rate(180_000) == "180 KB/s" and human_rate(12) == "12 B/s"
    assert desk_side((100, 50, 80, 45), (20, 55)) == "left" and desk_side((100, 50, 80, 45), (190, 40)) == "right"
    assert desk_side((100, 50, 80, 45), (105, 110)) == "bottom" and desk_side((100, 50, 80, 45), (95, 0)) == "top"
    assert tidy_name("Samsung samsung Galaxy S24") == "Samsung Galaxy S24"
    assert tidy_name("Pixel 8") == "Pixel 8" and tidy_name("") == ""
    u = pairing_uri({"host": "192.168.0.106", "port": 47391, "fp": "ab" * 32, "name": "fedora"}, "K7P2QX")
    assert u.startswith("orbit://pair?h=192.168.0.106&p=47391&f=abab") and "c=K7P2QX" in u
    assert len(new_code()) == 6 and not set(new_code()) & set("IO01")
    print("selftest ok")


# ---------------- small infrastructure ----------------
def run(argv, done=None):
    """Run argv without blocking the UI; done(ok, output). Returns the Gio.Subprocess or None."""
    try:
        p = Gio.Subprocess.new(argv, Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_MERGE)  # GLib hides consoles on Windows itself
    except GLib.Error as e:
        if done:
            done(False, e.message)
        return None

    def finish(proc, res):
        try:
            _, out, _ = proc.communicate_utf8_finish(res)
        except GLib.Error as e:
            out = e.message
        if done:
            done(proc.get_successful(), out or "")

    p.communicate_utf8_async(None, None, finish)
    return p


def in_thread(fn, done):
    """fn() off the UI thread (it starts a program and waits for it); done(its result) back on it."""
    def work():
        got = fn()
        GLib.idle_add(lambda: done(got) and False)
    threading.Thread(target=work, daemon=True).start()


def last_error(out):
    errs = [l.split("ERROR:", 1)[-1].strip() for l in out.splitlines() if "ERROR" in l]
    return errs[-1] if errs else (out.strip().splitlines() or ["failed"])[-1]


def load_settings():
    try:
        with open(CONF) as f:
            return {**DEFAULTS, **json.load(f)}
    except (OSError, ValueError):
        return dict(DEFAULTS)


def save_settings(s):
    os.makedirs(os.path.dirname(CONF), exist_ok=True)
    tmp = CONF + ".tmp"
    with open(tmp, "w") as f:
        json.dump(s, f, indent=1)
    os.replace(tmp, CONF)


class Link:
    """The window's line to orbitd: newline JSON over a private unix socket. Reconnects by itself."""

    def __init__(self, on_event):
        self.on_event, self.conn, self.inp, self.out, self.ids, self.cbs = on_event, None, None, None, 0, {}
        self.connect()

    def connect(self):
        place.connect(self._connected, SOCK)

    def _connected(self, conn):
        self.conn = conn
        if not conn:
            self.on_event({"t": "daemon", "up": False})
            GLib.timeout_add_seconds(3, lambda: self.connect() or False)
            return
        self.inp = Gio.DataInputStream.new(self.conn.get_input_stream())
        self.out = self.conn.get_output_stream()
        self.on_event({"t": "daemon", "up": True})
        self._read()

    def _read(self):
        self.inp.read_line_async(GLib.PRIORITY_DEFAULT, None, self._line)

    def _line(self, stream, res):
        try:
            line, _n = stream.read_line_finish_utf8(res)
        except GLib.Error:
            line = None
        if line is None:  # orbitd went away
            self.conn = None
            for cb in self.cbs.values():
                cb({"ok": False, "msg": "Orbit Link's background service stopped"})
            self.cbs.clear()
            self.on_event({"t": "daemon", "up": False})
            GLib.timeout_add_seconds(3, lambda: self.connect() or False)
            return
        try:
            m = json.loads(line)
        except ValueError:
            m = {}
        cb = self.cbs.pop(m.get("id"), None) if m.get("id") else None
        (cb or self.on_event)(m)
        self._read()

    def request(self, msg, cb=None):
        if not self.conn:
            if cb:
                cb({"ok": False, "msg": place.OFF})
            return
        assert "id" not in msg, "a request's id is its own number: name yours something else"
        self.ids += 1
        if cb:
            self.cbs[self.ids] = cb
        try:
            self.out.write_all((json.dumps({**msg, "id": self.ids}) + "\n").encode(), None)
        except GLib.Error:
            self.cbs.pop(self.ids, None)
            if cb:
                cb({"ok": False, "msg": "Lost the background service"})


# One look (Graphite), in light and dark. Light is warm grey, never pure white: it sits beside dark apps.
LOOK = {"sans": "Manrope", "mono": "JetBrains Mono", "r": 16,
        "dark": dict(bg="#111214", tile="#1a1b1e", tile2="#1b1c1f", raise_="#222428", line="#222428",
                     line2="#2a2c30", ink="#ececec", muted="#8d9096", faint="#6c6f75", acc="#ff5a1f",
                     on="#111111", acc_ink="#ff7a45", ok="#4ade80", bad="#ff5a5a", warn="#fbbf24"),
        "light": dict(bg="#e4e3df", tile="#eeede9", tile2="#ecebe7", raise_="#dcdbd6", line="#d4d3ce",
                      line2="#c8c7c1", ink="#1c1c1b", muted="#5f6064", faint="#86878b", acc="#ff5a1f",
                      on="#111111", acc_ink="#c8410c", ok="#15803d", bad="#d92d20", warn="#b45309")}
MODES = ["system", "light", "dark"]
WASHES = ["music", "wallpaper", "plain"]


def style_css(dark):
    s, t = LOOK, LOOK["dark" if dark else "light"]
    return f"""
:root {{
  --o-bg: {t['bg']}; --o-tile: {t['tile']}; --o-tile2: {t['tile2']}; --o-raise: {t['raise_']};
  --o-line: {t['line']}; --o-line2: {t['line2']}; --o-ink: {t['ink']}; --o-muted: {t['muted']};
  --o-faint: {t['faint']}; --o-acc: {t['acc']}; --o-on: {t['on']}; --o-acc-ink: {t['acc_ink']};
  --o-ok: {t['ok']}; --o-bad: {t['bad']}; --o-warn: {t['warn']};
  --accent-bg-color: {t['acc']}; --accent-fg-color: {t['on']}; --accent-color: {t['acc_ink']};
  --window-bg-color: {t['bg']}; --window-fg-color: {t['ink']}; --view-bg-color: {t['bg']}; --view-fg-color: {t['ink']};
  --headerbar-bg-color: {t['bg']}; --headerbar-fg-color: {t['ink']}; --headerbar-shade-color: transparent;
  --card-bg-color: {t['tile']}; --card-fg-color: {t['ink']}; --dialog-bg-color: {t['tile']};
  --dialog-fg-color: {t['ink']}; --popover-bg-color: {t['tile']}; --popover-fg-color: {t['ink']};
  --sidebar-bg-color: {t['bg']}; --success-color: {t['ok']}; --warning-color: {t['warn']}; --error-color: {t['bad']};
  --destructive-bg-color: {t['bad']};
}}
window, dialog, popover {{ font-family: "{s['sans']}", "Noto Sans Bengali", "Nirmala UI", sans-serif; }}
.mono, .numeric, .big, .lbig, .when, .count, .keycap {{ font-family: "{s['mono']}", monospace; }}
list.boxed-list, .card {{ border-radius: {s['r'] - 4}px; }}
"""


CSS = """
/* shell: one bar of tabs across the top */
headerbar.top { background: none; box-shadow: none; padding: 0 16px; min-height: 60px; }
.brand { font-weight: 700; font-size: 17px; }
.tab { background: none; box-shadow: none; color: var(--o-muted); font-weight: 500; min-height: 0;
       border-radius: 8px; padding: 7px 13px; transition: background 120ms, color 120ms; }
.tab:hover { color: var(--o-ink); }
.tab:checked { color: var(--o-ink); background: none; }
.tab:checked image { color: var(--o-acc-ink); }
.dock { padding: 0; }
.count { font-size: 11px; font-weight: 500; color: var(--o-on); background: var(--o-acc); border-radius: 99px; padding: 0 6px; }
.linkpill { padding: 0 6px; font-size: 12.5px; color: var(--o-muted); }
.live-dot { min-width: 7px; min-height: 7px; border-radius: 99px; background: var(--o-ok);
            box-shadow: 0 0 0 3px alpha(var(--o-ok), 0.15); }
.live-dot.off { background: var(--o-bad); box-shadow: 0 0 0 3px alpha(var(--o-bad), 0.15); }
button.caffeine { border-radius: 99px; padding: 5px 14px; background: none; color: var(--o-muted); font-weight: 600;
                  box-shadow: inset 0 0 0 1px var(--o-line2); min-height: 0; transition: all 160ms; }
button.caffeine:hover { color: var(--o-ink); box-shadow: inset 0 0 0 1px var(--o-muted); }
button.caffeine:checked { color: var(--o-acc-ink); background: alpha(var(--o-acc), 0.10);
                          box-shadow: inset 0 0 0 2px var(--o-acc); }
popover.caf-pop > contents { padding: 14px; border-radius: 16px; }
.acc-ink { color: var(--o-acc-ink); }
.faint { color: var(--o-faint); }
banner > revealer > widget { background: var(--o-tile); color: var(--o-muted); border-bottom: 1px solid var(--o-line); }

/* cards */
.pcard { background: alpha(var(--o-tile), 0.72); box-shadow: inset 0 0 0 1px alpha(var(--o-ink), 0.09); padding: 16px 18px; border-radius: 16px; }
.tile-head { color: var(--o-muted); font-size: 13px; font-weight: 500; }
.pcard.tap { transition: box-shadow 160ms, background 160ms; }
.pcard.tap:hover { background: var(--o-tile2); box-shadow: inset 0 0 0 1px var(--o-line2), 0 10px 24px -16px alpha(black, 0.5); }
.tile-head button.go { min-height: 24px; min-width: 24px; padding: 0; }
.sub { color: var(--o-muted); }
.small { font-size: 12.5px; }
.big { font-size: 46px; font-weight: 500; letter-spacing: -2px; }
.unit { font-size: 16px; color: var(--o-muted); }
.btn { min-height: 38px; padding: 0 14px; border-radius: 11px; background: var(--o-raise); box-shadow: none; font-weight: 500;
       transition: background 140ms; }
.btn:hover { background: alpha(var(--o-acc), 0.14); }
.btn.primary { background: var(--o-acc); color: var(--o-on); }
.btn.wide { box-shadow: inset 0 0 0 1px var(--o-line2); }
.spark-bar { background: var(--o-line2); border-radius: 2px; }
.spark-bar.now { background: var(--o-acc); }
.np-title { font-size: 17px; font-weight: 700; }
.pp { background: var(--o-ink); color: var(--o-bg); border-radius: 99px; min-width: 50px; min-height: 50px; padding: 0; }
.pp image { -gtk-icon-size: 20px; }
.artbox { border-radius: 12px; background: var(--o-raise); }
.who { font-weight: 600; }
.what { color: var(--o-muted); }
.when { color: var(--o-faint); font-size: 12px; }
.empty { color: var(--o-faint); }
.colhead { font-size: 12.5px; font-weight: 600; color: var(--o-muted); }
.colhead separator { background: var(--o-line2); min-height: 1px; }
.stage { background: none; }
.toolbar-clear, .toolbar-clear > * { background: none; box-shadow: none; }
window.washed stack, window.washed navigation-split-view, window.washed .sidebar-pane, window.washed .content-pane,
window.washed preferencespage, window.washed list.navigation-sidebar, window.washed list.navlist { background: none; }
.short .colhead { margin-bottom: 0; }
.ncard { background: var(--o-tile); box-shadow: inset 0 0 0 1px var(--o-line); padding: 13px 15px; border-radius: 16px; }
entry.reply { min-height: 30px; border-radius: 8px; font-size: 12.5px; background: var(--o-bg);
              box-shadow: inset 0 0 0 1px var(--o-line2); }
.chip { font-size: 12.5px; padding: 4px 11px; min-height: 0; min-width: 0; border-radius: 8px; background: var(--o-raise);
        box-shadow: none; font-weight: 500; transition: all 140ms; }
.chip:hover { background: alpha(var(--o-acc), 0.14); }
.chip:checked { background: var(--o-acc); color: var(--o-on); }
.chip image { -gtk-icon-size: 13px; }
.seg { background: alpha(var(--o-bg), 0.5); border-radius: 12px; padding: 3px; }
.segb { background: none; box-shadow: none; border-radius: 8px; min-height: 30px; padding: 0 5px; font-weight: 500;
        color: var(--o-muted); transition: all 140ms; }
.segb:hover { color: var(--o-ink); }
.segb:checked { background: none; color: var(--o-ink); box-shadow: none; }
.segb:checked image { color: var(--o-acc-ink); }
progressbar.meter trough { min-height: 5px; border-radius: 3px; background: var(--o-line2); }
progressbar.meter progress { min-height: 5px; border-radius: 3px; background: var(--o-ink); }
.center-name { font-size: 21px; font-weight: 600; letter-spacing: -0.4px; }
/* the round action buttons under the phone: each one lifts and lights up under the pointer */
.sq { min-width: 48px; min-height: 48px; border-radius: 15px; padding: 0; background: var(--o-raise);
      box-shadow: inset 0 0 0 1px var(--o-line2); transition: all 180ms cubic-bezier(0.2, 0.9, 0.3, 1.3); }
.sq image { -gtk-icon-size: 20px; transition: -gtk-icon-transform 180ms cubic-bezier(0.2, 0.9, 0.3, 1.5); }
.sq:hover { background: alpha(var(--o-acc), 0.16); color: var(--o-acc-ink);
            box-shadow: inset 0 0 0 2px var(--o-acc), 0 8px 18px -8px alpha(var(--o-acc), 0.7); }
.sq:hover image { -gtk-icon-transform: scale(1.22) translateY(-1px); }
.sq:active image { -gtk-icon-transform: scale(0.92); }
.sq.primary { background: var(--o-acc); color: var(--o-on); box-shadow: none; }
.sq.primary:hover { box-shadow: 0 8px 20px -6px alpha(var(--o-acc), 0.8); color: var(--o-on); }
.sq.small-sq { min-width: 38px; min-height: 38px; border-radius: 11px; }
.sq.small-sq:checked { background: var(--o-acc); color: var(--o-on); box-shadow: none; }
.lbig { font-size: 28px; font-weight: 500; letter-spacing: -1px; }
scale.thin trough { min-height: 5px; border-radius: 3px; background: var(--o-line2); }
scale.thin highlight { background: var(--o-ink); border-radius: 3px; }
scale.thin.acc highlight { background: var(--o-acc); }
scale.thin slider { min-width: 14px; min-height: 14px; margin: -5px; background: var(--o-ink); box-shadow: none; }
switch:checked { background: var(--o-acc); }
switch:checked slider { background: var(--o-on); }
.desk { background: var(--o-bg); border-radius: 12px; box-shadow: inset 0 0 0 1px var(--o-line); }
.sq:checked { background: var(--o-acc); color: var(--o-on); box-shadow: none; }
.board-tools { background: var(--o-tile); border-radius: 14px; padding: 5px;
  box-shadow: inset 0 0 0 1px var(--o-line), 0 10px 30px rgba(0,0,0,.35); }
.board-tools separator { margin: 4px 4px; }
.swatch { padding: 0 3px; }
.swatch radio { min-width: 18px; min-height: 18px; border-radius: 9px; -gtk-icon-source: none; border: none;
  box-shadow: none; margin: 0; }
.swatch:checked radio { box-shadow: 0 0 0 2px var(--o-tile), 0 0 0 3.5px var(--o-ink); }
.swececec radio { background: var(--o-ink); } .swff7a45 radio { background: #ff7a45; }
.sw4ade80 radio { background: #4ade80; } .sw5b9dff radio { background: #5b9dff; } .swffd34d radio { background: #ffd34d; }
.sqlab { font-size: 11.5px; color: var(--o-muted); }
/* hover cards (hover.py): lifted while open */
.hover-card { transition: background 220ms, box-shadow 260ms; }
.hover-card.up { background: var(--o-tile2);
                 box-shadow: inset 0 0 0 1px var(--o-line2), 0 28px 56px -22px alpha(black, 0.65); }
.minitile { background: alpha(var(--o-bg), 0.55); border-radius: 11px; padding: 9px 11px;
            box-shadow: inset 0 0 0 1px var(--o-line); }
.pcard.media { padding: 0; }
.short .pcard { padding: 10px 14px; }
.short .pcard.media { padding: 0; }
.minitile.pickup { padding: 10px 8px 10px 12px; }
.lyric { font-size: 14px; font-weight: 600; color: var(--o-faint); }
.lyric.now { font-size: 20px; font-weight: 700; letter-spacing: -0.4px; color: var(--o-ink); }
.lyric.next { color: var(--o-muted); }
.keycap { font-size: 10.5px; padding: 1px 6px; border-radius: 5px; color: var(--o-muted);
          box-shadow: inset 0 0 0 1px var(--o-line2), inset 0 -2px 0 var(--o-line2); }

/* the phone, drawn at typical 20:9 proportions */
.phone { border-radius: 36px; background: #0b0c0d; padding: 5px;
         box-shadow: 0 0 0 1.5px #3a3d42, 0 24px 40px -18px alpha(black, 0.55); }
.phone .screen { border-radius: 31px; background: #000; }
.phone .cut { background: #000; }
.phone .cut.island, .phone .cut.hole, .phone .cut.hole-left { border-radius: 99px; }
.phone .cut.notch { border-radius: 0 0 16px 16px; }
.phone .cut.waterdrop { border-radius: 0 0 11px 11px; }
.phone .home-key { border-radius: 99px; box-shadow: inset 0 0 0 2px #3a3d42; }
.phone .sb { color: white; font-size: 11px; font-weight: 600; text-shadow: 0 1px 3px alpha(black, 0.6); }
.phone .clock { color: white; font-size: 60px; font-weight: 300; letter-spacing: -2px;
                text-shadow: 0 1px 6px alpha(black, 0.45); }
.phone .date { color: alpha(white, 0.92); font-size: 14px; font-weight: 600; text-shadow: 0 1px 4px alpha(black, 0.5); }
.phone .clock.small { font-size: 40px; letter-spacing: -1px; }
.pnotes, .pnotes > viewport { background: none; }
.pnote { background: alpha(#18191c, 0.80); border-radius: 16px; padding: 9px 11px; color: white;
         box-shadow: inset 0 0 0 1px alpha(white, 0.07); }
.pnote .papp { font-size: 10.5px; color: alpha(white, 0.66); }
.pnote .ptitle { font-size: 12px; font-weight: 700; }
.pnote .ptext { font-size: 11.5px; color: alpha(white, 0.86); }
.pnote entry { background: alpha(white, 0.10); color: white; min-height: 28px; font-size: 11.5px; }
.pnote .chip { background: alpha(white, 0.12); color: white; font-size: 11px; padding: 2px 9px; min-height: 22px; }
.sechead { font-size: 13px; font-weight: 600; }
.sechead image { color: var(--o-muted); }
button.thumbbtn { padding: 0; border-radius: 10px; min-height: 0; }
.empty-thumb { background: var(--o-raise); }
.small-seg .segb { padding: 2px 10px; min-height: 24px; font-size: 12px; }
.thumb { border-radius: 10px; }
.listrow { padding: 6px 8px; border-radius: 10px; }
button.listrow label { font-weight: 400; }
.done { color: var(--o-faint); text-decoration-line: line-through; }
.bad { color: var(--o-bad); }
stack.camstage, window.washed stack.camstage { background: #0b0b0c; border-radius: 12px; min-height: 360px; color: #ecebe8; }  /* always dark, so its text stays light in light mode too */
.hdot { min-width: 8px; min-height: 8px; border-radius: 4px; background: var(--o-faint); }
.hdot.ok { background: var(--o-ok, #3fb950); }
.hdot.bad { background: var(--o-bad); }
image.ok { color: var(--o-ok); }
image.bad { color: var(--o-bad); }
.day { color: var(--o-faint); font-size: 11.5px; font-weight: 600; }
.phone .home-bar { background: alpha(white, 0.85); border-radius: 2px; min-width: 70px; min-height: 4px; }
.phone-key { background: #2b2e33; border-radius: 0 2px 2px 0; min-width: 3px; }
.phone-key.left { border-radius: 2px 0 0 2px; }

/* other pages */
.bubble { border-radius: 14px; padding: 8px 12px; }
.bubble.in { background: var(--o-tile); box-shadow: inset 0 0 0 1px var(--o-line); }
.bubble.out { background: var(--o-acc); color: var(--o-on); }
.art { border-radius: 14px; }
.app-tile { border-radius: 12px; padding: 12px 4px; }
.drop { border: 1px dashed var(--o-line2); border-radius: 18px; padding: 30px; background: var(--o-tile); }
.drop.hover { border-color: var(--o-acc); background: alpha(var(--o-acc), 0.08); }
row.unread label.title { font-weight: 700; }
list.boxed-list, .card { background: var(--o-tile); box-shadow: inset 0 0 0 1px var(--o-line); border: none; }
.icon-badge { border-radius: 8px; min-width: 32px; min-height: 32px; background: var(--o-raise); }
.icon-badge.warn { color: var(--o-warn); }
"""


class Cover(GObject.Object, Gdk.Paintable):
    """An image cropped to fill a fixed size, like CSS background-size: cover; the size never follows the file."""

    def __init__(self, path, width, height):
        super().__init__()
        self.w, self.h = width, height
        try:
            self.tex = Gdk.Texture.new_from_filename(path) if path and os.path.exists(path) else None
        except GLib.Error:
            self.tex = None

    def do_get_intrinsic_width(self):
        return self.w

    def do_get_intrinsic_height(self):
        return self.h

    def do_snapshot(self, snap, width, height):
        if not self.tex:
            return
        tw, th = self.tex.get_width(), self.tex.get_height()
        k = max(width / tw, height / th)
        dw, dh = tw * k, th * k
        snap.push_clip(Graphene.Rect().init(0, 0, width, height))
        snap.append_scaled_texture(self.tex, Gsk.ScalingFilter.TRILINEAR,
                                   Graphene.Rect().init((width - dw) / 2, (height - dh) / 2, dw, dh))
        snap.pop()


class Tint(Gtk.Widget):
    """The music card's colour, from the cover: one glow from the top left, one from the bottom right."""

    def __init__(self):
        super().__init__(can_target=False)  # (no expand: it would make the whole music card stretch)
        self.colors, self.on = None, False
        details.follow_mode(self)

    def set_colors(self, colors, on):
        self.colors, self.on = colors, on
        self.queue_draw()

    def do_snapshot(self, snap):
        if not self.on:
            return
        w, h = self.get_width(), self.get_height()
        k = (1.0 if Adw.StyleManager.get_default().get_dark() else 0.7) * (1.0 if self.colors else 0.45)
        a, b = self.colors or (details.tone(LOOK, "acc"),) * 2  # a grey cover: a quiet glow in the app's orange
        for c, x, y, alpha in ((a, 0, 0, 0.55), (b, w, h, 0.38)):
            c0, c1 = c.copy(), c.copy()
            c0.alpha, c1.alpha = alpha * k, 0
            snap.append_radial_gradient(orbitmenu.rect(0, 0, w, h), orbitmenu.point(x, y), w * 0.75, h * 1.7, 0, 1,
                                        player.stops((0, c0), (1, c1)))


RINGERS = {"normal": "ph-bell-symbolic", "vibrate": "ph-vibrate-symbolic", "silent": "ph-bell-slash-symbolic"}


class Columns(Gtk.Widget):
    """The home page's three columns: the left one a share of the width (between `least` and `most`), the middle
    one as wide as it asks, the right one the rest. Where the right one would be squeezed, the left gives way, down
    to `floor`. Steady: nothing shifts while photos load or texts change."""

    def __init__(self, left, mid, right, share=0.26, least=380, most=500, floor=340):
        super().__init__(hexpand=True, vexpand=True)
        self.cols, self.share, self.least, self.most, self.floor = (left, mid, right), share, least, most, floor
        for c in self.cols:
            c.set_parent(self)

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.CONSTANT_SIZE

    def do_measure(self, orientation, for_size):
        sizes = [c.measure(orientation, -1) for c in self.cols]
        if orientation == Gtk.Orientation.HORIZONTAL:
            return self.floor + sizes[1][0] + sizes[2][0], self.least + sizes[1][1] + sizes[2][1], -1, -1
        return max(s[0] for s in sizes), max(s[1] for s in sizes), -1, -1

    def do_size_allocate(self, w, h, baseline):
        left, mid, right = self.cols
        mw, rmin = (c.measure(Gtk.Orientation.HORIZONTAL, -1)[0] for c in (mid, right))
        lw = int(max(self.floor, min(self.most, max(self.least, w * self.share), w - mw - rmin)))
        x = 0
        for c, cw in ((left, lw), (mid, mw), (right, max(1, w - lw - mw))):
            c.allocate(cw, h, -1, Gsk.Transform().translate(orbitmenu.point(x, 0)))
            x += cw

    def do_dispose(self):
        for c in self.cols:
            if c.get_parent():
                c.unparent()


class Eq(Gtk.Widget):
    """Four small bars that move while the phone plays (a few times a second: cheap, and enough to read)."""

    def __init__(self):
        super().__init__(width_request=16, height_request=13, valign=Gtk.Align.CENTER, can_target=False)
        self.timer, self.t, self.color = 0, 0.0, None

    def set_playing(self, on, color=None):
        self.color = color
        if on and not self.timer:
            self.timer = GLib.timeout_add(110, self.step)
        elif not on and self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
        self.queue_draw()

    def step(self):
        self.t += 0.11
        if self.get_mapped():
            self.queue_draw()
        return True

    def do_snapshot(self, snap):
        w, h = self.get_width(), self.get_height()
        c = self.color or details.tone(LOOK, "acc")
        for i in range(4):
            f = 0.3 + 0.7 * abs(math.sin(self.t * (2.3 + i * 0.8) + i * 1.7)) if self.timer else 0.25
            snap.append_color(c, orbitmenu.rect(i * w / 4, h * (1 - f), w / 4 - 1.5, h * f))


class Wall(Gtk.Widget):
    """Draws a paintable at one fixed size. Gtk.Picture would grow with the tile's height and widen the phone."""

    def __init__(self, w, h):
        super().__init__()
        self.w, self.h, self.paint = w, h, None

    def do_measure(self, orientation, _for_size):
        n = self.w if orientation == Gtk.Orientation.HORIZONTAL else self.h
        return n, n, -1, -1

    def do_snapshot(self, snap):
        if self.paint:
            self.paint.snapshot(snap, self.get_width(), self.get_height())

    def set_paintable(self, p):
        self.paint = p
        self.queue_draw()


def badge_icon(icon, tone=""):
    return Gtk.Image(icon_name=icon, css_classes=["icon-badge"] + ([tone] if tone else []),
                     halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)


def action_button(icon, label, cb, primary=False):
    b = Gtk.Button(css_classes=["suggested-action"] if primary else [], tooltip_text=label)
    b.set_child(Adw.ButtonContent(icon_name=icon, label=label))
    b.connect("clicked", lambda *_: cb())
    return b


def icon_button(icon, label, cb, classes=("flat", "circular")):
    b = Gtk.Button(icon_name=icon, tooltip_text=label, valign=Gtk.Align.CENTER, css_classes=list(classes))
    b.update_property([Gtk.AccessibleProperty.LABEL], [label])
    b.connect("clicked", lambda *_: cb())
    return b


def text_row(title, subtitle="", **kw):
    """ActionRow for untrusted text: markup off before the text goes in, so '&' and '<' show as typed."""
    row = Adw.ActionRow(use_markup=False, **kw)
    row.set_title(title)
    row.set_subtitle(subtitle)
    return row


def clamp(child, width=760):
    return Adw.Clamp(maximum_size=width, child=child, margin_start=18, margin_end=18, margin_top=18, margin_bottom=18)


def human_rate(b):
    """Bytes per second -> '2.4 MB/s'."""
    for unit, n in (("GB/s", 1e9), ("MB/s", 1e6), ("KB/s", 1e3)):
        if b >= n:
            return f"{b / n:.1f} {unit}" if b < n * 10 else f"{b / n:.0f} {unit}"
    return f"{int(b)} B/s"


def desk_side(laptop, point):
    """laptop=(cx, cy, w, h), point=(x, y) where the phone was dropped -> the edge it's nearest: left/right/top/bottom."""
    cx, cy, w, h = laptop
    dx, dy = (point[0] - cx) / w, (point[1] - cy) / h
    if abs(dx) >= abs(dy):
        return "left" if dx < 0 else "right"
    return "top" if dy < 0 else "bottom"


class Desk(Gtk.Widget):
    """The second-screen card's picture: this computer's screen, and the phone beside it where it really sits.
    Drag the phone to another edge; double-click it to turn it between portrait and landscape."""

    def __init__(self, moved, rotated):
        super().__init__(hexpand=True, css_classes=["desk"])
        self.moved, self.rotated = moved, rotated
        self.layout, self.on, self.label, self.pix, self.wall = {"side": "right", "portrait": False}, False, "", None, ""
        self.drag = None  # (x, y) of the phone's centre while dragging
        self.set_cursor(Gdk.Cursor.new_from_name("grab"))
        g = Gtk.GestureDrag()
        g.connect("drag-begin", self.begin)
        g.connect("drag-update", self.update_drag)
        g.connect("drag-end", self.end)
        self.add_controller(g)
        c = Gtk.GestureClick()
        c.connect("pressed", lambda _g, n, x, y: n == 2 and self.hit(x, y) and self.rotated())
        self.add_controller(c)
        self.set_tooltip_text("Drag the phone to where it sits · double-click it to rotate")

    def update(self, layout, on, label, wall):
        self.layout, self.on, self.label = layout, on, label
        if wall != self.wall:
            self.wall = wall
            try:
                # the desk shows it ~230 px wide; a 4K wallpaper at full size would cost 33 MB for that
                self.pix = GdkPixbuf.Pixbuf.new_from_file_at_scale(wall, 640, -1, True) if wall else None
            except GLib.Error:
                self.pix = None
        self.queue_draw()

    def do_measure(self, orientation, _for):
        return (320, 460, -1, -1) if orientation == Gtk.Orientation.HORIZONTAL else (196, 196, -1, -1)

    def geometry(self):
        w, h = self.get_width(), self.get_height()
        lw = min(w * 0.44, 230)
        lh = lw * 9 / 16
        lx, ly = (w - lw) / 2, (h - lh) / 2
        pl, ps = lw * 0.5, lw * 0.23  # a 6.7" phone next to a 14" laptop, roughly to scale
        pw, ph = (ps, pl) if self.layout.get("portrait") else (pl, ps)
        gap, side = 16, self.layout.get("side", "right")
        px = {"left": lx - gap - pw, "right": lx + lw + gap}.get(side, (w - pw) / 2)
        py = {"top": ly - gap - ph, "bottom": ly + lh + gap}.get(side, (h - ph) / 2)
        return (lx, ly, lw, lh), (px, py, pw, ph)

    def hit(self, x, y):
        _, (px, py, pw, ph) = self.geometry()
        return px - 6 <= x <= px + pw + 6 and py - 6 <= y <= py + ph + 6

    def begin(self, g, x, y):
        if not self.hit(x, y):
            g.set_state(Gtk.EventSequenceState.DENIED)
            return
        self.start = (x, y)
        self.drag = (x, y)
        self.set_cursor(Gdk.Cursor.new_from_name("grabbing"))

    def update_drag(self, _g, dx, dy):
        if self.drag:
            self.drag = (self.start[0] + dx, self.start[1] + dy)
            self.queue_draw()

    def end(self, _g, _dx, _dy):
        if not self.drag:
            return
        (lx, ly, lw, lh), _ = self.geometry()
        side = desk_side((lx + lw / 2, ly + lh / 2, lw, lh), self.drag)
        self.drag = None
        self.set_cursor(Gdk.Cursor.new_from_name("grab"))
        if side != self.layout.get("side"):
            self.moved(side)
        self.queue_draw()

    @staticmethod
    def rounded(cr, x, y, w, h, r):
        import math
        cr.new_sub_path()
        cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
        cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
        cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
        cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
        cr.close_path()

    def label_at(self, cr, s, x, y, rgba, size=8.5, mono=True):
        from gi.repository import Pango, PangoCairo
        lay = PangoCairo.create_layout(cr)
        lay.set_text(s, -1)
        lay.set_font_description(Pango.FontDescription.from_string(
            f"{'JetBrains Mono' if mono else 'Manrope'} {size}"))
        cr.move_to(x, y)
        Gdk.cairo_set_source_rgba(cr, rgba)
        PangoCairo.show_layout(cr, lay)
        return lay.get_pixel_size()

    def do_snapshot(self, snap):
        w, h = self.get_width(), self.get_height()
        cr = snap.append_cairo(Graphene.Rect().init(0, 0, w, h))
        ink = self.get_color()
        cr.set_source_rgba(ink.red, ink.green, ink.blue, 0.10)
        for yy in range(8, h, 14):  # the desk: a faint dot grid
            for xx in range(8, w, 14):
                cr.rectangle(xx, yy, 1.6, 1.6)
        cr.fill()
        (lx, ly, lw, lh), (px, py, pw, ph) = self.geometry()
        # the computer: bezel, its real wallpaper, the output name
        self.rounded(cr, lx - 6, ly - 6, lw + 12, lh + 12, 9)
        cr.set_source_rgb(0.043, 0.047, 0.051)
        cr.fill()
        if self.pix:
            cr.save()
            self.rounded(cr, lx, ly, lw, lh, 4)
            cr.clip()
            k = max(lw / self.pix.get_width(), lh / self.pix.get_height())
            cr.translate(lx + (lw - self.pix.get_width() * k) / 2, ly + (lh - self.pix.get_height() * k) / 2)
            cr.scale(k, k)
            Gdk.cairo_set_source_pixbuf(cr, self.pix, 0, 0)
            cr.paint()
            cr.restore()
        if self.label:
            from gi.repository import PangoCairo
            tw = PangoCairo.create_layout(cr)
            tw.set_text(self.label, -1)
            self.rounded(cr, lx + 7, ly + lh - 25, min(tw.get_pixel_size()[0] + 4, lw - 14), 18, 5)
            cr.set_source_rgba(0, 0, 0, 0.6)
            cr.fill()
            white = Gdk.RGBA()
            white.parse("white")
            self.label_at(cr, self.label, lx + 13, ly + lh - 23, white)
        # where the phone sits now (a ghost while dragging), then the phone itself
        if self.drag:
            self.rounded(cr, px, py, pw, ph, 9)
            cr.set_source_rgba(1, 0.353, 0.122, 0.5)
            cr.set_line_width(1.5)
            cr.set_dash([4, 4])
            cr.stroke()
            cr.set_dash([])
            px, py = self.drag[0] - pw / 2, self.drag[1] - ph / 2
        self.rounded(cr, px, py, pw, ph, 9)
        cr.set_source_rgb(0.051, 0.067, 0.09)
        cr.fill_preserve()
        cr.set_source_rgba(1, 0.353, 0.122, 1 if self.on or self.drag else 0.45)
        cr.set_line_width(2)
        cr.stroke()
        if self.on:  # a hint of what it's for: a terminal
            for i, frac in enumerate((0.5, 0.7, 0.4, 0.6, 0.3, 0.55)):
                y0 = py + 11 + i * 8
                if y0 < py + ph - 10:
                    cr.set_source_rgb(*((0.49, 0.9, 0.53) if i % 2 else (0.55, 0.58, 0.62)))
                    cr.rectangle(px + 8, y0, (pw - 16) * frac, 2.5)
                    cr.fill()
        side = self.layout.get("side", "right")
        orient = "portrait" if self.layout.get("portrait") else "landscape"
        self.label_at(cr, f"{orient} · {side}" + ("" if self.on else " · off"), 10, h - 22, self.get_color())


# ---------------- main window ----------------
class Window(guide.GuideMixin, Adw.ApplicationWindow):
    PAGES = [("home", "Home", "ph-house-symbolic"),
             ("messages", "Calls & messages", "ph-chat-circle-text-symbolic"),
             ("apps", "Apps", "ph-squares-four-symbolic"),
             ("files", "Files", "ph-folder-symbolic"),
             ("screens", "Screens", "ph-monitor-symbolic"),
             ("board", "Whiteboard", "ph-note-pencil-symbolic"),
             ("webcam", "Webcam", "ph-webcam-symbolic"),
             ("settings", "Settings", "ph-gear-six-symbolic")]

    def __init__(self, app):
        super().__init__(application=app, title="Orbit Link", default_width=1320, default_height=820)
        mon = Gdk.Display.get_default().get_monitors().get_item(0)
        if mon:  # a small laptop: never larger than its screen (and its taskbar)
            g = mon.get_geometry()
            self.set_default_size(min(1320, g.width - 40), min(820, g.height - 80))
            if WIN and g.height < 860:
                self.maximize()
        self.ph = {"online": False, "name": "", "ip": "", "info": {}, "notifs": {}, "media": None, "awake": False,
                   "clips": [], "notes": []}
        self.notif_open, self.photo_wanted, self.calls, self.gallery_count = None, {}, [], 0
        self.gallery_album, self.gallery_busy, self.gallery_done, self.gallery_ids = "", False, False, set()
        self.gallery_shown = ""  # the album whose photos the home grid holds ("" = all photos)
        self.photos, self.photos_asked = {}, set()
        self.daemon_up = True
        self.settings = load_settings()
        self.pending = {}  # debounced refresh callbacks by name
        self.mirror_proc = None
        self.cam, self.cam_busy = None, False
        self.syncing = False
        self.threads = {}  # thread id -> latest message dict
        self.messages = {}  # thread id -> {uid: message}
        self.addr_of = {}  # thread id -> phone number to reply to
        self.open_thread = None
        self.apps, self.apps_search, self.apps_loading = None, 0, False
        self.media_tick = 0
        self.pstats, self.art_stamp, self.lap_wall = {}, None, ""
        self.layout = {"side": "right", "portrait": False, "text": "M"}
        self.screen_on, self.screen_size = False, ""
        self.lap_mon, self.touched = ("", ""), {}
        self.details = {}  # the full-size pages from details.py that are built: name → page (has .refresh())
        self.bat_hist = []  # shortcut: phone battery history lives in memory only; persist it if a longer graph is wanted

        self.tight, self.short = False, 0
        self.toasts = Adw.ToastOverlay()
        self.set_content(self.toasts)
        view = Adw.ToolbarView()
        self.wash = live.Wash(lambda: tuple(int(self.look()["bg"][i:i + 2], 16) / 255 for i in (1, 3, 5)))
        self.wash.show(None)
        self.add_css_class("washed")
        view.add_css_class("toolbar-clear")
        over = Gtk.Overlay(child=self.wash)
        over.add_overlay(view)
        over.set_measure_overlay(view, True)
        self.toasts.set_child(over)
        # the orbit menu covers the whole window; clicking the drawn phone opens it
        self.orbit_menu = orbitmenu.OrbitMenu(orbitmenu.palette(LOOK, True), self.orbit_chosen)
        self.orbit_menu.can_switch = False  # shortcut: one phone per window until multi-device support lands
        self.orbit_textures = {}
        over.add_overlay(self.orbit_menu)
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT, transition_duration=340,
                               hhomogeneous=False, vhomogeneous=False)  # a wide page doesn't widen the others
        builders = {"home": self.build_home, "messages": self.build_messages, "apps": self.build_apps,
                    "files": self.build_files, "screens": self.build_screens, "board": self.build_board, "webcam": self.build_webcam,
                    "settings": self.build_settings}
        for name, _t, _i in self.PAGES:
            self.stack.add_named(builders[name](), name)
        view.add_top_bar(self.build_header())
        self.banner = Adw.Banner(title="Phone not connected. Open Orbit Link on the phone, on the same Wi-Fi")
        view.add_top_bar(self.banner)
        # nothing is ever out of reach: a window smaller than a page (tiled, or a scaled-up laptop) scrolls to the rest
        view.set_content(Gtk.ScrolledWindow(child=self.stack))

        self.set_size_request(900, 540)
        across, down = ("max-width: 1540px", "max-width: 1300px"), ("max-height: 880px", "max-height: 800px")
        rules = [(r, (i, 0)) for i, r in enumerate(across, 1)] + [(r, (0, i)) for i, r in enumerate(down, 1)]
        rules += [(f"{a} and {d}", (i, j)) for i, a in enumerate(across, 1) for j, d in enumerate(down, 1)]
        for rule, how in rules:  # (the last one that holds counts)
            bp = Adw.Breakpoint.new(Adw.BreakpointCondition.parse(rule))
            bp.connect("apply", lambda _b, h=how: self.fit(*h))
            bp.connect("unapply", lambda _b: self.fit(0, 0))
            self.add_breakpoint(bp)

        self.link = Link(self.on_event)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.on_key)
        self.add_controller(keys)
        space = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)  # before the focused button
        space.connect("key-pressed", self.on_space)
        self.add_controller(space)
        press = Gtk.GestureClick(button=0, propagation_phase=Gtk.PropagationPhase.CAPTURE)
        press.connect("pressed", self.on_press)
        self.add_controller(press)
        self.by_keys = False  # moving around with Tab and the arrows? then Space presses what they reached
        self.refresh_status()
        self.refresh_screen()
        self.poll_laptop()
        GLib.timeout_add_seconds(30, self.tick_clock)
        GLib.timeout_add_seconds(60, lambda: self.refresh_laptop() or True)
        GLib.timeout_add_seconds(3, self.poll_phone)

    # ---------- shell ----------
    def build_header(self):
        hb = Adw.HeaderBar(show_title=False, css_classes=["top"])
        brand = Gtk.Box(spacing=9, css_classes=["brand"], margin_end=22)
        # the app icon itself, from the file, so the mark matches everywhere (2x for HiDPI)
        logo = GdkPixbuf.Pixbuf.new_from_file_at_scale(LOGO, 52, 52, True)
        brand.append(Gtk.Image(paintable=Gdk.Texture.new_for_pixbuf(logo), pixel_size=26))
        self.brand_name = Gtk.Label(label="Orbit Link")
        brand.append(self.brand_name)
        hb.pack_start(brand)
        tabs, first = live.Glide(12, spacing=2, valign=Gtk.Align.CENTER, css_classes=["dock"]), None
        self.tabs, self.tab_names = {}, {}
        for name, title, icon in self.PAGES:
            b = Gtk.ToggleButton(css_classes=["tab"], active=name == "home")
            if first:
                b.set_group(first)
            first = first or b
            box = Gtk.Box()
            box.append(Gtk.Image(icon_name=icon))
            word = Gtk.Revealer(child=Gtk.Label(label=title, margin_start=8), reveal_child=True, transition_duration=280,
                                transition_type=Gtk.RevealerTransitionType.SLIDE_RIGHT)
            self.tab_names[name] = word
            box.append(word)
            b.set_tooltip_text(title)
            b.update_property([Gtk.AccessibleProperty.LABEL], [title])
            if name == "messages":
                self.unread_badge = Gtk.Label(css_classes=["count"], visible=False, valign=Gtk.Align.CENTER, margin_start=6)
                box.append(self.unread_badge)
            b.set_child(box)
            b.connect("toggled", lambda btn, n=name: btn.get_active() and self.show_page(n))
            if name == "home":  # clicked again while a card is open full size: back to the overview
                b.connect("clicked", lambda *_: getattr(self, "home_stack", None) and self.unfocus())
            self.tabs[name] = b
            tabs.add(b)
        hb.pack_start(tabs)
        self.caffeine = Gtk.ToggleButton(css_classes=["caffeine"], valign=Gtk.Align.CENTER,
                                         tooltip_text="Caffeine Mode: stays awake with the lid closed")
        self.caf_word = Gtk.Revealer(child=Gtk.Label(label="Caffeine Mode", margin_start=8), reveal_child=True,
                                     transition_type=Gtk.RevealerTransitionType.SLIDE_RIGHT)
        cup = Gtk.Box()
        cup.append(Gtk.Image(icon_name="ph-coffee-fill-symbolic"))
        cup.append(self.caf_word)
        self.caffeine.set_child(cup)
        self.caffeine.update_property([Gtk.AccessibleProperty.LABEL], ["Caffeine Mode"])
        self.caffeine.connect("toggled", lambda b: self.syncing or self.set_awake(b.get_active()))
        self.caf_pop = self.build_caffeine_popover()
        self.caf_pop.set_parent(self.caffeine)
        self.pill = Gtk.Box(spacing=8, css_classes=["linkpill"], valign=Gtk.Align.CENTER)
        self.live_dot = Gtk.Box(css_classes=["live-dot", "off"], valign=Gtk.Align.CENTER)
        self.pill_label = Gtk.Label()
        self.pill.append(self.live_dot)
        self.pill.append(self.pill_label)
        hb.pack_end(self.pill)
        # with two or more phones connected: which one this window shows
        self.phone_pick = Gtk.MenuButton(css_classes=["flat"], valign=Gtk.Align.CENTER, visible=False,
                                         tooltip_text="Show another phone")
        self.phone_pick.set_child(Adw.ButtonContent(icon_name="ph-device-mobile-symbolic", label="Phones"))
        self.phone_list = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
        self.phone_pick.set_popover(Gtk.Popover(child=self.phone_list))
        hb.pack_end(self.phone_pick)
        hb.pack_end(self.caffeine)
        return hb

    @staticmethod
    def look():
        return LOOK["dark" if Adw.StyleManager.get_default().get_dark() else "light"]

    def fit(self, tight, short):
        """Smaller screens. tight 1: the right side of the bar keeps only its icons; 2: the tabs too (the open one still
        says its name, like the phone's dock). short 1: the drawn phone and the gaps shrink; 2 (a 1366×768 laptop): captions go too."""
        self.tight = tight > 1
        self.brand_name.set_visible(tight < 2)
        self.caf_word.set_reveal_child(not tight)
        self.pill_label.set_visible(not tight)
        self.phone_pick.get_child().set_label("" if tight else "Phones")
        for key, b in self.ringer.buttons.items():  # a narrow card: the three words fit only without their pictures
            word = "Ring" if key == "normal" else key.title()
            b.set_child(Gtk.Label(label=word) if tight > 1 else Adw.ButtonContent(icon_name=RINGERS[key], label=word))
        cur = self.stack.get_visible_child_name()
        for n, word in self.tab_names.items():
            word.set_reveal_child(n == cur or not self.tight)
        was, self.short = self.short, short
        self.show_banner()
        if short != was:
            (self.add_css_class if short > 1 else self.remove_css_class)("short")
            for m in ("top", "bottom"):
                getattr(self.md_body, f"set_margin_{m}")(9 if short > 1 else 16)
            self.art.set_size_request(*(104, 104) if short > 1 else (124, 124))
            self.mock_w, self.mock_key = 208 if short else 250, None
            self.apply_design()
            self.load_wallpaper()
            self.ph_clock.set_css_classes(["clock", "small"] if short else ["clock"])
            self.ph_clock.set_margin_top(34 if short else 60)
            for col in self.home_cols:
                col.set_margin_top(10 if short else 26)
                col.set_margin_bottom(10 if short else 26)
                col.set_spacing(8 if short else 12)
                col.get_first_child().set_visible(short < 2)
            self.home_grid.set_row_spacing(10 if short else 14)
            self.st_hint.set_visible(short < 2)
            for lab in self.act_names:
                lab.set_visible(short < 2)
            for slot in self.home_slots:
                slot.set_size_request(-1, 124 if short > 1 else 150)
            for page in self.ly_pages:
                page.lines[2].set_visible(short < 2)

    def set_wash(self, which=None):
        """What colours the window: the phone's music (its wallpaper while nothing plays), always the wallpaper, or nothing."""
        if which:
            self.save("wash", which)
        w = self.settings.get("wash", "music")
        md = self.ph["media"] if self.ph["online"] else None
        self.wash.show("" if w == "plain" else md.get("art") if w == "music" and md and md.get("art") else WALLPAPER)

    def render_phones(self, phones, cur):
        """The phone picker: shown only when more than one phone is connected."""
        self.phone_pick.set_visible(len(phones) > 1)
        self.connected = {p["id"]: p for p in phones}  # the Orbit menu shows these as online
        self.phone_list.remove_all()
        for p in phones:
            bat = p.get("battery", -1)
            row = Adw.ActionRow(title=GLib.markup_escape_text(p["name"]), activatable=True,
                                subtitle="Shown here" if p["id"] == cur else (f"{bat}%" if bat >= 0 else "Connected"))
            if p["id"] == cur:
                row.add_suffix(Gtk.Image(icon_name="ph-check-circle-symbolic"))
            row.connect("activated", lambda _r, i=p["id"]: (self.phone_pick.popdown(),
                                                           self.link.request({"t": "use_phone", "phone": i})))
            self.phone_list.append(row)

    def switched_phone(self):
        """Another phone is shown: forget what belonged to the last one, and load this one's."""
        self.threads, self.messages, self.addr_of, self.open_thread = {}, {}, {}, None
        self.calls, self.photos, self.photos_asked = [], {}, set()
        self.gallery_count, self.gallery_album, self.gallery_done, self.gallery_ids = 0, "", False, set()
        self.show_page(self.stack.get_visible_child_name() or "home")

    def show_banner(self):
        """"Not connected", above every page. Not on a short screen's Home: it says so twice already, and every line counts."""
        said = self.short > 1 and self.daemon_up and self.stack.get_visible_child_name() == "home"
        self.banner.set_revealed(not self.ph["online"] and not said)

    def show_page(self, name):
        self.stack.set_visible_child_name(name)
        self.show_banner()
        for n, word in self.tab_names.items():
            word.set_reveal_child(n == name or not self.tight)
        if not self.tabs[name].get_active():
            self.tabs[name].set_active(True)
        if name == "messages":
            if not self.threads:
                self.load_threads()
            self.load_calls()
        if name == "apps" and self.apps is None and not self.apps_loading:
            self.load_apps()
        if name == "settings":
            self.check_health()
        if name == "files":
            self.render_received()
            self.load_phone_dir(self.phone_dir)
        if name == "home":
            self.poll_laptop()
            self.poll_phone(force=True)

    def select_nav(self, name):
        self.show_page(name)

    def toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(text), timeout=4))

    def later(self, name, fn, ms=250):
        """Signals come in bursts: run fn once after they settle."""
        if name not in self.pending:
            def go():
                self.pending.pop(name, None)
                fn()
                return False
            self.pending[name] = GLib.timeout_add(ms, go)

    def on_event(self, m):
        """Everything orbitd pushes: the phone's state, notifications, media, files, Caffeine Mode."""
        t, ph = m.get("t"), self.ph
        if t == "daemon":
            changed, self.daemon_up = self.daemon_up != m.get("up"), m.get("up")
            if not self.daemon_up:
                ph.update(online=False)
            if changed:
                self.refresh_devices()
            self.later("status", self.refresh_status)
        elif t == "snapshot":
            self.away_group.set_visible(bool(m.get("core")))
            self.render_phones(m.get("phones") or [], m.get("cur"))
            if m.get("cur") != getattr(self, "cur_phone", m.get("cur")):
                GLib.idle_add(lambda: self.switched_phone() and False)
            self.cur_phone = m.get("cur")
            was = (ph.get("online"), ph.get("name"))
            ph.update(online=m.get("online"), name=m.get("name", ""), ip=m.get("ip", ""), info=m.get("info") or {},
                      media=m.get("media"), awake=m.get("awake", False),
                      notifs={n["key"]: n for n in m.get("notifs") or []},
                      clips=m.get("clips") or [], notes=m.get("notes") or [])
            self.later("status", self.refresh_status)
            self.render_clips()
            self.render_notes()
            self.later("extras", self.load_extras, 800)
            if ph["online"] and self.apps:
                self.later("icons", self.fetch_app_icons, 1500)
            self.poll_phone(force=True)
            if ph["online"] and was != (ph["online"], ph["name"]):  # it just came: ahead of time, so the page opens full
                self.later("sms", self.load_threads, 0 if self.stack.get_visible_child_name() == "messages" else 1500)
                self.later("calls", self.load_calls, 1500)
        elif t == "phones":
            self.render_phones(m.get("phones") or [], m.get("cur"))
        elif t == "phone":
            ph["info"] = m.get("info") or {}
            self.later("status", self.refresh_status)
        elif t == "notifs":
            ph["notifs"] = {n["key"]: n for n in m.get("items") or []}
            self.later("notifs", self.refresh_notifications)
        elif t == "notif":
            ph["notifs"][m["item"]["key"]] = m["item"]
            self.later("notifs", self.refresh_notifications)
        elif t == "notif_gone":
            ph["notifs"].pop(m.get("key"), None)
            self.later("notifs", self.refresh_notifications)
        elif t == "media":
            ph["media"] = m.get("media")
            self.later("media", self.refresh_media, 40)
        elif t == "awake":
            ph["awake"] = m.get("on", False)
            self.refresh_awake()
        elif t == "sms_new":
            self.later("sms", self.load_threads, 1500)
        elif t == "received":
            btn = self.photo_wanted.pop(m.get("name"), None)
            if callable(btn):  # the full-size gallery (gallery.py) waits for its own photos
                btn(m.get("path", ""))
            elif btn:  # a gallery photo the user clicked: open it, and from now on it drags as a file
                self.open_photo(btn, m.get("path", ""))
            else:
                self.toast(f"Received {m.get('name')} in Downloads/Orbit")
            self.render_received()
        elif t == "clips":
            ph["clips"] = m.get("clips") or []
            self.render_clips()
        elif t == "notes":
            ph["notes"] = m.get("notes") or []
            self.render_notes()
        elif t in ("board_ink", "board_erase", "board_clear"):
            if getattr(self, "board", None):
                self.board.on_event(m)
        elif t == "toast":
            self.toast(m.get("text", ""))
        elif t == "ringing":
            self.set_ringing(m.get("on", False))

    def ask(self, msg, ok_msg=None, then=None):
        """A request for the phone (through orbitd); toasts the outcome."""
        def done(r):
            if r.get("ok"):
                if ok_msg:
                    self.toast(ok_msg)
            else:
                self.toast(r.get("msg") or "The phone couldn't do that")
            if then:
                then(r)
        self.link.request(msg, done)

    # ---------- home: notifications | the phone | the phone's cards ----------
    def build_home(self):
        root = Gtk.Box()
        self.hover = hover.Layer()  # clipboard, battery, sound and network stretch open over their neighbours

        def column(title, side, **kw):
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=26, margin_bottom=26,
                          margin_start=30, margin_end=30, **kw)
            head = Gtk.Box(spacing=8, css_classes=["colhead"], margin_bottom=4)
            head.append(Gtk.Label(label=title))
            head.append(Gtk.Separator(hexpand=True, valign=Gtk.Align.CENTER))
            head.append(side)
            col.append(head)
            return col

        left = column("From your phone", icon_button("ph-arrows-clockwise-symbolic", "Refresh photos and calls",
                                                     self.load_extras))
        slot = Gtk.Box(height_request=116)
        left.append(slot)
        self.hover.add(slot, self.clip_card(), width=lambda w: w + 90)
        notes = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, css_classes=["pcard"])
        self.note_entry = Gtk.Entry(placeholder_text="A note for your phone…", primary_icon_name="ph-note-pencil-symbolic")
        self.note_entry.connect("activate", lambda e: self.save_note({"text": e.get_text()}, e))
        self.note_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        note_side = Gtk.Box(spacing=6)
        note_side.append(Gtk.Label(label="synced with the phone", css_classes=["faint", "small"]))
        note_side.append(icon_button("ph-arrows-out-simple-symbolic", "Open the notepad", lambda: self.focus("notes")))
        notes.append(self.section("Notes", "ph-note-pencil-symbolic", [self.note_entry, self.note_box], note_side))
        left.append(notes)

        gal = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, css_classes=["pcard"], vexpand=True)
        head = Gtk.Box(spacing=8, css_classes=["sechead"])
        head.append(Gtk.Image(icon_name="ph-image-symbolic"))
        head.append(Gtk.Label(label="Gallery", xalign=0, hexpand=True))
        self.gal_seg = self.segmented([("photos", "Photos", None), ("albums", "Albums", None)], self.gal_view)
        self.gal_seg.add_css_class("small-seg")
        self.gal_seg.select("photos")
        head.append(self.gal_seg)
        head.append(icon_button("ph-arrows-out-simple-symbolic", "Open the gallery full size", lambda: self.focus("gallery")))
        gal.append(head)
        # inside an album: where you are, and the way back
        self.album_bar = Gtk.Box(spacing=6, visible=False)
        self.album_bar.append(icon_button("ph-arrow-left-symbolic", "Back to albums", lambda: self.gal_view("albums")))
        self.album_title = Gtk.Label(xalign=0, hexpand=True, ellipsize=3, css_classes=["who"])
        self.album_bar.append(self.album_title)
        gal.append(self.album_bar)
        self.album_grid = Gtk.FlowBox(min_children_per_line=2, max_children_per_line=2, homogeneous=True,
                                      selection_mode=Gtk.SelectionMode.NONE, column_spacing=8, row_spacing=10,
                                      valign=Gtk.Align.START)
        self.gallery = Gtk.FlowBox(min_children_per_line=3, max_children_per_line=3, homogeneous=True,
                                   selection_mode=Gtk.SelectionMode.NONE, column_spacing=6, row_spacing=6,
                                   valign=Gtk.Align.START)
        self.gallery_note = Gtk.Label(xalign=0, wrap=True, css_classes=["empty"],
                                      label="Connect the phone to see its photos")
        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        inner.append(self.gallery)
        inner.append(self.gallery_note)
        self.gallery_scroll = Gtk.ScrolledWindow(child=inner, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.gallery_scroll.connect("edge-reached", lambda _w, pos: pos == Gtk.PositionType.BOTTOM
                                    and self.load_gallery(more=True))
        self.gal_stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT, vexpand=True)
        self.gal_stack.add_named(self.gallery_scroll, "grid")
        self.gal_stack.add_named(Gtk.ScrolledWindow(child=self.album_grid, hscrollbar_policy=Gtk.PolicyType.NEVER), "albums")
        gal.append(self.gal_stack)
        gal.append(Gtk.Label(label="click a photo to open it · then drag it into any app", css_classes=["faint", "small"], ellipsize=3))
        left.append(gal)
        # its natural width follows what it shows (photos still loading, long clips): held steady, so nothing shifts
        cols = [left]

        stage = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["stage"], width_request=330)
        mid = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER,
                      vexpand=True)
        mid.append(self.build_phone_mockup(250))
        self.wall_note = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER, margin_top=12, css_classes=["faint", "small"])
        self.wall_note.append(Gtk.Image(icon_name="ph-arrows-clockwise-symbolic"))
        self.wall_note.append(Gtk.Label(label="wallpaper live from the phone"))
        mid.append(self.wall_note)
        self.h_name = Gtk.Label(css_classes=["center-name"], margin_top=14, ellipsize=3)
        self.h_state = Gtk.Label(css_classes=["sub", "mono", "small"], margin_top=2)
        mid.append(self.h_name)
        mid.append(self.h_state)
        self.act_names = []
        acts = Gtk.Box(spacing=12, margin_top=18, halign=Gtk.Align.CENTER)
        self.torch = Gtk.ToggleButton(icon_name="ph-flashlight-symbolic", css_classes=["sq"])
        self.torch.connect("toggled", lambda b: self.syncing or self.phone_set({"t": "torch", "on": b.get_active()},
                                                                                   "torch", b.get_active()))
        self.saver_btn = Gtk.ToggleButton(icon_name="ph-leaf-symbolic", css_classes=["sq"])
        self.saver_btn.connect("toggled", lambda b: self.set_saver(b.get_active()))
        for label, b, tip in (("Mirror", self.pill_button("ph-screencast-symbolic", "Mirror", self.mirror, ["sq", "primary"]),
                               "Show the phone's screen here"),
                              ("Send", self.pill_button("ph-paper-plane-tilt-symbolic", "Send files", self.send_files, ["sq"]),
                               "Send files to the phone"),
                              ("Torch", self.torch, "The phone's flashlight"),
                              ("Saver", self.saver_btn, "Battery saver on the phone"),
                              ("Find", self.pill_button("ph-bell-ringing-symbolic", "Find phone", self.ring, ["sq"]),
                               "Ring the phone, even when it's silent")):
            b.set_tooltip_text(tip)
            b.update_property([Gtk.AccessibleProperty.LABEL], [label])
            one = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            one.append(b)
            one.append(Gtk.Label(label=label, css_classes=["sqlab"]))
            self.act_names.append(one.get_last_child())
            acts.append(one)
            self.find_btn = b
        self.ringing = False
        mid.append(acts)
        stage.append(mid)
        cols.append(stage)

        right = column("Your phone", Gtk.Label(label="rest the pointer on a card", css_classes=["faint"]), hexpand=True)
        grid = Gtk.Grid(column_spacing=14, row_spacing=14, column_homogeneous=True)
        slots = [Gtk.Box(height_request=150) for _ in range(3)]
        grid.attach(slots[0], 0, 0, 1, 1)
        grid.attach(slots[1], 1, 0, 1, 1)
        grid.attach(self.storage_card(), 0, 1, 1, 1)
        grid.attach(slots[2], 1, 1, 1, 1)
        grid.attach(self.media_card(), 0, 2, 2, 1)
        grid.attach(self.pickup_card(), 0, 3, 2, 1)
        right.append(grid)
        cols.append(right)
        self.render_clips()  # its empty words, before (or without) the service's first answer
        root.append(Columns(*cols))
        self.hover.add(slots[0], self.battery_card(), width=lambda w: 2 * w + 14, opening=self.fetch_bat_log)
        self.hover.add(slots[1], self.sound_card(), width=lambda w: w + 80, right=True)
        self.hover.add(slots[2], self.network_card(), width=lambda w: w + 80, right=True, up=True,
                       opening=self.scan_wifi)
        self.hover.dim_also = [self.st_card, self.md_card, self.pickup_card_box]
        self.tappable(self.md_card, "player")
        self.tappable(self.st_card, "storage")
        page = Gtk.Overlay(child=root)
        page.add_overlay(self.hover)
        # a card that opens full size grows over the home page; the back arrow, Esc or the Home tab return
        self.home_cols, self.home_grid, self.home_slots = [left, right], grid, slots
        self.home_stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=200)
        self.home_stack.add_named(page, "main")
        self.home_root, self.morph_src = page, {}
        self.morph = morph.Morph()  # draws a card growing into its page, and back
        self.morph.ground = lambda snap: self.wash.paint_for(self.morph, snap)
        over = Gtk.Overlay(child=self.home_stack)
        over.add_overlay(self.morph)
        return over

    FOCUS = {"player": ("Now playing", "ph-music-notes-symbolic"), "gallery": ("Gallery", "ph-images-symbolic"),
             "notes": ("Notes", "ph-notepad-symbolic"), "storage": ("Storage & memory", "ph-hard-drives-symbolic")}

    def tappable(self, card, name):
        """Clicking the card itself (not a button or slider in it) opens its full page."""
        card.add_css_class("tap")
        card.set_cursor(Gdk.Cursor.new_from_name("pointer"))
        click = Gtk.GestureClick()
        click.connect("released", lambda _g, n, _x, _y: n == 1 and self.focus(name, card))
        card.add_controller(click)

    def focus(self, name, src=None):
        if not self.home_stack.get_child_by_name(name):
            title, icon = self.FOCUS[name]
            page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            bar = Gtk.Box(spacing=10, margin_start=18, margin_end=18, margin_top=12, margin_bottom=4)
            bar.append(icon_button("ph-arrow-left-symbolic", "Back (Esc)", self.unfocus))
            bar.append(Gtk.Image(icon_name=icon, css_classes=["sub"]))
            bar.append(Gtk.Label(label=title, xalign=0, hexpand=True, css_classes=["sechead"]))
            page.append(bar)
            build = getattr(self, "build_" + name, None)
            if build:
                body = build()
            else:  # desktop/details.py: battery, sound, storage, network and clipboard, full size
                body = details.PAGES[name](self)
                self.details[name] = body
            for w in getattr(body, "actions", ()):  # the page's own switches sit on the right of its title
                bar.append(w)
            page.append(body)
            self.home_stack.add_named(page, name)
        src = src or self.clicked_card()
        if self.stack.get_visible_child_name() != "home":
            self.show_page("home")
            src = None  # the home wasn't on screen, so there's no card to grow out of
        if src and self.home_stack.get_visible_child_name() == "main" and src.get_mapped():
            self.morph_src[name] = src
            home, card = morph.picture(self.home_root), morph.picture(src)
            morph.switch(self.home_stack, name)
            self.morph.run(lambda: morph.bounds(src, self.home_stack), self.morph_colors(), card,
                           morph.live(self.home_stack.get_child_by_name(name)), bg=home)
        else:
            self.home_stack.set_visible_child_name(name)

    def unfocus(self):
        name = self.home_stack.get_visible_child_name()
        src = self.morph_src.pop(name, None)
        if not src or name == "main" or self.stack.get_visible_child_name() != "home":
            self.home_stack.set_visible_child_name("main")
            return
        page = morph.picture(self.home_stack.get_visible_child())
        morph.switch(self.home_stack, "main")
        self.morph.run(lambda: morph.bounds(src, self.home_stack), self.morph_colors(), morph.live(src), page,
                       opening=False)

    def clicked_card(self):
        """The card (or part of one) holding the button that was just clicked."""
        w = self.get_focus()
        while w and w is not self.home_stack:
            if w.has_css_class("pcard") or w.has_css_class("msrc"):
                return w
            w = w.get_parent()
        return None

    @staticmethod
    def morph_colors():
        t = LOOK["dark" if Adw.StyleManager.get_default().get_dark() else "light"]
        return t["bg"], t["tile"], t["line"]

    def on_key(self, _c, key, _code, _state):
        if key == Gdk.KEY_Escape and self.home_stack.get_visible_child_name() != "main" \
                and not self.orbit_menu.get_can_target():
            self.unfocus()
            GLib.idle_add(lambda: self.set_focus_visible(False))  # Esc is not moving around: no ring on the card
            return True
        return False

    def on_press(self, g, _n, x, y):
        """A click anywhere ends moving by keyboard (so Space is the music's again) and leaves a text field: GTK
        alone keeps the cursor there after a click on bare window, and Space would be typed into it."""
        self.by_keys = False
        self.set_focus_visible(False)
        f = self.get_focus()
        if not isinstance(f, Gtk.Text) or g.get_last_event(g.get_current_sequence()).get_surface() != self.get_surface():
            return  # (a popover has its own surface and coordinates: its fields keep the cursor)
        hit, field = self.pick(x, y, Gtk.PickFlags.DEFAULT), f.get_parent()
        if hit and not (hit == field or hit.is_ancestor(field)):
            self.set_focus(None)

    def on_space(self, _c, key, _code, state):
        """Space plays or pauses the phone's music, unless you're typing, or moving around with the keyboard on
        something Space presses (then it presses that, as usual)."""
        if key in hover.NAV or key == Gdk.KEY_Escape:  # (GTK's focus ring also comes on for Esc: not moving around)
            self.by_keys = key != Gdk.KEY_Escape
        md = self.ph["media"] if self.ph["online"] else None
        mods = Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK | Gdk.ModifierType.SUPER_MASK
        f = self.get_focus()
        pressable = (Gtk.Button, Gtk.Switch, Gtk.CheckButton, Gtk.ListBoxRow, Gtk.FlowBoxChild)
        if key != Gdk.KEY_space or state & mods or not (md and (md.get("title") or md.get("app"))) \
                or isinstance(f, (Gtk.Editable, Gtk.TextView)) or self.orbit_menu.get_can_target() \
                or (self.by_keys and isinstance(f, pressable)):
            return False
        self.media_action("PlayPause")
        return True

    def build_gallery(self):
        self.gallery_page = gallery.Gallery(self)
        return self.gallery_page

    def build_notes(self):
        self.notepad = notepad.Notepad(self)
        return self.notepad

    def build_player(self):
        self.player = player.Player(
            self.media_action, lambda ms: self.link.request({"t": "media_seek", "ms": ms}),
            lambda v: self.later("pvol", lambda: self.link.request({"t": "media_vol", "v": v}), 120),
            Cover, self.settings, lambda: save_settings(self.settings), icon_button)
        self.player.set_vexpand(True)
        self.player.update(self.ph["media"] if self.ph["online"] else None, self.media_now)
        return self.player

    @staticmethod
    def pill_button(icon, label, cb, classes):
        """A square icon button; its name shows as a tooltip and to screen readers."""
        b = Gtk.Button(icon_name=icon, css_classes=classes, tooltip_text=label)
        b.update_property([Gtk.AccessibleProperty.LABEL], [label])
        b.connect("clicked", lambda *_: cb())
        return b

    @staticmethod
    def card(title, icon, go=None):
        c = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["pcard"])
        head = Gtk.Box(spacing=8, css_classes=["tile-head"])
        head.append(Gtk.Image(icon_name=icon))
        head.append(Gtk.Label(label=title, xalign=0, hexpand=True))
        if go:
            head.append(icon_button("ph-arrows-out-simple-symbolic", f"Open {title} full size", go,
                                    ("flat", "circular", "go")))
        c.append(head)
        return c

    @staticmethod
    def chip(label, cb, toggle=False, icon=None):
        b = Gtk.ToggleButton(css_classes=["chip"]) if toggle else Gtk.Button(css_classes=["chip"])
        if icon:
            b.set_child(Adw.ButtonContent(icon_name=icon, label=label))
        else:
            b.set_label(label)
        b.connect("toggled" if toggle else "clicked", lambda w: cb(w.get_active()) if toggle else cb())
        return b

    @staticmethod
    def meter(title):
        """A labelled thin bar: title on the left, the numbers in mono on the right."""
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7, margin_top=12)
        row = Gtk.Box()
        row.append(Gtk.Label(label=title, xalign=0, hexpand=True))
        box.val = Gtk.Label(css_classes=["mono", "sub", "small"])
        row.append(box.val)
        box.bar = Gtk.ProgressBar(css_classes=["meter"])
        box.append(row)
        box.append(box.bar)
        return box

    @staticmethod
    def segmented(options, cb):
        """[(key, label, icon)] -> a row of grouped toggles; cb(key) when the user picks one."""
        box = live.Glide(9, .13, css_classes=["seg"], homogeneous=True)
        box.buttons, first = {}, None
        for key, label, icon in options:
            b = Gtk.ToggleButton(css_classes=["segb"])
            b.set_child(Adw.ButtonContent(icon_name=icon, label=label) if icon else Gtk.Label(label=label))
            if first:
                b.set_group(first)
            first = first or b
            b.connect("toggled", lambda w, k=key: w.get_active() and not box.syncing and cb(k))
            box.buttons[key] = b
            box.add(b)
        box.syncing = False

        def select(key):
            box.syncing = True
            if key in box.buttons:
                box.buttons[key].set_active(True)
            box.syncing = False
        box.select = select
        return box

    @staticmethod
    def pop_card(title, icon, main, more, side=None):
        """A hover card (hover.py): `main` shows while closed, `more` fades in as it stretches open."""
        head = Gtk.Box(spacing=8, css_classes=["tile-head"])
        head.append(Gtk.Image(icon_name=icon))
        head.append(Gtk.Label(label=title, xalign=0, hexpand=True))
        if side:
            head.append(side)
        top = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        top.append(head)
        for w in main:
            top.append(w)
        rest = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=14)
        for w in more:
            rest.append(w)
        return hover.Card(top, rest)

    def clip_card(self):
        self.clip_first = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_top=8)
        self.clip_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        foot = Gtk.Box(spacing=8)
        foot.append(Gtk.Label(label="click to copy here · the arrow sends it to the phone", xalign=0, hexpand=True,
                              css_classes=["faint", "small"], ellipsize=3))
        foot.append(self.chip("Clear", lambda: self.ask({"t": "clip_clear"}, "Clipboard history cleared")))
        side = icon_button("ph-paper-plane-tilt-symbolic", "Send this computer's clipboard to the phone", self.send_clipboard)
        return self.pop_card("Clipboard", "ph-clipboard-text-symbolic", [self.clip_first], [self.clip_box, foot], side)

    def battery_card(self):
        num = Gtk.Box(margin_top=6)
        self.bat_big = Gtk.Label(css_classes=["big"])
        num.append(self.bat_big)
        num.append(Gtk.Label(label="%", css_classes=["unit"], valign=Gtk.Align.END, margin_bottom=7, margin_start=3))
        self.spark = Gtk.Box(spacing=4, homogeneous=True, height_request=34, width_request=92, hexpand=True,
                             halign=Gtk.Align.END, valign=Gtk.Align.END, margin_start=18, margin_bottom=8)
        num.append(self.spark)
        self.bat_sub = Gtk.Label(xalign=0, css_classes=["sub", "small"], ellipsize=3)
        self.bat_left = Gtk.Label(css_classes=["faint", "small", "mono"], ellipsize=3)
        self.bat_chart = details.Chart(LOOK, 118)
        self.bat_log, self.bat_log_at = [], 0.0
        stats = Gtk.Box(spacing=8, homogeneous=True)
        self.bat_stats = {}
        for key, title in (("health", "Health"), ("temp", "Temperature"), ("cycles", "Charge cycles")):
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, css_classes=["minitile"])
            box.append(Gtk.Label(label=title, xalign=0, css_classes=["faint", "small"]))
            self.bat_stats[key] = Gtk.Label(xalign=0, css_classes=["mono"])
            box.append(self.bat_stats[key])
            stats.append(box)
        saver = Gtk.Box(spacing=10, css_classes=["minitile"])
        saver.append(Gtk.Image(icon_name="ph-leaf-symbolic"))
        words = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        words.append(Gtk.Label(label="Battery saver on the phone", xalign=0))
        words.append(Gtk.Label(label="Dims the phone and pauses what runs in the background", xalign=0,
                               css_classes=["faint", "small"], ellipsize=3))
        saver.append(words)
        self.saver_sw = Gtk.Switch(valign=Gtk.Align.CENTER)
        self.saver_sw.connect("notify::active", lambda w, _p: self.set_saver(w.get_active()))
        saver.append(self.saver_sw)
        chips = Gtk.Box(spacing=8)
        self.bat_hi = self.chip("Tell me at 80%", lambda on: self.save("bat_hi", on), toggle=True)
        self.bat_lo = self.chip("at 20%", lambda on: self.save("bat_lo", on), toggle=True)
        self.bat_hi.set_active(self.settings.get("bat_hi", False))
        self.bat_lo.set_active(self.settings.get("bat_lo", False))
        self.bat_hi.set_tooltip_text("A notification here when the phone reaches 80% while charging")
        self.bat_lo.set_tooltip_text("A notification here when the phone drops to 20%")
        chips.append(self.bat_hi)
        chips.append(self.bat_lo)
        return self.pop_card("Battery", "ph-battery-medium-symbolic", [num, self.bat_sub],
                             [self.bat_chart, stats, saver, chips], self.bat_left)

    def fetch_bat_log(self):
        if time.monotonic() - self.bat_log_at > 60 and self.ph["online"]:
            self.bat_log_at = time.monotonic()
            self.link.request({"t": "battery_log"}, lambda r: r.get("ok") and (
                setattr(self, "bat_log", details.clean_log(r.get("log"))), self.refresh_cards()))

    def set_saver(self, on):
        if self.syncing or bool(self.pstats.get("saver")) == on:
            return
        self.pstats["saver"] = on
        self.refresh_cards()  # the shortcut and the battery card's switch say the same

        def done(r):
            if not r.get("ok") or r.get("asked"):
                self.toast(r.get("msg") or "The phone couldn't change battery saver")
            GLib.timeout_add(600, lambda: self.poll_phone(force=True) and False)
        self.link.request({"t": "saver", "on": on}, done)

    def sound_card(self):
        self.ringer = self.segmented([(k, "Ring" if k == "normal" else k.title(), icon) for k, icon in RINGERS.items()],
                                     lambda k: self.phone_set({"t": "ringer", "mode": k}, "ringer", k))
        self.ringer.set_margin_top(10)
        self.vols = {}
        rows = []
        for key, name, icon, _hint in details.STREAMS:
            row = Gtk.Box(spacing=10, margin_top=10 if key == "media" else 0)
            row.append(Gtk.Image(icon_name=icon, css_classes=["sub"], tooltip_text=name, valign=Gtk.Align.END, margin_bottom=2))
            if key != "media":
                row.append(Gtk.Label(label=name, xalign=0, width_chars=12, css_classes=["small"], valign=Gtk.Align.END))
            row.scale = live.Wave(lambda: details.tone(LOOK, "acc"), 30 if key == "media" else 24)
            row.scale.set_range(0, 100)
            row.scale.connect("change-value", lambda _s, _t, v, k=key: self.set_stream_vol(k, v) or False)
            row.append(row.scale)
            row.pct = Gtk.Label(css_classes=["mono", "sub", "small"], width_chars=4, xalign=1, valign=Gtk.Align.END)
            row.append(row.pct)
            self.vols[key] = row
            rows.append(row)
        self.vol = self.vols["media"].scale
        dnd = Gtk.Box(spacing=10)
        self.dnd = Gtk.Switch(valign=Gtk.Align.CENTER)
        self.dnd.connect("notify::active", lambda b, _p: self.syncing or self.phone_set(
            {"t": "dnd", "on": b.get_active()}, "dnd", b.get_active()))
        dnd.append(Gtk.Image(icon_name="ph-moon-symbolic", css_classes=["sub"]))
        dnd.append(Gtk.Label(label="Do not disturb", xalign=0, hexpand=True))
        dnd.append(self.dnd)
        self.ring_hint = Gtk.Label(css_classes=["faint", "small"])
        return self.pop_card("Sound", "ph-speaker-high-symbolic", [self.ringer, rows[0]], rows[1:] + [dnd], self.ring_hint)

    def set_stream_vol(self, key, v):
        if key == "media":
            return self.set_phone_vol(v)
        v = int(max(0, min(100, v)))
        self.vols[key].pct.set_label(f"{v}%")
        self.touched["vol_" + key] = GLib.get_monotonic_time()

        def done(r):
            if r.get("ok"):
                self.pstats.setdefault("volumes", {})[key] = v
                return
            self.toast(r.get("msg") or "The phone couldn't change that volume")
            self.touched.pop("vol_" + key, None)  # show the phone's real level again
            self.poll_phone(force=True)
        self.later("vol_" + key, lambda: self.link.request({"t": "stream_vol", "stream": key, "v": v}, done), 120)

    def storage_card(self):
        c = self.card("Storage & memory", "ph-hard-drives-symbolic", lambda: self.focus("storage"))
        self.m_store, self.m_ram = self.meter("Storage"), self.meter("RAM")
        c.append(self.m_store)
        c.append(self.m_ram)
        self.st_hint = Gtk.Label(label="click to make room on the phone", xalign=0, css_classes=["faint", "small"], margin_top=10)
        c.append(self.st_hint)
        self.st_card = c
        return c

    def network_card(self):
        self.net_big = Gtk.Label(xalign=0, css_classes=["lbig", "mono"], margin_top=6, ellipsize=3)
        self.net_sub = Gtk.Label(xalign=0, css_classes=["sub", "small"], ellipsize=3)
        self.net_rate = Gtk.Label(xalign=0, css_classes=["mono", "small"], margin_top=6)
        self.wifi_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.wifi_note = Gtk.Label(xalign=0, wrap=True, css_classes=["faint", "small"], label="Looking for networks…")
        self.wifi_asking = ""
        chips = Gtk.Box(spacing=8)
        chips.append(self.chip("Mobile data", lambda: self.ask({"t": "net_panel"}, then=lambda r: self.toast(
            r.get("msg") or "Switch it on the phone")), icon="ph-cell-signal-high-symbolic"))
        chips.append(self.chip("Hotspot", lambda: self.hotspot(True), icon="ph-broadcast-symbolic"))
        chips.append(self.chip("Copy IP", self.copy_ip, icon="ph-copy-symbolic"))
        return self.pop_card("Network", "ph-wifi-high-symbolic", [self.net_big, self.net_sub, self.net_rate],
                             [Gtk.Label(label="Networks the phone can see", xalign=0, css_classes=["faint", "small"]),
                              self.wifi_box, self.wifi_note, chips])

    def scan_wifi(self):
        if not self.wifi_box.get_first_child():
            self.wifi_note.set_label("Looking for networks…" if self.ph["online"] else "Connect the phone to see its networks")
            self.wifi_note.set_visible(True)
        if self.ph["online"]:
            self.link.request({"t": "wifi_scan"}, self.render_wifi)

    def render_wifi(self, r):
        box = self.wifi_box
        while (c := box.get_first_child()):
            box.remove(c)
        nets = r.get("nets") or [] if r.get("ok") else []
        self.wifi_note.set_label("" if nets else r.get("msg") or "No networks found")
        self.wifi_note.set_visible(not nets)
        if r.get("fix") == "location":
            b = self.chip("Allow on the phone", lambda: self.ask({"t": "wifi_allow"}, "Allow Location on the phone"))
            b.set_halign(Gtk.Align.START)
            box.append(b)
        bars = ("none", "low", "medium", "high", "full")
        for n in nets[:6]:
            b = Gtk.Button(css_classes=["flat", "listrow"])
            row = Gtk.Box(spacing=10)
            row.append(Gtk.Image(icon_name=f"ph-cell-signal-{bars[max(0, min(4, n.get('level', 0)))]}-symbolic"))
            row.append(Gtk.Label(label=n.get("ssid", ""), xalign=0, hexpand=True, ellipsize=3))
            asking = self.wifi_asking == n.get("ssid")
            if asking:
                row.append(Gtk.Label(label="asking the phone…", css_classes=["faint", "small"]))
            if n.get("secure"):
                row.append(Gtk.Image(icon_name="ph-lock-symbolic", css_classes=["faint"]))
            if n.get("now"):
                row.append(Gtk.Image(icon_name="ph-check-symbolic", css_classes=["acc-ink"]))
            b.set_child(row)
            b.set_tooltip_text("Connected" if n.get("now") else f"Move the phone to {n.get('ssid')}")
            if not n.get("now"):
                b.connect("clicked", lambda _b, ssid=n.get("ssid"): self.pick_wifi(ssid, r))
            box.append(b)

    def pick_wifi(self, ssid, last):
        self.wifi_asking = ssid
        self.render_wifi(last)

        def done(r):
            self.toast(r.get("msg") or "The phone couldn't do that")
            GLib.timeout_add_seconds(4, lambda: (setattr(self, "wifi_asking", ""), self.scan_wifi()) and False)
        self.link.request({"t": "wifi_pick", "ssid": ssid}, done)

    def media_card(self):
        self.md_tint = Tint()
        c = Gtk.Overlay(child=self.md_tint, css_classes=["pcard", "media"], overflow=Gtk.Overflow.HIDDEN)
        body = self.md_body = Gtk.Box(spacing=18, margin_top=16, margin_bottom=16, margin_start=16, margin_end=18)
        self.art = Wall(124, 124)
        art = Gtk.Box(css_classes=["artbox"], overflow=Gtk.Overflow.HIDDEN, valign=Gtk.Align.CENTER)
        art.append(self.art)
        body.append(art)
        mid = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
        top = Gtk.Box(spacing=8)
        self.md_src = Gtk.Label(xalign=0, css_classes=["sub", "small"], ellipsize=3, hexpand=True)
        top.append(self.md_src)
        self.md_eq = Eq()
        top.append(self.md_eq)
        self.md_title = Gtk.Label(xalign=0, css_classes=["np-title"], ellipsize=3, margin_top=2)
        self.md_artist = Gtk.Label(xalign=0, css_classes=["sub"], ellipsize=3)
        # the words being sung: the line before, this one, the next; each new line slides up
        self.ly_stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.SLIDE_UP, transition_duration=320,
                                  margin_top=10, vhomogeneous=True)
        self.ly_pages = []
        for name in ("a", "b"):
            page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            page.lines = [Gtk.Label(xalign=0, ellipsize=3, css_classes=["lyric", c]) for c in ("was", "now", "next")]
            for lab in page.lines:
                page.append(lab)
            self.ly_stack.add_named(page, name)
            self.ly_pages.append(page)
        self.ly_off = Gtk.Box(spacing=8, margin_top=10)
        self.ly_off.append(Gtk.Label(label="Lyrics are off. They come from lrclib.net, so the song's name leaves "
                                     "this computer", xalign=0, wrap=True, hexpand=True, css_classes=["faint", "small"]))
        self.ly_off.append(self.chip("Show lyrics", lambda: (self.save("lyrics", True), self.refresh_media())))
        self.ly_song, self.ly_lines, self.ly_at = None, [], -2
        seek = Gtk.Box(spacing=10, margin_top=10)
        self.md_t0 = Gtk.Label(css_classes=["mono", "sub", "small"])
        self.md_pos = Gtk.Scale(draw_value=False, hexpand=True, css_classes=["thin", "acc"])
        self.md_pos.set_range(0, 1)
        self.md_pos.connect("change-value", self.on_seek)
        self.md_t1 = Gtk.Label(css_classes=["mono", "sub", "small"])
        for w in (self.md_t0, self.md_pos, self.md_t1):
            seek.append(w)
        for w in (top, self.md_title, self.md_artist, self.ly_stack, self.ly_off, seek):
            mid.append(w)
        body.append(mid)
        ctl = Gtk.Box(spacing=10, halign=Gtk.Align.CENTER)
        self.md_btns = [icon_button("ph-skip-back-fill-symbolic", "Previous", lambda: self.media_action("Previous")),
                        icon_button("ph-play-fill-symbolic", "Play or pause", lambda: self.media_action("PlayPause"),
                                    ("pp",)),
                        icon_button("ph-skip-forward-fill-symbolic", "Next", lambda: self.media_action("Next"))]
        for b in self.md_btns:
            ctl.append(b)
        key = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER, margin_top=12,
                      tooltip_text="Press Space to play or pause (unless you're typing)")
        key.append(Gtk.Label(label="Space", css_classes=["keycap"]))
        key.append(Gtk.Label(label="play / pause", css_classes=["faint", "small"]))
        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
        side.append(ctl)
        side.append(key)
        body.append(side)
        c.add_overlay(body)
        c.set_measure_overlay(body, True)
        self.md_card = c
        return c

    PICKUP_ICONS = {"web": "ph-link-symbolic", "video": "ph-play-circle-symbolic", "music": "ph-music-notes-symbolic",
                    "map": "ph-compass-symbolic", "file": "ph-file-symbolic"}
    PICKUP_EMPTY = "Play something or copy a link on the phone: it shows up here, ready to go on with on this computer"

    def pickup_card(self):
        """Pick up here: what you were just doing on the phone (a page, a video at its second, a route), one click
        away from going on with it on this computer."""
        c = self.card("Pick up here", "ph-arrows-left-right-symbolic")
        c.get_first_child().append(Gtk.Label(label="what you were just doing on the phone", css_classes=["faint", "small"]))
        self.pickup_box = Gtk.Box(spacing=10, homogeneous=True, margin_top=10)
        self.pickup_note = Gtk.Label(xalign=0, wrap=True, margin_top=10, css_classes=["faint", "small"],
                                     label=self.PICKUP_EMPTY)
        c.append(self.pickup_box)
        c.append(self.pickup_note)
        self.pickup_card_box, self.pickup_seen = c, None
        return c

    def load_pickup(self):
        if self.ph["online"]:
            self.link.request({"t": "pickup"}, self.render_pickup)  # orbitd builds it from what the phone sent

    def render_pickup(self, r):
        items = (r.get("items") or [])[:3] if r.get("ok") else []
        key = json.dumps([items, r.get("msg")], sort_keys=True)
        if key == self.pickup_seen:
            return  # nothing new: keep the buttons where the pointer is
        self.pickup_seen = key
        box = self.pickup_box
        while (c := box.get_first_child()):
            box.remove(c)
        for i, it in enumerate(items):
            tile = Gtk.Box(spacing=9, css_classes=["minitile", "pickup"])
            tile.append(Gtk.Image(icon_name=self.PICKUP_ICONS.get(it.get("kind"), "ph-arrow-square-out-symbolic"),
                                  pixel_size=20, valign=Gtk.Align.CENTER, css_classes=["acc-ink"] if i == 0 else ["sub"]))
            words = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
            words.append(Gtk.Label(label=it.get("title") or it.get("url", ""), xalign=0, ellipsize=3, css_classes=["who"]))
            sub = " · ".join(x for x in (it.get("app", ""), it.get("sub", ""),
                                         when(it["time"]) if it.get("time") else "") if x)
            words.append(Gtk.Label(label=sub, xalign=0, ellipsize=3, css_classes=["faint", "small"]))
            tile.append(words)
            go = Gtk.Button(icon_name="ph-arrow-square-out-symbolic", valign=Gtk.Align.CENTER,
                            css_classes=["sq", "small-sq"] + (["primary"] if i == 0 else []),
                            tooltip_text="Go on with it here")
            go.update_property([Gtk.AccessibleProperty.LABEL], [f"Open {it.get('title', '')} here"])
            go.connect("clicked", lambda _b, u=it.get("url", ""): self.pick_up(u))
            tile.append(go)
            box.append(tile)
        box.set_visible(bool(items))
        msg = r.get("msg") or ("" if items else self.PICKUP_EMPTY)
        self.pickup_note.set_label(msg)
        self.pickup_note.set_visible(bool(msg))

    def pick_up(self, url):
        # only web links leave this app: the phone's word is not trusted to start programs here
        if not url.startswith(("https://", "http://")):
            return self.toast("That one can't be opened here")
        try:
            Gio.AppInfo.launch_default_for_uri(url, None)
        except GLib.Error as e:
            self.toast(f"Couldn't open it: {e.message}")

    def build_board(self):
        """The whiteboard: everyone draws at once, from here, the phones' Board, or a pen (desktop/board.py)."""
        import board
        self.board = board.Board(lambda m, cb=None: self.link.request(m, cb), self.toast, lambda: not Adw.StyleManager.get_default().get_dark())
        return self.board

    def build_screens(self):
        """Second screens and mirroring in one place: this computer extended onto another device, a device shown
        here, and where the other screen sits on the desk."""
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, margin_top=26, margin_bottom=26,
                       margin_start=30, margin_end=30)
        head = Gtk.Box(spacing=8, css_classes=["colhead"], margin_bottom=4)
        head.append(Gtk.Label(label="Screens"))
        head.append(Gtk.Separator(hexpand=True, valign=Gtk.Align.CENTER))
        head.append(Gtk.Label(label="a phone or tablet beside this computer, as a monitor or a mirror", css_classes=["faint"]))
        page.append(head)
        cards = Gtk.Box(spacing=14, homogeneous=True)
        # 1. extend: the other device becomes a monitor of this computer
        ext = self.card("Extend this computer", "ph-monitor-symbolic")
        ext.append(Gtk.Label(label="The other screen becomes a second monitor: drag windows onto it", xalign=0,
                             wrap=True, css_classes=["sub", "small"], margin_top=6))
        row = Gtk.Box(margin_top=12)
        row.append(Gtk.Label(label="Second screen", xalign=0, hexpand=True, css_classes=["who"]))
        self.screen_switch = Gtk.Switch(valign=Gtk.Align.CENTER)
        self.screen_switch.connect("notify::active", self.on_screen_switch)
        row.append(self.screen_switch)
        ext.append(row)
        self.second_setup = Gtk.Box(spacing=10, margin_top=12, visible=False)  # Windows, once
        words = Gtk.Label(label="Windows needs a small screen driver first (free, 190 KB)", xalign=0, wrap=True, hexpand=True, css_classes=["sub", "small"])
        go = Gtk.Button(label="Set it up", css_classes=["btn", "primary"], valign=Gtk.Align.CENTER)

        def set_up(_b):
            go.set_sensitive(False)

            def work():
                ok, msg = system.add_second_screen(lambda t: GLib.idle_add(words.set_label, t))
                GLib.idle_add(lambda: (go.set_sensitive(True), words.set_label("Windows needs a small screen driver first (free, 190 KB)"),
                                       self.second_setup.set_visible(not ok), self.toast(msg)) and False)
            threading.Thread(target=work, daemon=True).start()
        go.connect("clicked", set_up)
        self.second_setup.append(words)
        self.second_setup.append(go)
        ext.append(self.second_setup)
        if WIN:
            threading.Thread(target=lambda: system.second_there() or GLib.idle_add(self.second_setup.set_visible, True), daemon=True).start()
        row = Gtk.Box(spacing=10, margin_top=12)
        row.append(Gtk.Label(label="Text size", xalign=0, hexpand=True, css_classes=["sub", "small"]))
        self.text_size = self.segmented((("S", "S", None), ("M", "M", None), ("L", "L", None)),
                                        lambda k: self.set_layout(text=k))
        self.text_size.set_size_request(140, -1)
        row.append(self.text_size)
        ext.append(row)
        row.set_visible(not WIN)  # Windows sizes text itself, per screen
        self.orient = self.segmented((("portrait", "Portrait", "ph-device-mobile-symbolic"),
                                      ("landscape", "Landscape", "ph-device-mobile-camera-symbolic")),
                                     lambda k: self.set_layout(portrait=k == "portrait"))
        self.orient.set_margin_top(10)
        ext.append(self.orient)
        row = Gtk.Box(spacing=8, homogeneous=True, margin_top=10, vexpand=True, valign=Gtk.Align.END)
        for icon, label, tip, do in (("ph-terminal-window-symbolic", "Terminal", "Open a terminal on the other screen",
                                      "terminal"),
                                     ("ph-arrow-square-left-symbolic", "Move here", "Move the focused window there",
                                      "move")):
            b = Gtk.Button(css_classes=["btn", "wide"], tooltip_text=tip)
            b.set_child(Adw.ButtonContent(icon_name=icon, label=label))
            b.connect("clicked", lambda _b, d=do: self.screen_do(d))
            row.append(b)
        row.set_visible(not WIN)  # (Win+Shift+arrow moves windows there)
        ext.append(row)
        cards.append(ext)
        # 2. mirror: the phone's screen in a window here
        mir = self.card("Show the phone here", "ph-screencast-symbolic")
        mir.append(Gtk.Label(label="Its screen in a window on this computer: click, type and scroll with the mouse",
                             xalign=0, wrap=True, css_classes=["sub", "small"], margin_top=6))
        for title, opts, key in (("Picture", [(str(i), q[0], None) for i, q in enumerate(QUALITY)], "quality"),
                                 ("Smoothness", [(str(i), f"{f} fps", None) for i, f in enumerate(FPS)], "fps")):
            mir.append(Gtk.Label(label=title, xalign=0, css_classes=["sub", "small"], margin_top=12, margin_bottom=6))
            seg = self.segmented(opts, lambda k, key=key: self.save(key, int(k)))
            seg.select(str(self.settings[key]))
            mir.append(seg)
        go = Gtk.Button(css_classes=["btn", "primary"], margin_top=14, vexpand=True, valign=Gtk.Align.END)
        go.set_child(Adw.ButtonContent(icon_name="ph-screencast-symbolic", label="Mirror the phone"))
        go.connect("clicked", lambda *_: self.mirror())
        mir.append(go)
        cards.append(mir)
        # 3. the other way round: this computer seen on the phone (started from the phone)
        far = self.card("Show this computer on the phone", "ph-laptop-symbolic")
        far.append(Gtk.Label(label="Use this computer from the phone, even with the lid closed", xalign=0, wrap=True,
                             css_classes=["sub", "small"], margin_top=6))
        steps = Gtk.Label(xalign=0, wrap=True, css_classes=["small"], margin_top=12, use_markup=True,
                          label="On the phone: <b>Orbit Link</b> → <b>Home</b> → <b>Screen</b>.\n"
                                "Caffeine Mode keeps this computer awake while it is shut.")
        far.append(steps)
        far.append(Gtk.Label(label="Tablets work the same way as phones", xalign=0, css_classes=["faint", "small"],
                             vexpand=True, valign=Gtk.Align.END))
        cards.append(far)
        page.append(cards)
        desk = self.card("Where the other screen sits · drag it to its side of your desk, double-click to turn it",
                         "ph-desktop-symbolic")
        self.desk = Desk(self.on_desk_moved, self.on_desk_rotated)
        self.desk.set_vexpand(True)
        self.desk.set_margin_top(12)
        desk.append(self.desk)
        desk.set_vexpand(True)
        page.append(desk)
        return page

    def build_phone_mockup(self, width):
        """The phone you hold, drawn: its cut-out, corners and buttons follow its make and model (phones.py)."""
        self.mock_w = width
        self.wall_size = (width - 10, round((width - 10) * 20 / 9))
        screen = Gtk.Overlay(css_classes=["screen"], overflow=Gtk.Overflow.HIDDEN)
        self.ph_wall = Wall(*self.wall_size)
        screen.set_child(self.ph_wall)
        top = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        sb = Gtk.CenterBox(margin_top=12, margin_start=22, margin_end=22)
        self.ph_time = Gtk.Label(css_classes=["sb", "mono"])
        self.ph_small = Gtk.Label(css_classes=["sb"])
        sb.set_start_widget(self.ph_time)
        sb.set_end_widget(self.ph_small)
        top.append(sb)
        self.ph_clock = Gtk.Label(css_classes=["clock"], margin_top=60)
        self.ph_date = Gtk.Label(css_classes=["date"])
        top.append(self.ph_clock)
        top.append(self.ph_date)
        # notifications live on the drawn phone's lock screen, as on the real one; click one to open it
        self.notif_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_start=9, margin_end=9,
                                  margin_top=14, margin_bottom=6)
        top.append(Gtk.ScrolledWindow(child=self.notif_list, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER,
                                      css_classes=["pnotes"]))
        self.ph_bar = Gtk.Box(css_classes=["home-bar"], halign=Gtk.Align.CENTER, margin_bottom=9)
        top.append(self.ph_bar)
        screen.add_overlay(top)
        self.ph_cut = Gtk.Box(css_classes=["cut"], halign=Gtk.Align.CENTER, valign=Gtk.Align.START, can_target=False)
        screen.add_overlay(self.ph_cut)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["phone", "mock"], valign=Gtk.Align.START)
        body.append(screen)
        self.ph_home = Gtk.Box(css_classes=["home-key"], halign=Gtk.Align.CENTER, visible=False)  # iPhone SE
        body.append(self.ph_home)
        # the buttons on each edge, where the real ones are
        self.keys = {"left": Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.START),
                     "right": Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.START)}
        phone = Gtk.Box(valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER, tooltip_text="Your devices")
        phone.append(self.keys["left"])
        phone.append(body)
        phone.append(self.keys["right"])
        self.ph_body = body
        self.mock_css = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), self.mock_css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
        self.mock_key = None
        self.apply_design()
        tap = Gtk.GestureClick()  # notifications on the screen are buttons, so they still take their own clicks
        tap.connect("released", lambda *_: self.open_orbit())
        phone.add_controller(tap)
        phone.set_cursor(Gdk.Cursor.new_from_name("pointer"))
        self.load_wallpaper()
        # the phone sends its wallpaper whenever it changes; orbitd writes it here
        self.wall_mon = Gio.File.new_for_path(WALLPAPER).monitor_file(Gio.FileMonitorFlags.WATCH_MOVES, None)
        self.wall_mon.connect("changed", lambda *_: self.later("wall", self.load_wallpaper, 400))
        self.tick_clock()
        return phone

    def apply_design(self):
        """Redraws the phone's front when the phone shown changes (maker and model, or its paired name)."""
        info = self.ph.get("info") or {}
        key = (info.get("maker", ""), info.get("model", "") or self.ph.get("name", ""))
        if key == self.mock_key:
            return
        self.mock_key = key
        d = phones.design(*key)
        w = self.mock_w
        sw = w - 10
        sh = round(sw * d["ratio"])
        self.wall_size = (sw, sh)
        self.ph_wall.w, self.ph_wall.h = sw, sh
        self.ph_wall.queue_resize()
        if hasattr(self, "ph_clock"):
            self.load_wallpaper()
        r = round(d["corner"] * w)
        bezel = round(w * 0.2) if d["home"] else 5  # iPhone SE: wide bezels above and below the screen
        key = round(w * 0.15)
        self.mock_css.load_from_string(
            f".phone.mock {{ border-radius: {r}px; padding: {bezel}px 5px {0 if d['home'] else bezel}px; "
            f"box-shadow: 0 0 0 1.5px {d['rim']}, 0 24px 40px -18px alpha(black, 0.55); }}"
            f".phone.mock .screen {{ border-radius: {max(4, r - 5) if not d['home'] else 3}px; }}"
            f".phone.mock .home-key {{ min-width: {key}px; min-height: {key}px; "
            f"margin: {(bezel - key) // 2}px 0 {bezel - key - (bezel - key) // 2}px; }}")
        cut = self.ph_cut
        cut.set_visible(d["cut"] != "none")
        cut.set_css_classes(["cut", d["cut"]])
        size = {"island": (round(sw * 0.3), 22, 9), "notch": (round(sw * 0.44), 25, 0), "waterdrop": (22, 15, 0),
                "hole": (10, 10, 12), "hole-left": (10, 10, 12)}.get(d["cut"], (0, 0, 0))
        cut.set_size_request(size[0], size[1])
        cut.set_margin_top(size[2])
        cut.set_halign(Gtk.Align.START if d["cut"] == "hole-left" else Gtk.Align.CENTER)
        cut.set_margin_start(20 if d["cut"] == "hole-left" else 0)
        self.ph_time.set_margin_start(26 if d["cut"] == "hole-left" else 0)
        self.ph_home.set_visible(d["home"])
        self.ph_bar.set_visible(not d["home"])
        h = sh + 2 * bezel
        for side in ("left", "right"):
            box = self.keys[side]
            while (c := box.get_first_child()):
                box.remove(c)
            y = 0
            for at, length in d[side]:
                k = Gtk.Box(css_classes=["phone-key", side], height_request=round(length * h))
                k.set_margin_top(max(0, round(at * h) - y))
                y = round(at * h) + round(length * h)
                box.append(k)

    def orbit_texture(self, path):
        """A wallpaper as a texture for the orbit menu; decoded once per file version."""
        try:
            key = (path, os.stat(path).st_mtime)
        except (OSError, TypeError):
            return None
        if key not in self.orbit_textures:
            try:
                pix = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, 480, 480, True)  # the menu draws them small
                self.orbit_textures = {key: Gdk.Texture.new_for_pixbuf(pix)} | {
                    k: v for k, v in self.orbit_textures.items() if k[0] != path}
            except GLib.Error:
                return None
        return self.orbit_textures[key]

    def orbit_devices(self):
        """The sun is this computer, the device in your hand; the phone shown here comes first among the
        planets, then the other phones paired before."""
        ph = self.ph
        me = tidy_name(ph["name"]) or "Phone"
        current = {"name": me, "kind": "phone", "online": bool(ph["online"]), "design": phones.design(*self.mock_key),
                   "status": self.h_state.get_label(), "screen": self.orbit_texture(WALLPAPER)}
        host = {"name": GLib.get_host_name(), "online": True, "status": "this computer",
                "kind": "laptop" if place.is_laptop() else "desktop",
                "screen": self.orbit_texture(self.lap_wall) if self.lap_wall else None}
        try:
            with open(DEVICES) as f:
                paired = json.load(f)
        except (OSError, ValueError):
            paired = {}
        others = []
        live = getattr(self, "connected", {})
        for key, d in sorted(paired.items(), key=lambda kv: -kv[1].get("last_seen", 0)):
            pid = key[:12]  # the service's id for a phone: the start of its key in devices.json
            if pid == getattr(self, "cur_phone", None) or (pid not in live and tidy_name(d.get("name", "Phone")) == me):
                continue
            name = tidy_name(d.get("name", "Phone"))
            if pid in live:
                bat = live[pid].get("battery", -1)
                status = f"online · {bat}% · click to show" if bat >= 0 else "online · click to show"
                others.append({"name": name, "kind": "phone", "online": True, "status": status, "id": pid,
                               "design": phones.design("", d.get("name", ""))})
                continue
            seen = time.strftime("%d %b", time.localtime(d.get("last_seen", 0)))
            others.append({"name": name, "kind": "phone", "online": False, "status": f"away · last seen {seen}",
                           "design": phones.design("", d.get("name", ""))})
        return host, [current] + others

    def open_orbit(self):
        if self.orbit_menu.is_open:
            return
        current, others = self.orbit_devices()
        self.orbit_menu.pal = orbitmenu.palette(LOOK, Adw.StyleManager.get_default().get_dark())
        ok, b = self.ph_body.compute_bounds(self.orbit_menu)
        if not ok:
            return
        scale = b.get_width() / orbitmenu.SIZE["phone"][0]
        self.ph_body.get_parent().set_opacity(0)  # the drawn phone lifts off the page into the menu
        self.orbit_menu.open(others, current, (b.get_x() + b.get_width() / 2, b.get_y() + b.get_height() / 2, scale),
                             from_planet=0)

    def orbit_chosen(self, d):
        self.ph_body.get_parent().set_opacity(1)
        if not d:
            return
        if d.get("id"):  # another connected phone: show it here
            self.link.request({"t": "use_phone", "phone": d["id"]})
        elif d.get("online"):
            self.toast(f"{d['name']} is the phone shown here")
        else:
            self.toast(f"{d['name']} isn't connected. Open Orbit Link on it to connect")

    def load_wallpaper(self):
        self.ph_wall.set_paintable(Cover(WALLPAPER, *self.wall_size))
        if hasattr(self, "wall_note"):
            self.wall_note.set_visible(os.path.exists(WALLPAPER) and not self.short)
        if hasattr(self, "vols"):
            self.set_wash()

    def tick_clock(self):
        now = GLib.DateTime.new_now_local()
        self.ph_clock.set_label(now.format("%H:%M"))
        self.ph_time.set_label(now.format("%H:%M"))
        self.ph_date.set_label(now.format("%A, %-d %B"))
        return True

    def refresh_status(self):
        self.apply_design()
        ph, info = self.ph, self.ph["info"]
        reachable = bool(ph["online"])
        name = tidy_name(ph["name"]) or "Phone"
        self.banner.set_title(place.OFF if not self.daemon_up else "Phone not connected. Open Orbit Link on the phone, on the same Wi-Fi")
        self.show_banner()
        self.live_dot.set_css_classes(["live-dot"] + ([] if reachable else ["off"]))
        self.pill_label.set_label(f"Live link · {ph['ip']}" if reachable else "No link")
        self.h_name.set_label(name)
        self.tick_clock()
        charge = info.get("battery", -1) if reachable else -1
        net, bars = info.get("net") or "", info.get("signal", -1)
        self.ph_small.set_label(" · ".join(x for x in (net, f"{charge}%" if charge >= 0 else "") if x))
        parts = [f"{charge}%" if charge >= 0 else "", f"{net} {bars}/4" if net and bars >= 0 else net,
                 "Wi-Fi" if info.get("wifi") else ""]
        self.h_state.set_label(" · ".join(p for p in parts if p) if reachable else "not connected")
        if charge >= 0 and (not self.bat_hist or self.bat_hist[-1] != charge):
            self.bat_hist = (self.bat_hist + [charge])[-9:]
        self.refresh_cards()
        self.refresh_notifications()
        self.refresh_media()
        self.refresh_awake()

    # ---------- the phone's cards ----------
    def poll_phone(self, force=False):
        """Detailed phone numbers, asked for only while Home is on screen (the phone stays idle otherwise)."""
        if self.ph["online"] and (force or (self.is_visible() and self.stack.get_visible_child_name() == "home")):
            self.link.request({"t": "phone_stats"}, self.got_phone_stats)
            if getattr(self, "extras_tick", 0) % 5 == 0:  # every 15 s: what you were doing on the phone
                self.load_pickup()
            self.extras_tick = (getattr(self, "extras_tick", 0) + 1) % 40  # 40 x 3 s: new photos and calls
            if self.extras_tick == 0:
                self.load_extras()
        return True

    def got_phone_stats(self, r):
        if r.get("ok"):
            self.pstats = r
            self.refresh_cards()
            self.refresh_details()

    def refresh_details(self):
        """The open full-size page follows the same numbers as the cards."""
        for page in self.details.values():
            if page.get_mapped():
                page.refresh()

    def refresh_cards(self):
        on, p, info = self.ph["online"], self.pstats if self.ph["online"] else {}, self.ph["info"]
        charge = p.get("battery", info.get("battery", -1)) if on else -1
        self.bat_big.set_label(str(charge) if charge >= 0 else "–")
        sub = []
        if p.get("health"):
            sub.append(f"Health {p['health']}")
        if p.get("temp"):
            sub.append(f"{p['temp']:.0f} °C")
        if p.get("charging", info.get("charging")):
            sub.append(f"charging {p['watts']:.0f} W" if p.get("watts") else "charging")
        self.bat_sub.set_label(" · ".join(sub) if on else "Phone not connected")
        while (c := self.spark.get_first_child()):
            self.spark.remove(c)
        hist = [None] * (9 - len(self.bat_hist)) + self.bat_hist
        for i, v in enumerate(hist):
            self.spark.append(Gtk.Box(css_classes=["spark-bar"] + (["now"] if i == 8 and v is not None else []),
                                      valign=Gtk.Align.END, height_request=max(3, round(34 * (v or 0) / 100))))
        left = details.estimate(self.bat_log, time.time(), charge, bool(p.get("charging", info.get("charging"))),
                                p.get("full_in", -1)) if charge >= 0 else None
        self.bat_left.set_label((f"full in {details.fmt_dur(left)}" if p.get("charging") else
                                 f"{details.fmt_dur(left)} left") if left else "")
        self.bat_chart.set_model(details.battery_model(self.bat_log, time.time(), 24,
                                                       (charge, bool(p.get("charging"))) if charge >= 0 else None))
        cycles = p.get("cycles", -1)
        for key, text in (("health", p.get("health") or "–"), ("temp", f"{p['temp']:.0f} °C" if p.get("temp") else "–"),
                          ("cycles", str(cycles) if cycles is not None and cycles >= 0 else "–")):
            self.bat_stats[key].set_label(text)
        self.syncing = True
        if p:
            self.ringer.select(p.get("ringer"))
            self.dnd.set_active(bool(p.get("dnd")))
            self.torch.set_active(bool(p.get("torch")))
            self.saver_btn.set_active(bool(p.get("saver")))
            self.saver_sw.set_active(bool(p.get("saver")))
            vols, now = p.get("volumes") or {}, GLib.get_monotonic_time()
            for key, row in self.vols.items():
                v = p.get("vol", vols.get("media")) if key == "media" else vols.get(key)
                row.set_visible(key == "media" or key in vols)  # older phones send the media volume only
                if now - self.touched.get("vol" if key == "media" else "vol_" + key, 0) > 3_000_000:
                    row.scale.set_value(v or 0)
                    row.pct.set_label(f"{v}%" if v is not None else "–")
        self.syncing = False
        self.ring_hint.set_label({"normal": "rings", "vibrate": "buzzes", "silent": "silent"}.get(p.get("ringer"), ""))
        self.torch.get_parent().set_visible(p.get("has_torch", True))
        for w in (self.ringer, self.dnd, self.torch, self.saver_btn, self.saver_sw, *(r.scale for r in self.vols.values())):
            w.set_sensitive(bool(p))
        gb = lambda n: n / 1e9  # noqa: E731 -- phones count storage in decimal GB, like their own settings
        for m, used, total in ((self.m_store, p.get("storage_total", 0) - p.get("storage_free", 0), p.get("storage_total", 0)),
                               (self.m_ram, p.get("ram_total", 0) - p.get("ram_free", 0), p.get("ram_total", 0))):
            m.bar.set_fraction(used / total if total else 0)
            m.val.set_label(f"{gb(used):.0f} / {gb(total):.0f} GB" if total else "–")
        if not on:
            while (c := self.wifi_box.get_first_child()):  # another day's networks: no buttons that can't work
                self.wifi_box.remove(c)
            self.net_big.set_label("Offline")
            self.net_sub.set_label("Open Orbit Link on the phone")
            self.net_rate.set_label("")
            return
        wifi = p.get("wifi", bool(info.get("wifi")))
        self.net_big.set_label((p.get("ssid") or "Wi-Fi") if wifi else info.get("net") or "Mobile data")
        parts = ["Wi-Fi" if wifi and p.get("ssid") else "", f"{p['rssi']} dBm" if wifi and p.get("rssi") else "",
                 f"{info['net']} {info.get('signal', 0)}/4" if info.get("net") else "", self.ph["ip"]]
        self.net_sub.set_label(" · ".join(x for x in parts if x))
        self.net_rate.set_label(f"↓ {human_rate(p.get('rx', 0))}   ↑ {human_rate(p.get('tx', 0))}" if p else "")

    def phone_set(self, msg, key, value):
        if self.syncing:
            return
        self.pstats[key] = value

        def done(r):
            if not r.get("ok"):
                self.toast(r.get("msg") or "The phone couldn't do that")
            GLib.timeout_add(400, lambda: self.poll_phone(force=True) and False)
        self.link.request(msg, done)

    def set_phone_vol(self, v):
        v = int(max(0, min(100, v)))
        self.touched["vol"] = GLib.get_monotonic_time()
        self.vols["media"].pct.set_label(f"{v}%")
        self.pstats["vol"] = v
        self.later("vol", lambda: self.link.request({"t": "media_vol", "v": self.pstats["vol"]}), 120)

    def copy_ip(self):
        if self.ph["ip"]:
            Gdk.Display.get_default().get_clipboard().set(self.ph["ip"])
            self.toast(f"Copied {self.ph['ip']}")

    # ---------- notifications ----------
    def app_icon(self, n, size):
        icon = os.path.join(ICONS, os.path.basename(n.get("pkg", "")) + ".png")
        if n.get("pkg") and os.path.exists(icon):
            return Gtk.Image(file=icon, pixel_size=size, css_classes=["appicon"], valign=Gtk.Align.START)
        return Adw.Avatar(size=size, text=n.get("app") or "?", show_initials=True, valign=Gtk.Align.START)

    def notif_buttons(self, n, narrow=False):
        """An inline reply box when the app takes replies, then the app's own actions, then Dismiss.
        narrow: for the drawn phone, the reply gets its own row and the chips wrap."""
        if narrow:
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            wide = self.notif_buttons({**n, "reply": False})
            if n.get("reply"):
                e = Gtk.Entry(placeholder_text="Reply…", css_classes=["reply"],
                              primary_icon_name="ph-arrow-bend-up-left-symbolic")
                e.connect("activate", lambda w, k=n["key"]: self.send_reply(k, w))
                col.append(e)
            flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, column_spacing=5, row_spacing=5, max_children_per_line=3)
            while (c := wide.get_first_child()):
                wide.remove(c)
                c.get_child().set_ellipsize(Pango.EllipsizeMode.END)  # an app's long action never widens the phone
                flow.append(c)
            col.append(flow)
            return col
        box = Gtk.Box(spacing=8)
        if n.get("reply"):
            e = Gtk.Entry(placeholder_text="Reply…", css_classes=["reply"], hexpand=True,
                          primary_icon_name="ph-arrow-bend-up-left-symbolic")
            e.connect("activate", lambda w, k=n["key"]: self.send_reply(k, w))
            box.append(e)
        for i, label in enumerate(n.get("actions") or []):
            box.append(self.chip(label, lambda k=n["key"], i=i: self.ask({"t": "notif_action", "key": k, "index": i})))
        if n.get("clearable", True):
            box.append(self.chip("Dismiss", lambda k=n["key"]: self.ask({"t": "notif_dismiss", "key": k})))
        return box

    def send_reply(self, key, entry):
        text = entry.get_text().strip()
        if text:
            entry.set_sensitive(False)
            self.ask({"t": "notif_reply", "key": key, "text": text}, "Reply sent",
                     lambda r: (entry.set_sensitive(True), r.get("ok") and entry.set_text("")))

    def refresh_notifications(self):
        box = self.notif_list
        while (c := box.get_first_child()):
            box.remove(c)
        items = sorted(self.ph["notifs"].values(), key=lambda n: -n.get("time", 0))[:30]
        flat = lambda s: " ".join(str(s or "").split())  # noqa: E731
        first, seen = not hasattr(self, "notif_seen"), getattr(self, "notif_seen", set())
        self.notif_seen = {n["key"] for n in items}
        # the clock steps up and shrinks when there's something to read, like a real lock screen
        (self.ph_clock.add_css_class if items else self.ph_clock.remove_css_class)("small")
        self.ph_clock.set_margin_top(22 if items else 60)
        for n in items:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["pnote"])
            head = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            row = Gtk.Box(spacing=6)
            row.append(self.app_icon(n, 14))
            row.append(Gtk.Label(label=flat(n.get("app")), xalign=0, hexpand=True, ellipsize=3, css_classes=["papp"]))
            row.append(Gtk.Label(label=when(n["time"]) if n.get("time") else "", css_classes=["papp"]))
            head.append(row)
            head.append(Gtk.Label(label=flat(n.get("title") or n.get("app")), xalign=0, ellipsize=3, css_classes=["ptitle"]))
            opened = self.notif_open == n["key"]
            text = Gtk.Label(label=flat(n.get("text")), xalign=0, wrap=True, wrap_mode=2, ellipsize=0 if opened else 3,
                             lines=-1 if opened else 2, css_classes=["ptext"])
            head.append(text)
            card.append(head)
            more = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN, transition_duration=220,
                                reveal_child=opened)
            btns = self.notif_buttons(n, narrow=True)
            btns.set_margin_top(8)
            more.set_child(btns)
            card.append(more)
            click = Gtk.GestureClick()
            click.connect("released", lambda *_a, k=n["key"], m=more, t=text: self.toggle_notif(k, m, t))
            head.add_controller(click)
            head.set_cursor(Gdk.Cursor.new_from_name("pointer"))
            new = not first and n["key"] not in seen
            rev = Gtk.Revealer(child=card, transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN,
                               transition_duration=380, reveal_child=not new)
            box.append(rev)
            if new:  # arrives like on the phone: slides in from the top
                GLib.timeout_add(60, lambda r=rev: r.set_reveal_child(True) and False)

    def toggle_notif(self, key, more, text):
        self.notif_open = None if self.notif_open == key else key
        more.set_reveal_child(self.notif_open == key)
        text.set_lines(-1 if self.notif_open == key else 2)
        text.set_ellipsize(Pango.EllipsizeMode.NONE if self.notif_open == key else Pango.EllipsizeMode.END)

    # ---------- the left column: gallery, clipboard, calls, notes ----------
    @staticmethod
    def section(title, icon, children, extra=None):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        head = Gtk.Box(spacing=8, css_classes=["sechead"])
        head.append(Gtk.Image(icon_name=icon))
        head.append(Gtk.Label(label=title, xalign=0, hexpand=True))
        if extra:
            head.append(extra)
        box.append(head)
        for c in children:
            box.append(c)
        return box

    def load_extras(self):
        if not self.ph["online"]:
            return
        if self.gal_stack.get_visible_child_name() == "albums":
            self.link.request({"t": "albums"}, self.render_albums)
        elif self.gallery_count <= self.GALLERY_PAGE:  # don't yank the user back up while they browse
            self.load_gallery()

    GALLERY_PAGE = 18

    def load_gallery(self, more=False):
        """Pages of photos as you scroll; each photo shows once (ids are remembered)."""
        if more and (self.gallery_busy or self.gallery_done or not self.gallery_count):
            return
        self.gallery_busy = True
        album = self.gallery_album
        if album != self.gallery_shown:  # not the other album's photos under this one's name while it loads
            self.gallery_shown, self.gallery_count = album, 0
            while (c := self.gallery.get_first_child()):
                self.gallery.remove(c)
        if not self.gallery_count:
            self.gallery_note.set_label("Getting the photos…")
            self.gallery_note.set_visible(True)
        self.link.request({"t": "gallery", "n": self.GALLERY_PAGE, "offset": self.gallery_count if more else 0,
                           "album": album}, lambda r: album == self.gallery_album and self.render_gallery(r, append=more))

    def gal_view(self, key):
        """Photos: everything, newest first. Albums: the phone's albums with covers; one opens in place."""
        self.gal_seg.select(key)
        self.album_bar.set_visible(False)
        if key == "albums":
            self.gal_stack.set_transition_type(Gtk.StackTransitionType.SLIDE_RIGHT)
            self.gal_stack.set_visible_child_name("albums")
            self.link.request({"t": "albums"}, self.render_albums)
        else:
            self.gal_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
            self.gal_stack.set_visible_child_name("grid")
            if self.gallery_album or not self.gallery_count:
                self.gallery_album = ""
                self.load_gallery()

    def render_albums(self, r):
        while (c := self.album_grid.get_first_child()):
            self.album_grid.remove(c)
        if not r.get("ok"):
            self.album_grid.append(Gtk.Label(label=r.get("msg") or "Couldn't read albums", wrap=True, css_classes=["empty"]))
        if r.get("ok") and not r.get("albums"):
            self.album_grid.append(Gtk.Label(label="No albums on the phone yet", wrap=True, css_classes=["empty"]))
        for a in r.get("albums") or []:
            tile = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
            try:
                tex = Gdk.Texture.new_from_bytes(GLib.Bytes.new(base64.b64decode(a.get("cover") or "")))
                tile.append(Gtk.Picture(paintable=tex, content_fit=Gtk.ContentFit.COVER, can_shrink=True,
                                        height_request=118, css_classes=["thumb"], overflow=Gtk.Overflow.HIDDEN))
            except (GLib.Error, ValueError):
                tile.append(Gtk.Box(height_request=118, css_classes=["thumb", "empty-thumb"]))
            tile.append(Gtk.Label(label=a["name"], xalign=0, ellipsize=3, css_classes=["who"]))
            tile.append(Gtk.Label(label=f"{a['count']} photos", xalign=0, css_classes=["when"]))
            b = Gtk.Button(child=tile, css_classes=["flat", "thumbbtn"], tooltip_text=f"Open {a['name']}")
            b.connect("clicked", lambda _b, a=a: self.open_album(a))
            self.album_grid.append(b)

    def open_album(self, a):
        self.gallery_album = a["id"]
        self.album_title.set_label(f"{a['name']} · {a['count']}")
        self.album_bar.set_visible(True)
        self.gal_stack.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT)
        self.gal_stack.set_visible_child_name("grid")
        self.gallery_scroll.get_vadjustment().set_value(0)
        self.load_gallery()

    def render_gallery(self, r, append=False):
        self.gallery_busy = False
        if not append:
            self.gallery_count, self.gallery_ids, self.gallery_done = 0, set(), False
            while (c := self.gallery.get_first_child()):
                self.gallery.remove(c)
        photos = r.get("photos") or [] if r.get("ok") else []
        self.gallery_count += len(photos)
        fresh = [p for p in photos if p.get("id") not in self.gallery_ids]
        self.gallery_ids.update(p.get("id") for p in fresh)
        # a short page is the end; a page of only repeats means the phone can't page (older Orbit): stop
        self.gallery_done = len(photos) < self.GALLERY_PAGE or not fresh
        self.gallery_note.set_label("" if self.gallery_ids else r.get("msg") or "No photos yet")
        self.gallery_note.set_visible(not self.gallery_ids)
        photos = fresh
        if not self.gallery_done:  # not tall enough to scroll yet: fetch more until it is
            GLib.idle_add(lambda: self.gallery_scroll.get_vadjustment().get_upper()
                          <= self.gallery_scroll.get_vadjustment().get_page_size() + 40 and self.load_gallery(more=True) and False)
        for p in photos:
            try:
                tex = Gdk.Texture.new_from_bytes(GLib.Bytes.new(base64.b64decode(p["thumb"])))
            except (GLib.Error, ValueError, KeyError):
                continue
            pic = Gtk.Picture(paintable=tex, content_fit=Gtk.ContentFit.COVER, can_shrink=True, height_request=96,
                              css_classes=["thumb"], overflow=Gtk.Overflow.HIDDEN)
            btn = Gtk.Button(child=pic, css_classes=["thumbbtn", "flat"], tooltip_text=p.get("name", ""))
            btn.update_property([Gtk.AccessibleProperty.LABEL], [f"Open {p.get('name', 'photo')}"])
            path = os.path.join(DOWNLOADS, p.get("name", ""))
            if p.get("name") and os.path.exists(path):
                self.make_draggable(btn, path)
            btn.connect("clicked", lambda b, p=p: self.get_photo(b, p))
            self.gallery.append(btn)

    def get_photo(self, btn, p):
        path = getattr(btn, "path", None)
        if path and os.path.exists(path):
            return self.open_photo(btn, path)
        self.photo_wanted[p.get("name", "")] = btn
        self.ask({"t": "photo", "photo": p["id"]}, "Getting the photo from the phone…")

    def open_photo(self, btn, path):
        self.make_draggable(btn, path)
        Gio.AppInfo.launch_default_for_uri(Gio.File.new_for_path(path).get_uri(), None)

    @staticmethod
    def make_draggable(btn, path):
        if getattr(btn, "path", None):
            btn.path = path
            return
        btn.path = path
        drag = Gtk.DragSource(actions=Gdk.DragAction.COPY)
        drag.connect("prepare", lambda *_: Gdk.ContentProvider.new_for_bytes(
            "text/uri-list", GLib.Bytes.new((Gio.File.new_for_path(btn.path).get_uri() + "\r\n").encode())))
        btn.add_controller(drag)

    def render_clips(self):
        self.refresh_details()
        for box in (self.clip_first, self.clip_box):
            while (c := box.get_first_child()):
                box.remove(c)
        clips = self.ph.get("clips") or []
        if not clips:
            self.clip_first.append(Gtk.Label(label="Things you copy on the phone, or send from here, show up here",
                                             xalign=0, wrap=True, css_classes=["empty"]))
        for i, c in enumerate(clips[:7]):
            row = Gtk.Box(spacing=4)
            b = Gtk.Button(css_classes=["flat", "listrow"], hexpand=True, tooltip_text="Copy on this computer")
            inner = Gtk.Box(spacing=10)
            inner.append(Gtk.Image(icon_name="ph-device-mobile-symbolic" if c.get("from") == "phone" else "ph-laptop-symbolic",
                                   css_classes=["faint"]))
            inner.append(Gtk.Label(label=" ".join(c["text"].split())[:200], xalign=0, hexpand=True, ellipsize=3,
                                   lines=2, wrap=True, wrap_mode=2))
            inner.append(Gtk.Label(label=when(c.get("time", 0) * 1000), css_classes=["when"]))
            b.set_child(inner)
            b.connect("clicked", lambda _b, t=c["text"]: (Gdk.Display.get_default().get_clipboard().set(t),
                                                         self.toast("Copied")))
            row.append(b)
            row.append(icon_button("ph-paper-plane-tilt-symbolic", "Send to the phone",
                                   lambda t=c["text"]: self.ask({"t": "clip_set", "text": t}, "Sent to the phone")))
            (self.clip_box if i else self.clip_first).append(row)

    def load_calls(self):
        if self.ph["online"]:
            self.link.request({"t": "calls", "n": 40}, self.render_calls)
        elif not self.calls:
            self.render_calls({"msg": "Phone not connected"})

    def msg_tab(self, key):
        self.msg_stack.set_visible_child_name(key)
        if key == "calls":
            self.load_calls()

    def render_calls(self, r):
        self.calls = r.get("calls") or [] if r.get("ok") else []
        self.call_list.remove_all()
        self.call_list.set_placeholder(Adw.StatusPage(icon_name="ph-phone-symbolic", title="No calls",
                                                      description=r.get("msg") or "", css_classes=["compact"]))
        q = self.sms_search.get_text().lower().strip()
        for c in self.calls:
            who = c.get("name") or c.get("number") or "Unknown"
            if q and q not in who.lower() and q not in c.get("number", ""):
                continue
            kind = {"in": "Incoming", "out": "Outgoing"}.get(c["type"], "Missed")
            mins, secs = divmod(int(c.get("secs") or 0), 60)
            sub = " · ".join(x for x in (kind, when(c.get("time", 0) * 1000), f"{mins}:{secs:02d}" if c.get("secs") else "",
                                         c.get("number") if c.get("name") else "") if x)
            row = text_row(who, sub, title_lines=1, subtitle_lines=1, activatable=True)
            icon = {"in": "ph-phone-incoming-symbolic", "out": "ph-phone-outgoing-symbolic"}.get(c["type"], "ph-phone-x-symbolic")
            row.add_prefix(Gtk.Image(icon_name=icon, css_classes=["bad"] if c["type"] == "missed" else ["faint"]))
            if c["type"] == "missed":
                row.add_css_class("missed")
            if c.get("number"):
                row.add_suffix(icon_button("ph-phone-symbolic", f"Call {who} from the phone",
                                           lambda n=c["number"]: self.ask({"t": "call", "number": n}, "Calling from the phone…")))
            row.number = c.get("number", "")
            self.call_list.append(row)

    def call_row_activated(self, row):
        """A call opens the text conversation with the same number, when there is one."""
        digits = lambda x: re.sub(r"\D", "", x or "")[-10:]  # noqa: E731
        want = digits(row.number)
        thread = next((t for t, a in self.addr_of.items() if want and digits(a) == want), None)
        if thread is not None and thread in self.threads:
            self.open_conversation(thread)
        else:
            self.toast("No text messages with this number yet")

    def save_note(self, note, entry=None):
        if not str(note.get("text", "")).strip():
            return
        self.link.request({"t": "note_save", "note": note}, lambda r: r.get("ok") or self.toast(r.get("msg") or "Couldn't save"))
        if entry:
            entry.set_text("")

    def render_notes(self):
        getattr(self, "notepad", None) and self.notepad.refresh()
        box = self.note_box
        while (c := box.get_first_child()):
            box.remove(c)
        notes = self.ph.get("notes") or []
        for n in notes[:3]:  # the rest wait in the notepad, so the gallery keeps its room
            row = Gtk.Box(spacing=8, css_classes=["listrow"])
            chk = Gtk.CheckButton(active=n.get("done", False), valign=Gtk.Align.START)
            # orbitd keeps what a save leaves out, so the tick alone is enough (a title-only note has no text)
            chk.connect("toggled", lambda w, n=n: self.link.request(
                {"t": "note_save", "note": {"id": n["id"], "done": w.get_active()}},
                lambda r: r.get("ok") or self.toast(r.get("msg") or "Couldn't save")))
            row.append(chk)
            label = notepad.heading(n) + (f" · {notepad.progress(n['items'])}" if n.get("items") else "")
            row.append(Gtk.Label(label=label, xalign=0, hexpand=True, wrap=True, wrap_mode=2, lines=2, ellipsize=3,
                                 css_classes=["done"] if n.get("done") else []))
            row.append(icon_button("ph-x-symbolic", "Delete note",
                                   lambda i=n["id"]: self.link.request({"t": "note_delete", "nid": i}, lambda r: None)))
            box.append(row)
        if len(notes) > 3:
            more = Gtk.Button(label=f"{len(notes) - 3} more in the notepad", css_classes=["flat", "small"],
                              halign=Gtk.Align.START)
            more.connect("clicked", lambda *_: self.focus("notes"))
            box.append(more)

    # ---------- the computer's own screens and wallpaper (for the second-screen card) ----------
    def poll_laptop(self):
        self.link.request({"t": "stats"}, self.got_stats)

    def got_stats(self, r):
        if not r.get("ok"):
            return
        mons = [m for m in r.get("monitors") or [] if m.get("enabled") and not m["name"].startswith("HEADLESS")]
        mon = next((m for m in mons if m.get("internal")), mons[0] if mons else None)
        self.lap_mon = (mon["name"], mon["mode"].split("@")[0].replace("x", "×")) if mon else ("", "")
        self.lap_wall = r.get("wall_path", "")
        self.refresh_screen_labels()

    # ---------- messages (SMS) ----------
    def build_messages(self):
        box = Gtk.Box()
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, width_request=340, hexpand=False)
        bar = Gtk.Box(spacing=6, margin_start=12, margin_end=12, margin_top=10, margin_bottom=6)
        self.sms_search = Gtk.SearchEntry(placeholder_text="Search calls and messages", hexpand=True)
        self.sms_search.connect("search-changed", lambda *_: (self.render_threads(),
                                                              self.render_calls({"ok": True, "calls": self.calls})))
        bar.append(self.sms_search)
        bar.append(icon_button("ph-plus-symbolic", "New message", self.new_sms_dialog, ("flat",)))
        left.append(bar)
        seg = self.segmented([("msgs", "Messages", "ph-chat-circle-text-symbolic"), ("calls", "Calls", "ph-phone-symbolic")],
                             self.msg_tab)
        seg.set_margin_start(12)
        seg.set_margin_end(12)
        seg.set_margin_bottom(6)
        seg.select("msgs")
        left.append(seg)
        self.call_list = Gtk.ListBox(css_classes=["navigation-sidebar"])
        self.call_list.connect("row-activated", lambda _l, row: self.call_row_activated(row))
        self.thread_list = Gtk.ListBox(css_classes=["navigation-sidebar"])
        self.thread_list.connect("row-activated", lambda _l, row: self.open_conversation(row.thread))
        self.thread_list.set_placeholder(Adw.StatusPage(icon_name="ph-chat-circle-text-symbolic", title="Loading…",
                                                        css_classes=["compact"]))
        self.msg_stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, vexpand=True)
        self.msg_stack.add_named(Gtk.ScrolledWindow(child=self.thread_list), "msgs")
        self.msg_stack.add_named(Gtk.ScrolledWindow(child=self.call_list), "calls")
        left.append(self.msg_stack)
        box.append(left)
        box.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))

        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        # who you're talking to, with their photo and a call button
        self.conv_head = Gtk.Box(spacing=12, margin_start=18, margin_end=18, margin_top=12, margin_bottom=8, visible=False)
        self.conv_avatar = Adw.Avatar(size=40, show_initials=True)
        self.conv_head.append(self.conv_avatar)
        who = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
        self.conv_title = Gtk.Label(css_classes=["title-4"], xalign=0, ellipsize=3)
        self.conv_num = Gtk.Label(css_classes=["when"], xalign=0)
        who.append(self.conv_title)
        who.append(self.conv_num)
        self.conv_head.append(who)
        self.conv_head.append(self.pill_button("ph-phone-symbolic", "Call from the phone", self.call_open_thread, ["sq"]))
        right.append(self.conv_head)
        self.conv_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_start=18, margin_end=18,
                                 margin_bottom=12, valign=Gtk.Align.END)
        self.conv_scroll = Gtk.ScrolledWindow(child=self.conv_list, vexpand=True)
        self.conv_empty = Adw.StatusPage(icon_name="ph-chat-circle-text-symbolic", title="Pick a conversation",
                                         description="Your phone's text messages.", vexpand=True)
        self.conv_stack = Gtk.Stack()
        self.conv_stack.add_named(self.conv_empty, "empty")
        self.conv_stack.add_named(self.conv_scroll, "conv")
        right.append(self.conv_stack)
        # one-tap replies; the text lands in the box so it can still be edited
        quick = Gtk.Box(spacing=6, margin_start=18, margin_end=18, margin_top=4)
        for q in ("On my way", "Call you later", "Okay 👍", "Thanks!", "Busy right now"):
            quick.append(self.chip(q, lambda q=q: (self.compose.set_text(q), self.compose.grab_focus(),
                                                   self.compose.set_position(-1))))
        right.append(quick)
        compose = Gtk.Box(spacing=8, margin_start=18, margin_end=18, margin_bottom=14, margin_top=6)
        self.compose = Gtk.Entry(placeholder_text="Text message", hexpand=True, sensitive=False)
        self.compose.connect("activate", lambda *_: self.send_sms())
        self.send_btn = icon_button("ph-paper-plane-tilt-symbolic", "Send", self.send_sms, ("suggested-action", "circular"))
        self.send_btn.set_sensitive(False)
        compose.append(self.compose)
        compose.append(self.send_btn)
        right.append(compose)
        box.append(right)
        return box

    def load_threads(self):
        def got(r):
            if not r.get("ok"):
                return self.thread_list.set_placeholder(Adw.StatusPage(
                    icon_name="ph-chat-circle-text-symbolic", title="No messages",
                    description=r.get("msg") or "", css_classes=["compact"]))
            self.threads.clear()
            for t in r.get("threads") or []:
                addr = t.get("name") or t.get("address") or "Unknown"
                self.addr_of[t["thread"]] = t.get("address", "")
                self.threads[t["thread"]] = sms_dict(t, t["thread"], addr)
            self.render_threads()
            if self.open_thread in self.threads:
                self.open_conversation(self.open_thread)
        self.link.request({"t": "sms_threads"}, got)

    def add_sms(self, m, render=True):
        self.messages.setdefault(m["thread"], {})[m["uid"]] = m
        cur = self.threads.get(m["thread"])
        if not cur or m["date"] >= cur["date"]:
            self.threads[m["thread"]] = m
        if render:
            self.later("threads", self.render_threads)
            if m["thread"] == self.open_thread:
                self.later("conv", self.render_conversation)

    def render_threads(self):
        q = self.sms_search.get_text().lower().strip()
        sel = self.thread_list.get_selected_row()
        sel = sel.thread if sel else None
        self.thread_list.remove_all()
        unread = 0
        for m in sorted(self.threads.values(), key=lambda m: -m["date"]):
            unread += not m["read"] and not m["out"]
            if q and q not in m["addr"].lower() and q not in m["body"].lower():
                continue
            row = text_row(m["addr"], ("You: " if m["out"] else "") + plain(m["body"]),
                           title_lines=1, subtitle_lines=1, activatable=True)
            av = Adw.Avatar(size=40, text=m["addr"], show_initials=True)
            av.set_custom_image(self.contact_photo(self.addr_of.get(m["thread"], "")))
            row.add_prefix(av)
            t = Gtk.Label(label=when(m["date"]), css_classes=["caption"] + ([] if not m["read"] else ["dim-label"]))
            row.add_suffix(t)
            if not m["read"] and not m["out"]:
                row.add_css_class("unread")
            row.thread = m["thread"]
            self.thread_list.append(row)
            if m["thread"] == sel:
                self.thread_list.select_row(row)
        self.load_contact_photos(list(self.addr_of.values()))
        self.unread_badge.set_label(str(unread))
        self.unread_badge.set_visible(unread > 0)
        if not self.threads:
            self.thread_list.set_placeholder(Adw.StatusPage(icon_name="ph-chat-circle-text-symbolic", title="No messages",
                                                            css_classes=["compact"]))

    def open_conversation(self, thread):
        self.open_thread = thread
        name, num = self.threads[thread]["addr"], self.addr_of.get(thread, "")
        self.conv_title.set_label(name)
        self.conv_num.set_label(num if num != name else "")
        self.conv_avatar.set_text(name)
        self.conv_avatar.set_custom_image(self.contact_photo(num))
        self.conv_head.set_visible(True)
        self.compose.set_sensitive(True)
        self.send_btn.set_sensitive(True)
        self.render_conversation()

        def got(r):
            if r.get("ok"):
                addr = self.threads[thread]["addr"]
                self.messages[thread] = {m["uid"]: m for m in (sms_dict(x, thread, addr) for x in r.get("messages") or [])}
                if self.open_thread == thread:
                    self.render_conversation()
        self.link.request({"t": "sms_thread", "thread": thread}, got)

    def render_conversation(self):
        if self.open_thread is None:
            return
        while (c := self.conv_list.get_first_child()):
            self.conv_list.remove(c)
        day = None
        for m in sorted(self.messages.get(self.open_thread, {}).values(), key=lambda m: m["date"])[-200:]:
            d = GLib.DateTime.new_from_unix_local(m["date"] // 1000)
            if d.format("%F") != day:  # a quiet divider whenever the day changes
                day = d.format("%F")
                today = GLib.DateTime.new_now_local()
                label = ("Today" if day == today.format("%F") else
                         "Yesterday" if day == today.add_days(-1).format("%F") else d.format("%A, %d %B %Y"))
                self.conv_list.append(Gtk.Label(label=label, css_classes=["day"], margin_top=14, margin_bottom=4))
            b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2,
                        halign=Gtk.Align.END if m["out"] else Gtk.Align.START)
            lbl = Gtk.Label(label=m["body"], wrap=True, wrap_mode=2, max_width_chars=48, selectable=True, xalign=0,
                            css_classes=["bubble", "out" if m["out"] else "in"])
            b.append(lbl)
            b.append(Gtk.Label(label=when(m["date"]), css_classes=["caption", "dim-label"],
                               halign=Gtk.Align.END if m["out"] else Gtk.Align.START))
            self.conv_list.append(b)
        self.conv_stack.set_visible_child_name("conv")
        GLib.idle_add(self.scroll_bottom)

    def scroll_bottom(self):
        adj = self.conv_scroll.get_vadjustment()
        adj.set_value(adj.get_upper())
        return False

    def call_open_thread(self):
        num = self.addr_of.get(self.open_thread, "")
        if num:
            self.ask({"t": "call", "number": num}, "Calling from the phone…")

    def contact_photo(self, number):
        return self.photos.get(re.sub(r"\D", "", number or "")[-10:])

    def load_contact_photos(self, numbers):
        """Ask the phone for the photos of numbers we haven't asked about yet, then redraw the lists."""
        key = lambda n: re.sub(r"\D", "", n or "")[-10:]  # noqa: E731
        want = [n for n in numbers if n and key(n) not in self.photos_asked]
        if not want or not self.ph["online"]:
            return
        self.photos_asked.update(key(n) for n in want)

        def got(r):
            for num, b64 in (r.get("photos") or {}).items():
                try:
                    self.photos[key(num)] = Gdk.Texture.new_from_bytes(GLib.Bytes.new(base64.b64decode(b64)))
                except (GLib.Error, ValueError):
                    pass
            if r.get("photos"):
                self.render_threads()
                self.render_calls({"ok": True, "calls": self.calls})
                if self.open_thread is not None:
                    self.conv_avatar.set_custom_image(self.contact_photo(self.addr_of.get(self.open_thread, "")))
        self.link.request({"t": "contact_photos", "numbers": want[:200]}, got)

    def send_sms(self):
        text = self.compose.get_text().strip()
        if not text or self.open_thread is None:
            return
        thread = self.open_thread
        self.ask({"t": "sms_send", "address": self.addr_of.get(thread, ""), "text": text},
                 then=lambda r: r.get("ok") and GLib.timeout_add(1500, lambda: self.open_conversation(thread) or False))
        self.compose.set_text("")

    def new_sms_dialog(self):
        d = Adw.AlertDialog(heading="New message")
        lb = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
        to = Adw.EntryRow(title="Phone number", input_purpose=Gtk.InputPurpose.PHONE)
        body = Adw.EntryRow(title="Message")
        lb.append(to)
        lb.append(body)
        d.set_extra_child(lb)
        d.add_response("cancel", "Cancel")
        d.add_response("send", "Send")
        d.set_response_appearance("send", Adw.ResponseAppearance.SUGGESTED)

        def resp(_d, r):
            num, text = to.get_text().strip(), body.get_text().strip()
            if r != "send":
                return
            if not re.fullmatch(r"\+?[\d\s()-]{3,20}", num) or not text:
                return self.toast("Need a phone number and a message")
            self.ask({"t": "sms_send", "address": num, "text": text}, "Message sent",
                     lambda r: r.get("ok") and GLib.timeout_add(1500, lambda: self.load_threads() or False))
        d.connect("response", resp)
        d.present(self)

    # ---------- apps ----------
    def build_apps(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        bar = Gtk.Box(spacing=8, margin_start=18, margin_end=18, margin_top=12)
        self.app_search = Gtk.SearchEntry(placeholder_text="Search apps", hexpand=True)
        self.app_search.connect("search-changed", lambda *_: self.app_flow.invalidate_filter())
        self.show_system = Gtk.ToggleButton(label="System apps", css_classes=["chip"], valign=Gtk.Align.CENTER,
                                            tooltip_text="Also show the phone's built-in system apps")
        self.show_system.connect("toggled", lambda *_: self.app_flow.invalidate_filter())
        bar.append(self.app_search)
        bar.append(self.show_system)
        install = Gtk.Button(child=Adw.ButtonContent(icon_name="ph-android-logo-symbolic", label="Install APK…"),
                             css_classes=["chip"], valign=Gtk.Align.CENTER)
        install.connect("clicked", lambda *_: self.pick_apk())
        bar.append(install)
        bar.append(icon_button("ph-arrow-clockwise-symbolic", "Refresh", self.load_apps, ("flat",)))
        box.append(bar)
        box.append(Gtk.Label(label="Click to open in a window · right-click for more · drop an APK here to install it",
                             css_classes=["faint", "small"], xalign=0, margin_start=20, margin_top=8))
        self.pin_head = Gtk.Label(label="Pinned", xalign=0, css_classes=["colhead"], margin_start=20, margin_top=14,
                                  visible=False)
        box.append(self.pin_head)
        self.pin_flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True, max_children_per_line=8,
                                    min_children_per_line=3, column_spacing=6, row_spacing=6, margin_start=18,
                                    margin_end=18, margin_top=6, visible=False)
        box.append(self.pin_flow)
        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        drop.connect("drop", lambda _t, files, *_: self.install_apks([f.get_path() for f in files.get_files()]) or True)
        box.add_controller(drop)
        self.app_flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True, max_children_per_line=8,
                                    min_children_per_line=3, column_spacing=6, row_spacing=6, valign=Gtk.Align.START,
                                    margin_start=18, margin_end=18, margin_top=12, margin_bottom=18)
        self.app_flow.set_filter_func(self.app_filter)
        self.apps_stack = Gtk.Stack(vexpand=True)
        self.apps_stack.add_named(Gtk.ScrolledWindow(child=self.app_flow), "grid")
        self.apps_status = Adw.StatusPage(icon_name="ph-squares-four-symbolic")
        self.apps_btn = Gtk.Button(label="Set up mirroring", halign=Gtk.Align.CENTER,
                                   css_classes=["pill", "suggested-action"], visible=False)
        self.apps_btn.connect("clicked", lambda *_: self.with_adb(lambda s: self.load_apps()))
        self.apps_status.set_child(self.apps_btn)
        self.apps_stack.add_named(self.apps_status, "status")
        self.apps_stack.set_visible_child_name("status")
        box.append(self.apps_stack)
        return box

    def app_filter(self, child):
        a = child.get_child().app
        q = self.app_search.get_text().lower().strip()
        return (self.show_system.get_active() or not a["system"]) and (not q or q in a["name"].lower())

    def load_apps(self):
        """The page answers at once: last time's list, or what is missing. The phone is looked for meanwhile (that
        takes seconds when wireless debugging is off) and the page follows what turns up."""
        mine_phone = not self.ph["name"] or self.settings.get("apps_phone") in (None, self.ph["name"])
        cached = (self.settings.get("apps_cache") or []) if mine_phone else []
        if not mine_phone:
            self.apps = []
        if cached:
            self.apps = cached
            self.render_apps()
            self.apps_stack.set_visible_child_name("grid")
            self.fetch_app_icons()
        else:
            self.apps_note("Looking for your phone…" if self.settings.get("apps_seen") else "Mirroring isn't set up")
        self.apps_search, self.apps_loading = self.apps_search + 1, True
        mine = self.apps_search  # after pairing or Refresh, an older search still on its way says nothing

        def got_serial(serial):
            if mine != self.apps_search:
                return
            if serial:
                return run(["scrcpy", "-s", serial, "--list-apps"], listed)
            self.apps_loading = False
            if not cached:
                self.apps_note("Mirroring isn't set up")

        def listed(_ok, out):
            if mine != self.apps_search:
                return
            self.apps_loading = False
            apps = parse_apps(out)
            if not apps:
                if not cached:
                    self.apps = []
                    self.apps_note("Couldn't list apps", last_error(out))
                return
            self.apps = apps
            self.save("apps_cache", apps)
            self.save("apps_phone", self.ph["name"])
            self.save("apps_seen", True)
            self.render_apps()
            self.apps_stack.set_visible_child_name("grid")
            self.fetch_app_icons()
        self.find_adb(got_serial)

    def apps_note(self, title, text="Apps open in their own windows through wireless debugging."):
        self.apps_status.set_title(title)
        self.apps_status.set_description(text)
        self.apps_btn.set_visible(True)
        self.apps_stack.set_visible_child_name("status")

    def render_apps(self):
        pinned = self.settings.get("pinned_apps", [])
        self.app_flow.remove_all()
        self.pin_flow.remove_all()
        for a in self.apps or []:
            self.app_flow.append(self.app_tile(a))
        for pkg in pinned:
            a = next((x for x in self.apps or [] if x["pkg"] == pkg), None)
            if a:
                self.pin_flow.append(self.app_tile(a))
        has = bool(self.pin_flow.get_first_child())
        self.pin_head.set_visible(has)
        self.pin_flow.set_visible(has)

    def app_tile(self, a):
        b = Gtk.Button(css_classes=["flat", "app-tile"], tooltip_text=f"Open {a['name']} in a window")
        b.app = a
        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        b.icon_slot = Gtk.Box(halign=Gtk.Align.CENTER)
        b.icon_slot.append(self.phone_app_icon(a))
        inner.append(b.icon_slot)
        inner.append(Gtk.Label(label=a["name"], ellipsize=3, max_width_chars=12, justify=Gtk.Justification.CENTER))
        b.set_child(inner)
        b.update_property([Gtk.AccessibleProperty.LABEL], [f"Open {a['name']}"])
        b.connect("clicked", lambda _b, app=a: self.launch_app(app))
        menu = Gtk.GestureClick(button=3)
        menu.connect("pressed", lambda *_: self.app_menu(b))
        b.add_controller(menu)
        return b

    def app_menu(self, tile):
        a = tile.app
        pinned = a["pkg"] in self.settings.get("pinned_apps", [])
        pop = Gtk.Popover(has_arrow=True, position=Gtk.PositionType.BOTTOM)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin_top=4, margin_bottom=4)
        col.append(Gtk.Label(label=a["name"], xalign=0, css_classes=["who"], margin_start=10, margin_bottom=4))
        for icon, label, cb in (
                ("ph-arrow-square-out-symbolic", "Open in a window", lambda: self.launch_app(a)),
                ("ph-push-pin-symbolic", "Unpin" if pinned else "Pin to the top", lambda: self.pin_app(a)),
                ("ph-info-symbolic", "App info on the phone", lambda: self.adb_shell(
                    ["am", "start", "-a", "android.settings.APPLICATION_DETAILS_SETTINGS", "-d", f"package:{a['pkg']}"],
                    "Opened on the phone")),
                ("ph-stop-circle-symbolic", "Force stop", lambda: self.adb_shell(["am", "force-stop", a["pkg"]],
                                                                                f"{a['name']} stopped")),
                ("ph-trash-symbolic", "Uninstall…", lambda: self.uninstall_app(a))):
            b = Gtk.Button(child=Adw.ButtonContent(icon_name=icon, label=label, halign=Gtk.Align.START), css_classes=["flat"])
            b.connect("clicked", lambda _b, cb=cb: (pop.popdown(), cb()))
            col.append(b)
        pop.set_child(col)
        pop.set_parent(tile)
        pop.connect("closed", lambda p: GLib.idle_add(p.unparent))
        pop.popup()

    def pin_app(self, a):
        pins = list(self.settings.get("pinned_apps", []))
        pins.remove(a["pkg"]) if a["pkg"] in pins else pins.append(a["pkg"])
        self.save("pinned_apps", pins)
        self.render_apps()

    def adb_shell(self, args, ok_msg):
        self.with_adb(lambda serial: serial and run(["adb", "-s", serial, "shell", *args],
                                                    lambda ok, out: self.toast(ok_msg if ok else last_error(out))))

    def uninstall_app(self, a):
        d = Adw.AlertDialog(heading=f"Uninstall {a['name']}?", body="It's removed from the phone along with its data.")
        d.add_response("cancel", "Cancel")
        d.add_response("go", "Uninstall")
        d.set_response_appearance("go", Adw.ResponseAppearance.DESTRUCTIVE)

        def resp(_d, r):
            if r == "go":
                self.with_adb(lambda serial: serial and run(["adb", "-s", serial, "uninstall", a["pkg"]], lambda ok, out: (
                    self.toast(f"{a['name']} uninstalled" if ok and "Success" in out else last_error(out)),
                    ok and self.load_apps())))
        d.connect("response", resp)
        d.present(self)

    def pick_apk(self):
        dlg = Gtk.FileDialog(title="Install on the phone")
        f = Gtk.FileFilter(name="Android apps")
        f.add_suffix("apk")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(f)
        dlg.set_filters(filters)

        def done(d, res):
            try:
                files = d.open_multiple_finish(res)
            except GLib.Error:
                return
            self.install_apks([files.get_item(i).get_path() for i in range(files.get_n_items())])
        dlg.open_multiple(self, None, done)

    def install_apks(self, paths):
        apks = [p for p in paths if p and p.lower().endswith(".apk")]
        if not apks:
            return self.toast("Only .apk files can be installed")

        def go(serial):
            if not serial:
                return
            for p in apks:
                self.toast(f"Installing {os.path.basename(p)}… confirm on the phone if it asks")
                run(["adb", "-s", serial, "install", "-r", p], lambda ok, out, p=p: (
                    self.toast(f"Installed {os.path.basename(p)}" if ok and "Success" in out else last_error(out)),
                    ok and self.load_apps()))
        self.with_adb(go)

    def phone_app_icon(self, a):
        path = os.path.join(ICONS, a["pkg"] + ".png")
        if os.path.exists(path):
            return Gtk.Image(file=path, pixel_size=52, css_classes=["appicon"])
        return Adw.Avatar(size=52, text=a["name"], show_initials=True)

    def fetch_app_icons(self):
        """The phone draws its own app icons and sends them over the Orbit link, a batch at a time."""
        missing = [a["pkg"] for a in self.apps or [] if not os.path.exists(os.path.join(ICONS, a["pkg"] + ".png"))]
        if not missing or not self.ph["online"]:
            return

        def got(r, rest):
            for flow in (self.app_flow, self.pin_flow):
                child = flow.get_first_child()
                while child:
                    b = child.get_child()
                    if not isinstance(b.icon_slot.get_first_child(), Gtk.Image):
                        b.icon_slot.remove(b.icon_slot.get_first_child())
                        b.icon_slot.append(self.phone_app_icon(b.app))
                    child = child.get_next_sibling()
            if r.get("ok") and rest:
                self.link.request({"t": "app_icons", "pkgs": rest[:40]}, lambda r2: got(r2, rest[40:]))
        self.link.request({"t": "app_icons", "pkgs": missing[:40]}, lambda r: got(r, missing[40:]))

    def launch_app(self, a):
        def go(serial):
            if not serial:
                return
            argv = ["scrcpy", "-s", serial, "--new-display", f"--start-app={a['pkg']}", "--window-title", a["name"],
                    "--no-vd-system-decorations"] + self.stream_args(app=True)
            run(argv, lambda ok, out: None if ok else self.toast(f"{a['name']}: {last_error(out)}"))
            self.toast(f"Opening {a['name']}…")
        self.with_adb(go)

    # ---------- media (a Home card) ----------
    def media_now(self, md):
        """Where the track is now: the phone's position plus the time since it said so."""
        pos = md.get("pos", 0)
        if md.get("playing") and md.get("at"):
            pos += (time.time() - md["at"]) * 1000
        return min(pos, md.get("dur") or pos)

    def refresh_media(self):
        md = self.ph["media"] if self.ph["online"] else None
        has = bool(md and (md.get("title") or md.get("app")))
        self.md_src.set_label(f"{md.get('app') or 'Media'} on the phone" if has else "Media")
        self.md_title.set_label((md.get("title") or "Unknown") if has else "Nothing playing")
        self.md_artist.set_label(md.get("artist", "") if has else "Play something on the phone")
        self.md_btns[1].set_icon_name("ph-pause-fill-symbolic" if has and md.get("playing") else "ph-play-fill-symbolic")
        for b in self.md_btns:
            b.set_sensitive(has)
        art = md.get("art") if has else ""
        if player.stamp(art) != self.art_stamp:
            self.art_stamp = player.stamp(art)
            self.art.set_paintable(Cover(art, 124, 124) if art else None)
            self.art_tint = player.art_colors(art) if art else None
        self.md_tint.set_colors(getattr(self, "art_tint", None), has and self.settings.get("wash") != "music")  # the whole window has them
        tint = getattr(self, "art_tint", None)
        self.md_eq.set_visible(has)
        self.md_eq.set_playing(has and md.get("playing"), tint[0] if tint else None)
        self.vols["media"].scale.set_alive(bool(has and md.get("playing")))
        self.set_wash()
        self.find_lyrics(md if has else None)
        dur = md.get("dur", 0) if has else 0
        self.md_pos.set_range(0, max(dur, 1))
        self.md_pos.set_sensitive(has and bool(md.get("seek")) and dur > 0)
        self.media_step(force=True)
        if getattr(self, "player", None):
            self.player.update(md, self.media_now)
        if has and md.get("playing") and not self.media_tick:
            self.media_tick = GLib.timeout_add_seconds(1, self.media_step)

    def find_lyrics(self, md):
        """The small card's words: the same lookup and cache as the player page (player.py). Off until the person
        turns lyrics on, because the song's name then goes to lrclib.net."""
        on = bool(self.settings.get("lyrics"))
        song = md and md.get("title") and (md.get("artist", ""), md["title"], md.get("album", ""), md.get("dur", 0))
        self.ly_off.set_visible(bool(song) and not on)
        if not on or not song:
            self.ly_song, self.ly_lines = None, []
            self.ly_stack.set_visible(False)
            return
        if song != self.ly_song:
            self.ly_song, self.ly_lines, self.ly_at = song, [], -2
            self.ly_stack.set_visible(False)

            def find():
                try:
                    got = player.lookup(*song)
                except (OSError, ValueError):
                    got = None  # offline: the player page says so; the card just shows no words
                GLib.idle_add(found, got)

            def found(got):
                if song == self.ly_song and got and got["synced"]:
                    self.ly_lines = got["synced"]
                    self.ly_stack.set_visible(True)
                    self.show_lyric()
                return False
            threading.Thread(target=find, daemon=True).start()
        self.show_lyric()

    def show_lyric(self):
        """Shows the line being sung, and wakes up exactly when the next one starts."""
        if getattr(self, "ly_timer", 0):
            GLib.source_remove(self.ly_timer)
        self.ly_timer = 0
        md = self.ph["media"] if self.ph["online"] else None
        if not self.ly_lines or not md:
            return False
        now = self.media_now(md) + 250  # a line reads better a moment early than late
        i = player.line_at(self.ly_lines, now)
        if i != self.ly_at:
            back = i < self.ly_at
            self.ly_at = i
            words = lambda k: (self.ly_lines[k][1] or "♪") if 0 <= k < len(self.ly_lines) else ""  # noqa: E731
            page = self.ly_pages[0] if self.ly_stack.get_visible_child() is self.ly_pages[1] else self.ly_pages[1]
            for lab, k in zip(page.lines, (i - 1, i, i + 1)):
                lab.set_label(words(k) or ("♪" if k == i else " "))
            self.ly_stack.set_transition_type(Gtk.StackTransitionType.SLIDE_DOWN if back
                                              else Gtk.StackTransitionType.SLIDE_UP)
            self.ly_stack.set_visible_child(page)
        if md.get("playing") and i + 1 < len(self.ly_lines):
            self.ly_timer = GLib.timeout_add(max(40, int(self.ly_lines[i + 1][0] - now)), self.show_lyric)
        return False

    def media_step(self, force=False):
        md = self.ph["media"] if self.ph["online"] else None
        if not force and (not md or not md.get("playing") or not self.is_visible()):
            self.media_tick = 0
            return False
        fmt = lambda ms: f"{int(ms // 60000)}:{int(ms // 1000 % 60):02d}"  # noqa: E731
        pos, dur = (self.media_now(md), md.get("dur", 0)) if md else (0, 0)
        if GLib.get_monotonic_time() - self.touched.get("seek", 0) > 1_500_000:
            self.md_pos.set_value(pos)
        self.md_t0.set_label(fmt(pos) if dur else "")
        self.md_t1.set_label(fmt(dur) if dur else "")
        return True

    def on_seek(self, _s, _t, value):
        md = self.ph["media"]
        if not md or not md.get("seek"):
            return True
        ms = int(max(0, min(value, md.get("dur", 0))))
        self.touched["seek"] = GLib.get_monotonic_time()
        md.update(pos=ms, at=time.time())  # show it at once; the phone confirms with a media update
        self.later("seek", lambda: self.link.request({"t": "media_seek", "ms": self.ph["media"]["pos"]
                                                     if self.ph["media"] else ms}), 200)
        return False

    def media_action(self, a):
        md = self.ph["media"]
        flip = a == "PlayPause" and bool(md) and self.ph["online"]
        if flip:  # show it at once; the phone confirms with a media update
            was = md.get("playing")
            md.update(pos=self.media_now(md), at=time.time(), playing=not was)
            self.refresh_media()

        def done(r):
            if flip and not r.get("ok") and self.ph["media"] is md:
                md["playing"] = was
                self.refresh_media()
        self.ask({"t": "media_ctl", "a": a}, then=done)

    # ---------- files ----------
    FILE_ICONS = (("ph-file-image-symbolic", (".jpg", ".jpeg", ".png", ".webp", ".gif", ".heic")),
                  ("ph-file-video-symbolic", (".mp4", ".mkv", ".webm", ".mov", ".3gp")),
                  ("ph-file-audio-symbolic", (".mp3", ".m4a", ".ogg", ".opus", ".wav", ".flac", ".aac")),
                  ("ph-file-pdf-symbolic", (".pdf",)), ("ph-file-zip-symbolic", (".zip", ".rar", ".7z", ".tar", ".gz")),
                  ("ph-android-logo-symbolic", (".apk",)), ("ph-file-text-symbolic", (".txt", ".md", ".doc", ".docx")))

    def file_icon(self, name, is_dir=False):
        if is_dir:
            return "ph-folder-simple-symbolic"
        return next((i for i, ext in self.FILE_ICONS if name.lower().endswith(ext)), "ph-file-symbolic")

    def build_files(self):
        root = Gtk.Box(spacing=18, margin_start=18, margin_end=18, margin_top=14, margin_bottom=18)
        # left: the phone's storage, browsable
        ph = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, css_classes=["pcard"], hexpand=True)
        head = Gtk.Box(spacing=8, css_classes=["sechead"])
        head.append(Gtk.Image(icon_name="ph-device-mobile-symbolic"))
        head.append(Gtk.Label(label="On the phone", xalign=0, hexpand=True))
        head.append(icon_button("ph-arrow-clockwise-symbolic", "Refresh", lambda: self.load_phone_dir(self.phone_dir)))
        ph.append(head)
        places = Gtk.Box(spacing=6)
        for label, path in (("Storage", ""), ("Downloads", "Download"), ("Camera", "DCIM/Camera"),
                            ("Pictures", "Pictures"), ("Documents", "Documents"), ("WhatsApp", "Android/media/com.whatsapp/WhatsApp/Media")):
            places.append(self.chip(label, lambda p=path: self.load_phone_dir(p)))
        ph.append(Gtk.ScrolledWindow(child=places, vscrollbar_policy=Gtk.PolicyType.NEVER))
        crumb = Gtk.Box(spacing=6)
        self.dir_up = icon_button("ph-arrow-left-symbolic", "Up one folder", lambda: self.load_phone_dir(os.path.dirname(self.phone_dir)))
        crumb.append(self.dir_up)
        self.dir_label = Gtk.Label(xalign=0, hexpand=True, ellipsize=1, css_classes=["who"])
        crumb.append(self.dir_label)
        ph.append(crumb)
        self.dir_list = Gtk.ListBox(css_classes=["navlist"], selection_mode=Gtk.SelectionMode.NONE)
        self.dir_list.connect("row-activated", lambda _l, row: self.phone_entry(row.entry))
        self.dir_note = Gtk.Label(wrap=True, css_classes=["empty"], visible=False)
        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        inner.append(self.dir_list)
        inner.append(self.dir_note)
        ph.append(Gtk.ScrolledWindow(child=inner, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER))
        ph.append(Gtk.Label(label="click a file to copy it to this computer · drag received files into any app",
                            css_classes=["faint", "small"]))
        root.append(ph)

        # right: send, received, share text
        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, width_request=380)
        drop = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, css_classes=["drop"])
        drop.append(Gtk.Image(icon_name="ph-upload-simple-symbolic", pixel_size=36, css_classes=["dim-label"]))
        drop.append(Gtk.Label(label="Drop files to send them to the phone", css_classes=["heading"]))
        pick = Gtk.Button(label="Choose files…", halign=Gtk.Align.CENTER, css_classes=["pill", "suggested-action"])
        pick.connect("clicked", lambda *_: self.send_files())
        drop.append(pick)
        target = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        target.connect("enter", lambda *_: drop.add_css_class("hover") or Gdk.DragAction.COPY)
        target.connect("leave", lambda *_: drop.remove_css_class("hover"))
        target.connect("drop", lambda _t, v, *_: (drop.remove_css_class("hover"),
                                                   self.share_uris([f.get_uri() for f in v.get_files()]))[-1] or True)
        drop.add_controller(target)
        side.append(drop)

        rec = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, css_classes=["pcard"], vexpand=True)
        rh = Gtk.Box(spacing=8, css_classes=["sechead"])
        rh.append(Gtk.Image(icon_name="ph-download-simple-symbolic"))
        rh.append(Gtk.Label(label="Received on this computer", xalign=0, hexpand=True))
        rh.append(icon_button("ph-folder-simple-symbolic", "Open the folder", self.open_received))
        rec.append(rh)
        self.recv_list = Gtk.ListBox(css_classes=["navlist"], selection_mode=Gtk.SelectionMode.NONE)
        self.recv_list.connect("row-activated", lambda _l, row: Gio.AppInfo.launch_default_for_uri(
            Gio.File.new_for_path(row.path).get_uri(), None))
        rec.append(Gtk.ScrolledWindow(child=self.recv_list, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER))
        side.append(rec)

        share = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, css_classes=["pcard"])
        sh = Gtk.Box(spacing=8, css_classes=["sechead"])
        sh.append(Gtk.Image(icon_name="ph-clipboard-text-symbolic"))
        sh.append(Gtk.Label(label="Text or a link to the phone's clipboard", xalign=0, hexpand=True))
        share.append(sh)
        self.share_entry = Gtk.Entry(placeholder_text="Paste or type, then Enter", secondary_icon_name="ph-paper-plane-tilt-symbolic")
        self.share_entry.connect("activate", lambda *_: self.share_text())
        self.share_entry.connect("icon-release", lambda *_: self.share_text())
        share.append(self.share_entry)
        side.append(share)
        root.append(side)
        self.phone_dir = "Download"
        return root

    def load_phone_dir(self, path):
        if path != self.phone_dir:  # the old folder's rows would open the wrong files
            self.dir_list.remove_all()
            self.dir_note.set_label("Loading…")
            self.dir_note.set_visible(True)
        self.phone_dir = path
        self.dir_label.set_label("/" + path if path else "Phone storage")
        self.dir_up.set_sensitive(bool(path))
        self.link.request({"t": "files", "path": path}, lambda r: path == self.phone_dir and self.render_phone_dir(r))

    def render_phone_dir(self, r):
        self.dir_list.remove_all()
        self.dir_note.set_visible(not r.get("ok") or not r.get("files"))
        self.dir_note.set_label("Empty folder" if r.get("ok") else r.get("msg") or "Couldn't read this folder")
        if not r.get("ok"):
            return
        self.phone_dir = r.get("path", self.phone_dir).strip(".")
        for e in r.get("files") or []:
            row = Gtk.ListBoxRow(css_classes=["listrow"])
            row.entry = e
            box = Gtk.Box(spacing=12, margin_top=6, margin_bottom=6, margin_start=6, margin_end=6)
            box.append(Gtk.Image(icon_name=self.file_icon(e["name"], e["dir"])))
            box.append(Gtk.Label(label=e["name"], xalign=0, hexpand=True, ellipsize=3))
            meta = f"{e['size']} items" if e["dir"] else GLib.format_size(e["size"])
            box.append(Gtk.Label(label=meta, css_classes=["when"]))
            box.append(Gtk.Label(label=when(e["date"]), css_classes=["when"], width_chars=9, xalign=1))
            row.set_child(box)
            self.dir_list.append(row)

    def phone_entry(self, e):
        path = os.path.join(self.phone_dir, e["name"]) if self.phone_dir else e["name"]
        if e["dir"]:
            return self.load_phone_dir(path)
        self.ask({"t": "pull", "path": path}, f"Copying {e['name']} to Downloads/Orbit…")

    def render_received(self):
        if not hasattr(self, "recv_list"):
            return
        self.recv_list.remove_all()
        try:
            files = sorted((os.path.join(DOWNLOADS, f) for f in os.listdir(DOWNLOADS) if not f.startswith(".")),
                           key=os.path.getmtime, reverse=True)[:60]
        except OSError:
            files = []
        if not files:
            self.recv_list.append(Gtk.Label(label="Nothing yet. Share → Orbit Link on the phone, or click a file on the left.",
                                            wrap=True, max_width_chars=36, css_classes=["empty"]))
        for path in files:
            row = Gtk.ListBoxRow(css_classes=["listrow"], tooltip_text="Click to open · drag into any app")
            row.path = path
            box = Gtk.Box(spacing=12, margin_top=6, margin_bottom=6, margin_start=6, margin_end=6)
            box.append(Gtk.Image(icon_name=self.file_icon(path)))
            box.append(Gtk.Label(label=os.path.basename(path), xalign=0, hexpand=True, ellipsize=3))
            box.append(Gtk.Label(label=GLib.format_size(os.path.getsize(path)), css_classes=["when"]))
            row.set_child(box)
            self.make_draggable(row, path)
            self.recv_list.append(row)

    def share_uris(self, uris):
        paths = [p for p in (Gio.File.new_for_uri(u).get_path() for u in uris) if p and os.path.isfile(p)]
        if not paths:
            return self.toast("Only files can be sent (not folders)")
        self.toast(f"Sending {len(paths)} file{'s' * (len(paths) != 1)} to the phone…")
        left = [len(paths)]

        def one(r):
            left[0] -= 1
            if not r.get("ok"):
                self.toast(r.get("msg") or "A file didn't send")
            elif left[0] == 0:
                self.toast("Sent to the phone's Download/Orbit")
        for p in paths:
            self.link.request({"t": "send_file", "path": p}, one)

    def share_text(self):
        t = self.share_entry.get_text().strip()
        if not t:
            return
        self.ask({"t": "clip_set", "text": t}, "Copied to the phone's clipboard")
        self.share_entry.set_text("")

    def send_files(self):
        def picked(dlg, res):
            try:
                files = dlg.open_multiple_finish(res)
            except GLib.Error:
                return  # cancelled
            self.share_uris([files.get_item(i).get_uri() for i in range(files.get_n_items())])
        Gtk.FileDialog(title="Send to phone").open_multiple(self, None, picked)

    def open_received(self):
        d = os.path.join(GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD) or GLib.get_home_dir(), "Orbit")
        os.makedirs(d, exist_ok=True)
        Gtk.FileLauncher.new(Gio.File.new_for_path(d)).launch(self, None, None)

    def send_clipboard(self):
        clip = Gdk.Display.get_default().get_clipboard()

        def got(c, res):
            try:
                text = c.read_text_finish(res)
            except GLib.Error:
                text = None
            if text:
                self.ask({"t": "clip_set", "text": text[:100_000]}, "Clipboard sent to the phone")
            else:
                self.toast("The clipboard has no text")
        clip.read_text_async(None, got)

    def ring(self):
        """Find phone; while it rings the same button stops it."""
        if self.ringing:
            return self.ask({"t": "ring_stop"}, then=lambda r: r.get("ok") and self.set_ringing(False))
        self.ask({"t": "ring"}, "Ringing the phone: torch, sound and voice for 45 s",
                 then=lambda r: r.get("ok") and self.set_ringing(True))

    def set_ringing(self, on):
        self.ringing = on
        old = self.pending.pop("ringing", None)  # a new ring starts a fresh 45 s
        if old:
            GLib.source_remove(old)
        label = "Stop ringing" if on else "Find phone"
        self.find_btn.set_icon_name("ph-bell-slash-symbolic" if on else "ph-bell-ringing-symbolic")
        self.find_btn.set_tooltip_text(label)
        self.find_btn.update_property([Gtk.AccessibleProperty.LABEL], [label])
        if on:  # the phone gives up by itself after 45 s
            self.later("ringing", lambda: self.set_ringing(False), 46_000)

    # ---------- webcam ----------
    def build_webcam(self):
        root = Gtk.Box(spacing=18, margin_start=18, margin_end=18, margin_top=14, margin_bottom=18)
        # left: what the camera sees, with the main controls under it
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, css_classes=["pcard"], hexpand=True)
        self.cam_stage = Gtk.Stack(vexpand=True, transition_type=Gtk.StackTransitionType.CROSSFADE, css_classes=["camstage"])
        idle = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, valign=Gtk.Align.CENTER)
        idle.append(Gtk.Image(icon_name="ph-webcam-symbolic", pixel_size=56, css_classes=["dim-label"]))
        idle.append(Gtk.Label(label="Use the phone as a webcam", css_classes=["title-3"]))
        self.cam_hint = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER, css_classes=["dim-label"], max_width_chars=50)
        idle.append(self.cam_hint)
        self.cam_stage.add_named(idle, "idle")
        self.cam_pic = Gtk.Picture(content_fit=Gtk.ContentFit.CONTAIN)
        live = Gtk.Overlay(child=Gtk.Box())  # an overlay isn't measured: the picture's size must not push the panel beside it
        live.add_overlay(self.cam_pic)
        self.cam_stage.add_named(live, "live")
        left.append(self.cam_stage)
        bar = Gtk.Box(spacing=10, halign=Gtk.Align.CENTER)
        self.cam_btn = Gtk.Button(label="Start camera", css_classes=["pill", "suggested-action"])
        self.cam_btn.connect("clicked", lambda *_: self.toggle_camera())
        bar.append(self.cam_btn)
        lens = self.lens = self.segmented([("0", "Front", "ph-user-symbolic"), ("1", "Back", "ph-camera-rotate-symbolic")],
                              lambda k: self.cam_set("cam_facing", int(k)))
        lens.select(str(self.settings["cam_facing"]))
        bar.append(lens)
        mirror = Gtk.ToggleButton(label="Mirror", css_classes=["chip"], active=self.settings["cam_mirror"],
                                  valign=Gtk.Align.CENTER)
        mirror.connect("toggled", lambda b: self.cam_set("cam_mirror", b.get_active()))
        bar.append(mirror)
        left.append(bar)
        root.append(left)

        # right: picture settings and the virtual camera
        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, width_request=340, hexpand=False)
        pic = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, css_classes=["pcard"])
        ph = Gtk.Box(spacing=8, css_classes=["sechead"])
        ph.append(Gtk.Image(icon_name="ph-sliders-horizontal-symbolic"))
        ph.append(Gtk.Label(label="Picture", xalign=0, hexpand=True))
        pic.append(ph)
        for title, key, opts in (("Quality", "cam_size", [n for n, _ in CAM_SIZE]),
                                 ("Rotation", "cam_rot", [f"{r}°" for r in CAM_ROT]),
                                 ("Zoom", "cam_zoom", [n for n, _ in CAM_ZOOM])):
            row = Gtk.Box(spacing=10)
            row.append(Gtk.Label(label=title, xalign=0, hexpand=True))
            seg = self.segmented([(str(i), o, None) for i, o in enumerate(opts)], lambda k, key=key: self.cam_set(key, int(k)))
            seg.select(str(self.settings[key]))
            row.append(seg)
            pic.append(row)
        pic.append(Gtk.Label(label="Changes show at once", css_classes=["faint", "small"], xalign=0))
        side.append(pic)

        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, css_classes=["pcard"])
        vh = Gtk.Box(spacing=8, css_classes=["sechead"])
        vh.append(Gtk.Image(icon_name="ph-video-camera-symbolic"))
        vh.append(Gtk.Label(label="For Zoom, Meet, Teams", xalign=0, hexpand=True))
        v.append(vh)
        self.v4l_title = Gtk.Label(xalign=0, wrap=True, max_width_chars=40, css_classes=["who"])
        self.v4l_sub = Gtk.Label(xalign=0, wrap=True, wrap_mode=2, selectable=True, css_classes=["when"], max_width_chars=40)
        v.append(self.v4l_title)
        v.append(self.v4l_sub)
        self.v4l_copy = Gtk.Button(child=Adw.ButtonContent(icon_name="ph-copy-symbolic", label="Copy setup command"),
                                   css_classes=["chip"], halign=Gtk.Align.START)
        self.v4l_copy.connect("clicked", lambda *_: (self.get_clipboard().set(self.v4l_sub.get_label()),
                                                     self.toast("Copied. Paste it in a terminal")))
        v.append(self.v4l_copy)
        side.append(v)
        root.append(side)
        self.refresh_webcam()
        return root

    def cam_set(self, key, value):
        if self.settings.get(key) == value:
            return
        self.save(key, value)
        if self.cam:
            self.cam.set(int(CAM_ROT[self.settings["cam_rot"]]), self.settings["cam_mirror"], **self.cam_want())

    def refresh_webcam(self):
        dev = camera.driver()
        if dev:
            self.cam_hint.set_label(f"In Zoom, Teams, Meet or any other app, pick “{dev if WIN else 'Phone Camera'}” as the camera.")
            self.v4l_title.set_label("Ready for video calls")
            self.v4l_sub.set_label(f"Pick “{dev}” as the camera in the app. It shows the phone while this page's camera is on" if WIN else
                                   f"Video-call apps see the phone as {dev}")
        elif WIN:
            self.cam_hint.set_label("The picture shows here. For video calls, install Orbit Link again: its camera is missing.")
            self.v4l_title.set_label("Orbit Link Camera isn't installed")
            self.v4l_sub.set_label("Run the installer again to add it")
        else:
            self.cam_hint.set_label("The picture shows here. To use it in video calls too, set up the "
                                    "virtual camera on the right.")
            self.v4l_title.set_label("Virtual camera not set up (one time, needs your password)")
            self.v4l_sub.set_label("sudo dnf install akmod-v4l2loopback && sudo modprobe v4l2loopback "
                                   "exclusive_caps=1 card_label=\"Phone Camera\"")
        self.v4l_copy.set_visible(not dev and not WIN)
        self.cam_btn.set_label("Stop camera" if self.cam else "Start camera")
        (self.cam_btn.remove_css_class if self.cam else self.cam_btn.add_css_class)("suggested-action")
        (self.cam_btn.add_css_class if self.cam else self.cam_btn.remove_css_class)("destructive-action")

    def toggle_camera(self):
        """The phone's camera over Orbit Link's own link (camera.py): on this page, and in video calls."""
        if self.cam:
            return self.cam.stop()
        if not self.ph["online"]:
            return self.toast("Open Orbit Link on the phone first")
        cam = self.cam = camera.Camera(self.cam_picture, lambda e: GLib.idle_add(self.cam_state, e))
        cam.set(int(CAM_ROT[self.settings["cam_rot"]]), self.settings["cam_mirror"])
        cam.start(**self.cam_want())
        self.toast("Look at your phone")
        self.refresh_webcam()

    def cam_want(self):
        return {"facing": self.settings["cam_facing"], "max": CAM_SIZE[self.settings["cam_size"]][1], "zoom": CAM_ZOOM[self.settings["cam_zoom"]][1]}

    def cam_picture(self, yuv):
        """On the camera's own thread. A window that's busy or hidden skips pictures; the video call still gets them all."""
        if self.cam_busy:
            return
        self.cam_busy = True
        tex = camera.texture(yuv)

        def show():
            self.cam_busy = False
            if self.cam:
                self.cam_pic.set_paintable(tex)
                self.cam_stage.set_visible_child_name("live")
            return False
        GLib.idle_add(show)

    def cam_state(self, e):
        if e.get("state") == "off":
            self.cam, self.cam_busy = None, False
            self.cam_stage.set_visible_child_name("idle")
            if e.get("why"):
                self.toast(e["why"])
            self.refresh_webcam()
        elif e.get("state") == "on" and "front" in e:  # changed on the phone
            self.lens.select("0" if e["front"] else "1")
            self.save("cam_facing", 0 if e["front"] else 1)
        return False

    # ---------- settings ----------
    def build_settings(self):
        page = Adw.PreferencesPage()
        # at a glance: is everything that Orbit needs working, with the fix one click away
        health = Adw.PreferencesGroup(title="Connection")
        self.h_link = Adw.ActionRow(title="Orbit link")
        self.h_adb = Adw.ActionRow(title="Mirroring (wireless debugging)")
        self.h_svc = Adw.ActionRow(title="Background service")
        for r in (self.h_link, self.h_adb, self.h_svc):
            r.dot = Gtk.Box(css_classes=["hdot"], valign=Gtk.Align.CENTER)
            r.add_prefix(r.dot)
            health.add(r)
        check = Gtk.Button(label="Check", valign=Gtk.Align.CENTER, css_classes=["pill"])
        check.connect("clicked", lambda *_: self.check_health(probe=True))
        health.set_header_suffix(check)
        page.add(health)
        modes = Adw.PreferencesGroup(title="Look", description="The phone app follows its own light/dark setting")
        mode = Adw.ComboRow(title="Appearance", subtitle="Light or dark", model=Gtk.StringList.new(
            ["Match the system", "Light", "Dark"]))
        mode.set_selected(MODES.index(self.settings.get("mode", "system")))
        mode.connect("notify::selected", lambda r, _p: self.set_mode(MODES[r.get_selected()]))
        modes.add(mode)
        wash = Adw.ComboRow(title="Window colours", subtitle="Soft colours behind everything, like on the phone",
                            model=Gtk.StringList.new(["From the music", "From the phone's wallpaper", "Plain"]))
        wash.set_selected(WASHES.index(self.settings.get("wash", "music")) if self.settings.get("wash") in WASHES else 0)
        wash.connect("notify::selected", lambda r, _p: self.set_wash(WASHES[r.get_selected()]))
        modes.add(wash)
        page.add(modes)
        g = Adw.PreferencesGroup(title="Mirroring", description="The phone's screen opens over Orbit Link's own link: "
                                 "the phone asks “Start now?” each time. Apps in their own windows use "
                                 "wireless debugging (scrcpy)")
        q = Adw.ComboRow(title="Quality", model=Gtk.StringList.new([n for n, _ in QUALITY]),
                         subtitle="Lower uses less CPU and Wi-Fi")
        f = Adw.ComboRow(title="Frame rate", model=Gtk.StringList.new([f"{x} fps" for x in FPS]))
        for row, key in ((q, "quality"), (f, "fps")):
            row.set_selected(self.settings[key])
            row.connect("notify::selected", lambda r, _p, k=key: self.save(k, r.get_selected()))
            g.add(row)
        for key, title, sub in (("mirror_adb", "Mirror through wireless debugging",
                                 "Advanced: the older way, with scrcpy. Needs pairing once (below), and adds the two settings under it"),
                                ("screen_off", "Turn phone screen off", "Wireless debugging only. Saves the phone's battery"),
                                ("audio", "Play phone sound on the computer", "Wireless debugging only")):
            row = Adw.SwitchRow(title=title, subtitle=sub or "", active=self.settings[key])
            row.connect("notify::active", lambda r, _p, k=key: self.save(k, r.get_active()))
            g.add(row)
        pair = Adw.ActionRow(title="Pair for mirroring", subtitle="Needed once, through Wireless debugging")
        pb = Gtk.Button(label="Pair…", valign=Gtk.Align.CENTER)
        pb.connect("clicked", lambda *_: self.pair_dialog(self.ph["ip"] or None, None))
        pair.add_suffix(pb)
        g.add(pair)
        again = Adw.ActionRow(title="Reconnect on its own",
                              subtitle="Lets Orbit Link turn Wireless debugging back on, so you don't pair again after a restart")
        ab = Gtk.Button(label="Allow", valign=Gtk.Align.CENTER)
        ab.connect("clicked", lambda *_: self.allow_adb_wifi())
        again.add_suffix(ab)
        g.add(again)
        tcp = Adw.SwitchRow(title="Also use port 5555",
                            subtitle="Connects even when Wireless debugging is off; lasts until the phone restarts. "
                                     "Any computer on the same Wi-Fi can then ask the phone for access (you still have to allow it)",
                            active=self.settings["adb_tcp"])
        tcp.connect("notify::active", lambda r, _p: self.save("adb_tcp", r.get_active()))
        g.add(tcp)
        page.add(g)

        lap = Adw.PreferencesGroup(title="Caffeine Mode")
        self.awake = Adw.SwitchRow(title="Caffeine Mode", subtitle="Stays awake with the lid closed")
        self.awake.connect("notify::active", self.on_awake_toggled)
        lap.add(self.awake)
        self.hotspot_row = Adw.ComboRow(title="Phone hotspot", subtitle="Joined when you go out with the computer")
        self.hotspot_row.connect("notify::selected", self.on_hotspot_row)
        lap.add(self.hotspot_row)
        ask = Adw.SwitchRow(title="Offer the hotspot when Caffeine Mode turns on",
                            active=self.settings.get("hotspot_ask", True))
        ask.connect("notify::active", lambda r, _p: self.save("hotspot_ask", r.get_active()))
        lap.add(ask)
        page.add(lap)
        self.refresh_hotspot_row()

        self.phone_group = Adw.PreferencesGroup(title="Orbit Link phone app",
                                                description="Control this computer from the phone: touchpad, keyboard, "
                                                            "dashboard, apps, commands and screens")
        pair_btn = Gtk.Button(label="Pair phone…", valign=Gtk.Align.CENTER, css_classes=["suggested-action", "pill"])
        pair_btn.connect("clicked", lambda *_: self.phone_pair_dialog())
        self.phone_group.set_header_suffix(pair_btn)
        self.device_rows = []
        page.add(self.phone_group)
        away = Adw.PreferencesGroup(title="Away from home", visible=False)
        sw = Adw.SwitchRow(title="Reach this computer from other networks", active=self.settings.get("away", False),
                           subtitle="Your phone needs it on too. Uses the iroh project's public servers: they pass on encrypted data they "
                                    "can't read, but see this computer's internet address. Off: only your own network is used")

        def switch(r, _p):
            self.save("away", r.get_active())
            self.link.request({"t": "away", "on": r.get_active()}, lambda a: a.get("ok") or self.toast("Couldn't switch that"))
        sw.connect("notify::active", switch)
        away.add(sw)
        page.add(away)
        self.away_group = away  # shown by the service's snapshot: only when the core is built in
        self.refresh_devices()

        data = Adw.PreferencesGroup(title="Your data", description=f"Notes, commands and settings live in {CONF_DIR.replace(os.path.expanduser('~'), '~')}")
        for title, sub, icon, cb in (("Back up", "Save notes, commands and settings to one file", "ph-export-symbolic", self.backup),
                                     ("Open the folder", CONF_DIR, "ph-folder-simple-symbolic",
                                      lambda: Gtk.FileLauncher.new(Gio.File.new_for_path(CONF_DIR)).launch(self, None, None))):
            r = Adw.ActionRow(title=title, subtitle=sub, activatable=True)
            r.add_prefix(Gtk.Image(icon_name=icon))
            r.connect("activated", lambda *_, cb=cb: cb())
            data.add(r)
        page.add(data)

        help_ = Adw.PreferencesGroup(title="Help")
        for title, sub, icon, cb in (("Setup guide", "Check this computer, fix what's missing, pair a phone",
                                      "ph-wrench-symbolic", lambda: self.open_setup_guide("computer")),
                                     ("Feature tour", "A quick look at everything Orbit Link does",
                                      "ph-compass-symbolic", self.open_tour)):
            r = Adw.ActionRow(title=title, subtitle=sub, activatable=True)
            r.add_prefix(Gtk.Image(icon_name=icon))
            r.add_suffix(Gtk.Image(icon_name="ph-caret-right-symbolic"))
            r.connect("activated", lambda *_, cb=cb: cb())
            help_.add(r)
        page.add(help_)

        about = Adw.PreferencesGroup(title="About")
        a = Adw.ActionRow(title="Orbit Link", subtitle="Your phone and this computer, as one. Calls over Bluetooth "
                                                  "hands-free aren't supported yet.")
        a.add_prefix(Gtk.Image(file=LOGO, pixel_size=32))
        about.add(a)
        page.add(about)
        self.check_health()
        return page

    def check_health(self, probe=False):
        def mark(row, ok, sub):
            row.set_subtitle(sub)
            for c in ("ok", "bad"):
                row.dot.remove_css_class(c)
            row.dot.add_css_class("ok" if ok else "bad")
        ph = self.ph
        mark(self.h_link, ph["online"], f"Connected to {tidy_name(ph['name']) or 'the phone'}" if ph["online"]
             else "Phone not connected. Open Orbit Link on the phone, on the same Wi-Fi")
        svc = self.daemon_up  # the window's own line to it: no need to ask systemd
        mark(self.h_svc, svc, "Running" if svc else "Off. " + ("Open Orbit Link again" if WIN else "Run: systemctl --user enable --now orbit-link"))
        self.h_adb.set_subtitle("Looking for the phone…" if probe else "Click Check to test")
        if probe:  # find_adb never prompts; it may reconnect on its own
            self.find_adb(lambda serial: mark(self.h_adb, bool(serial), "Ready" if serial
                                              else "Couldn't reach it. Turn on Wireless debugging, or pair again"))

    def backup(self):
        dlg = Gtk.FileDialog(title="Back up Orbit Link", initial_name=f"orbit-backup-{time.strftime('%Y-%m-%d')}.json")

        def done(d, res):
            try:
                path = d.save_finish(res).get_path()
            except GLib.Error:
                return
            out = {}
            for name in ("notes.json", "commands.json", "settings.json"):
                try:
                    with open(os.path.join(CONF_DIR, name)) as f:
                        out[name] = json.load(f)
                except (OSError, ValueError):
                    pass
            with open(path, "w") as f:
                json.dump(out, f, indent=1)
            self.toast("Backed up")
        dlg.save(self, None, done)

    def refresh_devices(self):
        for r in self.device_rows:
            self.phone_group.remove(r)
        self.device_rows = []
        try:
            with open(DEVICES) as f:
                devices = json.load(f)
        except (OSError, ValueError):
            devices = {}
        running = self.daemon_up
        if not running:
            r = text_row("Background service is off", "Open Orbit Link again" if WIN else "systemctl --user enable --now orbit-link")
            r.add_prefix(badge_icon("ph-warning-symbolic", "violet"))
            self.device_rows.append(r)
        for h, d in sorted(devices.items(), key=lambda kv: -kv[1].get("last_seen", 0)):
            seen = time.strftime("%d %b, %H:%M", time.localtime(d.get("last_seen", 0)))
            r = text_row(tidy_name(d.get("name", "Phone")), f"Last connected {seen}")
            r.add_prefix(badge_icon("ph-device-mobile-symbolic"))
            r.add_suffix(icon_button("ph-trash-symbolic", "Remove this phone", lambda h=h: self.forget_device(h)))
            self.device_rows.append(r)
        if not devices and running:
            self.device_rows.append(text_row("No phone paired yet", "Install Orbit Link on the phone, then pair"))
        for r in self.device_rows:
            self.phone_group.add(r)

    def forget_device(self, h):
        try:
            with open(DEVICES) as f:
                devices = json.load(f)
            devices.pop(h, None)
            tmp = DEVICES + ".tmp"
            with open(tmp, "w") as f:
                json.dump(devices, f, indent=1)
            os.replace(tmp, DEVICES)
        except (OSError, ValueError) as e:
            return self.toast(f"Couldn't remove: {e}")
        self.refresh_devices()
        self.toast("Phone removed; it can't control this computer any more")

    def phone_pair_dialog(self):
        if getattr(self, "pairing_asked", False):
            return  # a second click while the first is still on its way
        self.pairing_asked = True

        def ask():
            try:
                return place.pair_info(ORBITD)
            except (OSError, ValueError, subprocess.SubprocessError) as e:
                return e

        def got(info):
            self.pairing_asked = False
            if isinstance(info, Exception):
                return self.toast(f"Background service problem: {info}")
            self.show_pair_dialog(info)
        in_thread(ask, got)

    def show_pair_dialog(self, info):
        os.makedirs(CONF_DIR, exist_ok=True)

        join = {"link": ""}

        def fresh():
            """A new one-time code and its QR; the dialog swaps one in before the last expires."""
            code = new_code()
            self.link.request({"t": "core_link"}, lambda r: join.update(link=r.get("link", "")) or redraw(code))
            fd = os.open(PAIRING, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump({"code": code, "expires": time.time() + 300, "fails": 0}, f)
            return code, qr(code), time.time() + 300

        def qr(code):
            import qrcode
            buf = io.BytesIO()
            qrcode.make(pairing_uri(info, code, join["link"]), border=2, box_size=8).save(buf, format="PNG")
            return Gdk.Texture.new_from_bytes(GLib.Bytes.new(buf.getvalue()))

        def redraw(code):
            if join["link"] and state.get("code") == code:
                pic.set_paintable(qr(code))

        code, tex, expires = fresh()

        d = Adw.Dialog(title="Pair phone", content_width=380)
        tv = Adw.ToolbarView()
        tv.add_top_bar(Adw.HeaderBar())
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin_start=24, margin_end=24,
                      margin_bottom=24)
        box.append(Gtk.Label(label="Open Orbit Link on your phone and scan this code", wrap=True,
                             justify=Gtk.Justification.CENTER, css_classes=["title-4"]))
        pic = Gtk.Picture(paintable=tex, width_request=260, height_request=260, css_classes=["card"],
                          halign=Gtk.Align.CENTER, overflow=Gtk.Overflow.HIDDEN)
        box.append(pic)
        typed = Gtk.Label(label=f"Or type  {info['host']}  and code  {code}", css_classes=["dim-label"], selectable=True)
        box.append(typed)
        left = Gtk.Label(css_classes=["caption", "dim-label"])
        box.append(left)
        state = {"expires": expires, "code": code}

        def tick():
            if d.get_root() is None and d.get_parent() is None:
                return False
            remaining = state["expires"] - time.time()
            if remaining < 15:  # swap in a new code before this one dies, so the QR on screen always works
                c, t, state["expires"] = fresh()
                state["code"] = c
                pic.set_paintable(t)
                typed.set_label(f"Or type  {info['host']}  and code  {c}")
                remaining = state["expires"] - time.time()
            m, sec = divmod(int(remaining - 15), 60)
            left.set_label(f"Works once · a new code appears in {m}:{sec:02d}")
            return True
        tick()
        GLib.timeout_add_seconds(1, tick)
        tv.set_content(box)
        d.set_child(tv)
        before = os.path.getmtime(DEVICES) if os.path.exists(DEVICES) else 0

        def poll():
            if os.path.exists(DEVICES) and os.path.getmtime(DEVICES) != before and not os.path.exists(PAIRING):
                d.close()
                self.toast("Phone paired")
                return False
            return d.get_root() is not None or d.get_parent() is not None

        def closed(*_):
            if os.path.exists(PAIRING):
                os.remove(PAIRING)  # an unused code must not stay valid after the dialog closes
            self.refresh_devices()
        d.connect("closed", closed)
        GLib.timeout_add(1000, poll)
        d.present(self)
        GLib.idle_add(typed.select_region, 0, 0)  # it takes the focus first, which would highlight all of it

    def refresh_hotspot_row(self):
        in_thread(place.saved_wifi, self.fill_hotspot_row)

    def fill_hotspot_row(self, nets):
        self.hotspot_nets = ["Not set"] + nets
        cur = self.settings.get("hotspot", "")
        if cur and cur not in self.hotspot_nets:
            self.hotspot_nets.append(cur)
        self.syncing = True
        self.hotspot_row.set_model(Gtk.StringList.new(self.hotspot_nets))
        self.hotspot_row.set_selected(self.hotspot_nets.index(cur) if cur else 0)
        self.syncing = False

    def on_hotspot_row(self, row, _p):
        if not self.syncing and getattr(self, "hotspot_nets", None):
            i = row.get_selected()
            self.save("hotspot", self.hotspot_nets[i] if 0 < i < len(self.hotspot_nets) else "")

    def set_mode(self, mode):
        self.save("mode", mode)
        self.get_application().apply_theme()

    def save(self, key, value):
        self.settings[key] = value
        save_settings(self.settings)

    def refresh_laptop(self):
        pct, status = place.battery()
        self.awake.set_subtitle("Stays awake with the lid closed · warns at 20%, sleeps at 10%"
                                + (f" · now {pct}% {status.lower()}" if pct is not None else ""))
        self.refresh_screen()

    # ---------- Caffeine Mode (keep awake with the lid closed) and the going-out hotspot ----------
    def refresh_awake(self):
        on = self.ph["awake"]
        self.syncing = True
        self.awake.set_active(on)
        self.caffeine.set_active(on)
        self.syncing = False

    def on_awake_toggled(self, row, _):
        if not self.syncing:
            self.set_awake(row.get_active())

    def set_awake(self, on):
        if on == self.ph["awake"]:
            return

        def done(r):
            if r.get("ok") and on and self.settings.get("hotspot_ask", True) and self.ph["online"]:
                self.offer_hotspot()
        self.ask({"t": "awake", "on": on}, "Caffeine Mode on: stays awake with the lid closed" if on
                 else "Caffeine Mode off: the computer sleeps normally again", done)

    def build_caffeine_popover(self):
        pop = Gtk.Popover(css_classes=["caf-pop"], has_arrow=True)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_start=6, margin_end=6,
                      margin_top=6, margin_bottom=4, width_request=340)

        def block(icon, title, text, cls):
            row = Gtk.Box(spacing=12)
            row.append(Gtk.Image(icon_name=icon, valign=Gtk.Align.START, css_classes=[cls], pixel_size=20))
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            col.append(Gtk.Label(label=title, xalign=0, css_classes=["who"]))
            col.lbl = Gtk.Label(label=text, xalign=0, wrap=True, max_width_chars=40, css_classes=["sub", "small"])
            col.append(col.lbl)
            row.append(col)
            row.text = col.lbl
            return row
        box.append(block("ph-coffee-fill-symbolic", "Caffeine Mode is on",
                         "Stays awake with the lid closed · sleeps at 10% battery", "acc-ink"))
        box.append(Gtk.Separator())
        q = block("ph-wifi-high-symbolic", "Going out with the computer?", "", "sub")
        self.caf_q = q.text
        box.append(q)
        self.caf_pick = Gtk.DropDown(model=Gtk.StringList.new([]), visible=False)
        box.append(self.caf_pick)
        btns = Gtk.Box(spacing=8, halign=Gtk.Align.END)
        later = Gtk.Button(label="Not now", css_classes=["btn"])
        later.connect("clicked", lambda *_: pop.popdown())
        go = Gtk.Button(css_classes=["btn", "primary"])
        go.set_child(Adw.ButtonContent(icon_name="ph-broadcast-symbolic", label="Turn on hotspot"))
        go.connect("clicked", lambda *_: (pop.popdown(), self.hotspot(True)))
        btns.append(later)
        btns.append(go)
        box.append(btns)
        ask = Gtk.CheckButton(label="Ask me every time", active=self.settings.get("hotspot_ask", True))
        ask.add_css_class("small")
        ask.connect("toggled", lambda b: self.save("hotspot_ask", b.get_active()))
        box.append(ask)
        pop.set_child(box)
        return pop

    def offer_hotspot(self):
        in_thread(place.saved_wifi, self.show_offer)

    def show_offer(self, nets):
        cur = self.settings.get("hotspot", "")
        name = tidy_name(self.ph["name"]) or "the phone"
        if cur:
            self.caf_q.set_label(f"Turn on {name}'s hotspot and move this computer onto it ({cur}). "
                                 "Your home Wi-Fi comes back by itself when you turn it off.")
            self.caf_pick.set_visible(False)
        else:
            self.caf_q.set_label(f"Pick {name}'s hotspot once; Orbit Link then joins it whenever you go out.")
            self.caf_pick.set_model(Gtk.StringList.new(nets))
            self.caf_pick.set_visible(bool(nets))
        self.caf_pop.popup()

    def hotspot(self, on):
        if on and not self.settings.get("hotspot"):
            item = self.caf_pick.get_selected_item()
            if not item:
                return self.toast("Join the phone's hotspot once in your Wi-Fi settings, then try again")
            self.save("hotspot", item.get_string())
            self.refresh_hotspot_row()
        self.ask({"t": "hotspot", "on": on}, then=lambda r: r.get("ok") and r.get("msg") and self.toast(r["msg"]))

    # ---------- phone as a second screen (screen.py owns the virtual output and the stream) ----------
    def refresh_screen(self):
        def got(st):
            self.screen_on, self.screen_size = bool(st.get("on")), st.get("size", "")
            self.layout = st.get("layout") or self.layout
            self.refresh_screen_labels()
        self.link.request({"t": "screen", "do": "status"}, got)

    def refresh_screen_labels(self):
        self.syncing = True
        self.screen_switch.set_active(self.screen_on)
        self.syncing = False
        self.text_size.select(self.layout.get("text", "M"))
        self.orient.select("portrait" if self.layout.get("portrait") else "landscape")
        name, size = self.lap_mon if self.lap_mon else ("", "")
        self.desk.update(self.layout, self.screen_on, f"{name} · {size}" if name else "This computer", self.lap_wall)

    def on_desk_moved(self, side):
        self.set_layout(side=side)

    def on_desk_rotated(self):
        self.set_layout(portrait=not self.layout.get("portrait"))

    def set_layout(self, side=None, portrait=None, text=None):
        lay = dict(self.layout)
        if side:
            lay["side"] = side
        if portrait is not None:
            lay["portrait"] = portrait
        if text:
            lay["text"] = text
        self.layout = lay
        self.refresh_screen_labels()
        self.link.request({"t": "screen", "do": "layout", "side": lay["side"], "orient": "portrait" if lay["portrait"] else "landscape",
                           "text": lay["text"]}, lambda r: None if r.get("ok") else self.toast(self.screen_error(r)))

    @staticmethod
    def screen_error(r):
        return str(r.get("error") or r.get("msg") or "Couldn't do that")[-160:]

    def screen_do(self, do):
        self.link.request({"t": "screen", "do": do}, lambda r: None if r.get("ok") else self.toast(self.screen_error(r)))

    def on_screen_switch(self, sw, _p):
        if not self.syncing and sw.get_active() != self.screen_on:
            self.toggle_screen(sw.get_active())

    def toggle_screen(self, on):
        self.screen_switch.set_sensitive(False)

        def done(r):
            self.screen_switch.set_sensitive(True)
            if not r.get("ok"):
                self.toast(self.screen_error(r))
            elif on:
                self.toast("Second screen is on. In Orbit Link on the phone, tap the phone beside the computer")
            self.refresh_screen()
        self.link.request({"t": "screen", "on": on}, done)

    # ---------- scrcpy / adb ----------
    def stream_args(self, app=False):
        size = QUALITY[self.settings["quality"]][1]
        a = ["--video-codec=h264", f"--max-fps={FPS[self.settings['fps']]}"]  # h264 = cheapest to decode here
        if size:
            a.append(f"--max-size={size}")
        if not self.settings["audio"]:
            a.append("--no-audio")
        if self.settings["screen_off"] and not app:
            a.append("--turn-screen-off")
        return a

    def mirror(self):
        if self.mirror_proc:
            return self.toast("The phone's window is already open: look in your taskbar or other workspaces")
        if not self.settings["mirror_adb"]:  # Orbit Link's own link: nothing to set up
            if not self.ph["online"]:
                return self.toast("Open Orbit Link on the phone first")

            def closed(ok, out):
                self.mirror_proc = None
                if not ok and out.strip():
                    self.toast(f"Mirror: {last_error(out)}")
            size = QUALITY[self.settings["quality"]][1] or 3840
            self.mirror_proc = run([sys.executable, "-I", os.path.join(HERE, "mirror.py"), "--max", str(size),
                                    "--fps", str(FPS[self.settings["fps"]])], closed)
            return self.toast("Tap “Start now” on the phone")

        def go(serial):
            if not serial:
                return
            name = self.h_name.get_label() or "Phone"

            def ended(ok, out):
                self.mirror_proc = None
                if not ok:
                    self.toast(f"Mirror: {last_error(out)}")
            self.mirror_proc = run(["scrcpy", "-s", serial, "--window-title", name] + self.stream_args(), ended)
            self.toast("Opening mirror…")
        self.with_adb(go)

    def find_adb(self, cb):
        """cb(serial or None) without prompting. Tries, in order: a live connection; the classic port 5555
        (Settings switch, survives laptop restarts until the phone reboots); Wireless debugging found over
        mDNS, asking the phone to switch it back on first. Pairing keys persist, so none of these needs a PIN."""
        ip = self.ph["ip"] or None
        tcp = f"{ip}:5555" if ip and self.settings.get("adb_tcp") else None

        def done(serial):
            # Wireless debugging works: switch on port 5555 too, so the next restart needs nothing
            if serial and tcp and serial != tcp:
                return run(["adb", "-s", serial, "tcpip", "5555"], lambda *_: GLib.timeout_add_seconds(
                    2, lambda: run(["adb", "connect", tcp], lambda *_: run(
                        ["adb", "devices"], lambda _o, o: cb(adb_serial(o, ip) or serial))) and False))
            cb(serial)

        def listed(_ok, out):
            serial = adb_serial(out, ip)
            if serial:
                return cb(serial)
            if tcp:
                return run(["adb", "connect", tcp], lambda ok, o: run(["adb", "devices"], after_tcp))
            wake()

        def after_tcp(_ok, out):
            serial = adb_serial(out, ip)
            cb(serial) if serial else wake()

        def wake():
            if not self.ph["online"]:
                return look(0)
            self.link.request({"t": "adb_wifi"}, lambda r: GLib.timeout_add_seconds(
                2 if r.get("ok") else 0, lambda: look(0) and False))

        def look(tries):
            # adb's mDNS browser needs a few seconds after the adb server starts (right after boot)
            def got(_ok, out):
                addr = mdns_connect_addr(out, ip)
                if addr:
                    return run(["adb", "connect", addr], lambda *_: run(["adb", "devices"],
                                                                          lambda _o, o: done(adb_serial(o, ip))))
                if tries < 4:
                    return GLib.timeout_add_seconds(2, lambda: look(tries + 1) and False)
                cb(None)
            run(["adb", "mdns", "services"], got)
        run(["adb", "devices"], listed)

    def allow_adb_wifi(self):
        """One-time grant, run over the adb link the user already paired; the phone app can't grant it itself."""
        def go(serial):
            if not serial:
                return
            run(["adb", "-s", serial, "shell", "pm", "grant", "io.github.sbferdous.orbitlink", "android.permission.WRITE_SECURE_SETTINGS"],
                lambda ok, out: self.toast("Done: the phone turns Wireless debugging back on when Orbit Link needs it" if ok
                                           else f"Couldn't allow it: {last_error(out)}"))
        self.with_adb(go)

    def with_adb(self, cb):
        """Like find_adb, but walks the user through pairing when nothing is connected."""
        self.find_adb(lambda s: cb(s) if s else self.pair_dialog(self.ph["ip"] or None, cb))

    def pair_dialog(self, ip, then):
        d = Adw.AlertDialog(heading="Pair for mirroring (once)",
                            body="On the phone: Settings → System → Developer options → Wireless debugging → "
                                 "Pair device with pairing code. Type what it shows here.")
        lb = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
        addr = Adw.EntryRow(title="IP address & port", text=f"{ip}:" if ip else "")
        code = Adw.EntryRow(title="Pairing code", input_purpose=Gtk.InputPurpose.DIGITS)
        lb.append(addr)
        lb.append(code)
        d.set_extra_child(lb)
        d.add_response("cancel", "Cancel")
        d.add_response("pair", "Pair")
        d.set_response_appearance("pair", Adw.ResponseAppearance.SUGGESTED)
        d.set_default_response("pair")

        def resp(_d, r):
            if r != "pair":
                return
            a, c = addr.get_text().strip(), code.get_text().strip()
            if not re.fullmatch(r"[\w.\-]+:\d{2,5}", a) or not c.isdigit():
                return self.toast("Need an address like 192.168.0.103:41234 and the 6-digit code")

            def paired(ok, out):
                if not (ok and "Success" in out):
                    return self.toast(f"Pairing failed: {last_error(out)}")
                self.toast("Paired. Connecting…")
                # mDNS needs a moment to announce the connect port after pairing.
                GLib.timeout_add_seconds(2, lambda: self.find_adb(
                    lambda s: (then(s) if then else self.toast("Ready to mirror")) if s
                    else self.toast("Paired, but couldn't connect: keep Wireless debugging on")) and False)
            run(["adb", "pair", a, c], paired)
        d.connect("response", resp)
        d.present(self)


def load_fonts():
    """Make the bundled UI face available to this process only (fontconfig app fonts); no install needed."""
    if WIN:
        gi.require_version("PangoCairo", "1.0")
        from gi.repository import PangoCairo
        for f in glob.glob(os.path.join(ASSETS, "fonts", "*.ttf")):
            PangoCairo.FontMap.get_default().add_font_file(f)
        return
    import ctypes
    try:
        fc = ctypes.CDLL("libfontconfig.so.1")
    except OSError:
        return
    fc.FcConfigAppFontAddFile.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    for f in glob.glob(os.path.join(ASSETS, "fonts", "*.ttf")):
        fc.FcConfigAppFontAddFile(None, f.encode())


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID)

    def do_startup(self):
        Adw.Application.do_startup(self)
        load_fonts()
        display = Gdk.Display.get_default()
        Gtk.IconTheme.get_for_display(display).add_search_path(os.path.join(ASSETS, "icons"))
        css = Gtk.CssProvider()
        css.load_from_string(CSS + live.CSS + player.CSS + notepad.CSS + gallery.CSS + details.CSS)
        Gtk.StyleContext.add_provider_for_display(display, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.theme = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(display, self.theme, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
        Adw.StyleManager.get_default().connect("notify::dark", lambda *_: self.apply_theme(False))
        self.apply_theme()

    def apply_theme(self, scheme=True):
        st = load_settings()
        sm = Adw.StyleManager.get_default()
        if scheme:
            sm.set_color_scheme({"light": Adw.ColorScheme.FORCE_LIGHT, "dark": Adw.ColorScheme.FORCE_DARK}.get(
                st.get("mode"), Adw.ColorScheme.DEFAULT))
        self.theme.load_from_string(style_css(sm.get_dark()))

    def do_activate(self):
        first = self.props.active_window is None
        if first and not os.path.exists(SOCK):  # just installed: the service starts at next login, so start it now
            place.start_service()
        win = self.props.active_window or Window(self)
        win.present()
        if first and not win.settings.get("setup_done"):
            GLib.idle_add(lambda: win.open_setup_guide() and False)
        if START_PAGE:
            win.select_nav(START_PAGE)


guide.run, guide.tidy_name = run, tidy_name
START_PAGE = None
if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--page":  # phone-hub --page messages
        START_PAGE = sys.argv.pop(2)
        sys.argv.pop(1)
    if sys.argv[1:] == ["--selftest"]:
        selftest()
        sys.exit(0)
    sys.exit(App().run(sys.argv))
