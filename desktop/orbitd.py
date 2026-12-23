#!/usr/bin/env python3
"""orbitd: lets the Orbit phone app control this laptop.

Transport: WebSocket over TLS (self-signed cert; the phone pins its SHA-256 fingerprint from the
pairing QR). Auth: a one-time pairing code (written by the Orbit window, valid 5 min) is exchanged
for a long-lived device token; only token hashes are stored. Input goes through /dev/uinput, so
it works on any compositor. Idle cost ~0: nothing runs until a phone connects.
"""
import asyncio
import base64
import datetime
import errno
import functools
import glob
import hashlib
import hmac
import json
import os
import re
import urllib.parse
import urllib.request
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))  # python -I leaves this folder out
import place  # noqa: E402

WIN = sys.platform == "win32"  # winhost.py then stands in for everything here that is Linux's own
CONF_DIR = os.environ.get("ORBIT_CONFIG") or (os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "Orbit Link") if WIN else
                                              os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")), "orbit"))
TLS_DIR = os.path.join(CONF_DIR, "tls")
DEVICES = os.path.join(CONF_DIR, "devices.json")
PAIRING = os.path.join(CONF_DIR, "pairing.json")
COMMANDS = os.path.join(CONF_DIR, "commands.json")
NOTES = os.path.join(CONF_DIR, "notes.json")
BOARD = os.path.join(CONF_DIR, "board.json")  # the whiteboard everyone draws on
BOARD_MAX, INK_MAX = 4000, 6000
BOARD_OPS = ("board", "board_ink", "board_erase", "board_undo", "board_clear")  # strokes kept (the oldest go first); points in one stroke
BATLOG = os.path.join(CONF_DIR, "battery.json")  # each phone's charge over the last two days, for the battery page
BUSYLOG = os.path.join(CONF_DIR, "busy.json")  # how busy a computer without a battery was, hour by hour, for the phone's Power panel
WALLPAPER = os.path.join(CONF_DIR, "wallpaper")
SCREEN = os.path.join(os.path.dirname(os.path.realpath(__file__)), "screen.py")
PORT = 47391
DISCOVERY_PORT = 47392
MAX_WALLPAPER = 12 * 1024 * 1024
SETTINGS = os.path.join(CONF_DIR, "settings.json")  # the Orbit window's settings (hotspot network lives there)
DMS_SESSION = os.path.expanduser("~/.local/state/DankMaterialShell/session.json")

DEFAULT_COMMANDS = [
    {"id": "lock", "name": "Lock screen", "icon": "lock", "cmd": "loginctl lock-session"},
    {"id": "sleep", "name": "Sleep", "icon": "bedtime", "cmd": "systemctl suspend", "confirm": True},
    {"id": "mute", "name": "Mute / unmute", "icon": "volume_off", "cmd": "wpctl set-mute @DEFAULT_AUDIO_SINK@ toggle"},
    {"id": "screenshot", "name": "Screenshot", "icon": "screenshot",
     "cmd": "mkdir -p ~/Pictures/Screenshots && grim ~/Pictures/Screenshots/orbit-$(date +%F-%H%M%S).png"},
    {"id": "reboot", "name": "Restart", "icon": "restart_alt", "cmd": "systemctl reboot", "confirm": True},
    {"id": "poweroff", "name": "Shut down", "icon": "power_settings_new", "cmd": "systemctl poweroff", "confirm": True},
]


KINDS = ("shell", "terminal", "url", "app")
ICONS = ("terminal", "lock", "bedtime", "volume_off", "screenshot", "restart_alt", "power_settings_new", "language",
         "apps", "code", "music_note", "folder", "bolt", "build", "sync", "download", "coffee", "star")
TERMS = {"foot": [], "ghostty": ["-e"], "kitty": [], "alacritty": ["-e"], "ptyxis": ["--"], "gnome-terminal": ["--"]}


# ---------------- pure helpers (covered by --selftest) ----------------
def clean_command(c, taken):
    """A command the phone wants to save -> the stored form, or None if it isn't valid. taken: ids in use."""
    if not isinstance(c, dict):
        return None
    name, kind, cmd = str(c.get("name", "")).strip()[:40], c.get("kind", "shell"), str(c.get("cmd", "")).strip()
    if not name or kind not in KINDS or not cmd or len(cmd) > 2000:
        return None
    if kind == "url" and not re.match(r"https?://\S+$", cmd):
        return None
    if kind == "app" and not re.fullmatch(r"[\w.\-]+(\.desktop)?", cmd):
        return None
    cid = str(c.get("id") or "")
    if not re.fullmatch(r"[\w\-]{1,40}", cid):
        base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:30] or "cmd"
        cid, n = base, 2
        while cid in taken:
            cid, n = f"{base}-{n}", n + 1
    icon = c.get("icon") if c.get("icon") in ICONS else "terminal"
    return {"id": cid, "name": name, "kind": kind, "cmd": cmd, "icon": icon, "confirm": bool(c.get("confirm"))}


NOTE_IMAGES = os.path.join(CONF_DIR, "note-images")  # pictures in notes, <sha256>.jpg; a note keeps only the hash
LATEST = 4102444800  # 2100-01-01: a time past this is garbage


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError, OverflowError):
        return 0


def pickup_items(clips, media, now):
    """Pick up here: what you were just doing on the phone, ready to go on with on this computer. The phone's music
    or video (found by its name: Android doesn't tell an app's own link) and the links copied or shared there.
    shortcut: open browser tabs would need Android's Accessibility service to read, which Play allows only for
    accessibility; links reach here when copied or shared instead."""
    items = []
    if media and media.get("title"):
        app, title, artist = str(media.get("app", "")), str(media["title"]), str(media.get("artist", ""))
        if "spotify" in app.lower():
            url = "https://open.spotify.com/search/" + urllib.parse.quote(f"{title} {artist}".strip())
        else:
            url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(f"{title} {artist}".strip())
        pos = int(media.get("pos") or 0) // 1000
        items.append({"kind": "video" if "youtube" in app.lower() else "music", "title": title, "app": app or "Phone",
                      "sub": f"you were at {pos // 60}:{pos % 60:02d}" if pos else artist, "url": url,
                      "time": int(now * 1000)})
    for c in clips:
        t = c["text"].strip()
        if c.get("from") == "laptop" or not re.fullmatch(r"https?://[^\s]{3,2000}", t):
            continue
        u = urllib.parse.urlsplit(t)
        host = (u.hostname or "").removeprefix("www.")
        leaf = next((x for x in reversed(u.path.split("/")) if x), "")
        words = urllib.parse.unquote(re.sub(r"\.(html?|php|aspx?)$", "", leaf)).replace("-", " ").replace("_", " ").strip()
        maps = "maps" in host or "/maps" in u.path
        items.append({"kind": "map" if maps else "web", "title": "A place on the map" if maps else
                      (words[:1].upper() + words[1:] if len(words) > 3 and not words.isdigit() else host),
                      "app": "From the phone", "sub": host, "url": t, "time": int(c["time"]) * 1000})
    return items[:3]


def clean_ink(m):
    """A piece of a whiteboard stroke from a device: its id, who drew it, colour, width, tool, and new points
    [x, y, pressure], each 0..1 over the board. None when it isn't one."""
    sid = str(m.get("stroke") or m.get("id", ""))[:48]  # ("id" is the request's own number when the window asks)
    pts = []
    for q in (m.get("pts") or [])[:INK_MAX] if isinstance(m.get("pts"), list) else []:
        try:
            pts.append([round(min(1.0, max(0.0, float(v))), 4) for v in (q[0], q[1], q[2] if len(q) > 2 else .5)])
        except (TypeError, ValueError, IndexError):
            continue
    if not sid or not pts:
        return None
    c = str(m.get("c", ""))
    try:
        w = min(40.0, max(.5, float(m.get("w", 3))))
    except (TypeError, ValueError):
        w = 3.0
    return {"id": sid, "dev": str(m.get("dev", ""))[:40], "c": c if re.fullmatch(r"#[0-9a-fA-F]{6}", c) else "#ececec",
            "w": w, "tool": "marker" if m.get("tool") == "marker" else "pen", "pts": pts}


def clean_note(n, now):
    """A note from either side -> stored form, or None. Keeps the id so edits replace the same note.
    `text` stays the body and `done` the tick: phone apps from before titles and checklists still show both."""
    if not isinstance(n, dict):
        return None
    items = n.get("items") if isinstance(n.get("items"), list) else []
    items = [{"text": str(i.get("text", "")).strip()[:500], "done": bool(i.get("done"))} for i in items[:200] if isinstance(i, dict)]
    images = n.get("images") if isinstance(n.get("images"), list) else []
    images = list(dict.fromkeys(s for s in images if isinstance(s, str) and re.fullmatch(r"[0-9a-f]{64}", s)))[:10]
    title, text = " ".join(str(n.get("title", "")).split())[:200], str(n.get("text", "")).strip()[:20000]
    items = [i for i in items if i["text"]]
    if not (title or text or items or images):
        return None
    nid = str(n.get("id") or "")
    if not re.fullmatch(r"[0-9a-f]{12}", nid):
        nid = secrets.token_hex(6)
    t, remind = _int(n.get("time")), _int(n.get("remind"))
    return {"id": nid, "title": title, "text": text, "done": bool(n.get("done")), "time": t if 0 < t < LATEST else now,
            "pinned": bool(n.get("pinned")), "items": items, "remind": remind if 0 < remind < LATEST else 0,
            "reminded": bool(n.get("reminded")), "images": images}


def next_reminder(notes):
    """The note whose reminder rings next (one missed while the computer was off rings at once), or None."""
    due = [n for n in notes if isinstance(n, dict) and type(n.get("remind")) is int and n["remind"] > 0
           and not n.get("reminded") and not n.get("done")]
    return min(due, key=lambda n: n["remind"], default=None)


def store_note_image(path):
    """A picture the window picked -> a private JPEG copy, at most 1600 px, named by its SHA-256. Runs on a thread."""
    try:
        import gi
        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf
        fmt, w, h = GdkPixbuf.Pixbuf.get_file_info(path)
        if not fmt or w * h > 100_000_000 or os.path.getsize(path) > 64 << 20:
            return {"ok": False, "msg": "That isn't a picture Orbit Link can read"}
        k = min(1, 1600 / max(w, h))
        pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, max(1, round(w * k)), max(1, round(h * k)), True)
        pb = pb.apply_embedded_orientation() or pb
        if pb.get_has_alpha():  # JPEG has no alpha: flatten onto white, like paper
            flat = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, pb.get_width(), pb.get_height())
            flat.fill(0xffffffff)
            pb.composite(flat, 0, 0, pb.get_width(), pb.get_height(), 0, 0, 1, 1, GdkPixbuf.InterpType.NEAREST, 255)
            pb = flat
        ok, data = pb.save_to_bufferv("jpeg", ["quality"], ["85"])
        data = bytes(data)
    except Exception:  # noqa: BLE001 -- GLib.Error, no GdkPixbuf, a file that went away: say so, never crash
        return {"ok": False, "msg": "Couldn't read that picture"}
    sha = hashlib.sha256(data).hexdigest()
    os.makedirs(NOTE_IMAGES, mode=0o700, exist_ok=True)
    tmp = os.path.join(NOTE_IMAGES, sha + ".tmp")
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
        f.write(data)
    os.replace(tmp, os.path.join(NOTE_IMAGES, sha + ".jpg"))  # also new mtime: a picture put again isn't pruned yet
    return {"ok": True, "sha": sha}


def read_note_image(sha):
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha):
        return {"ok": False, "msg": "No such picture"}
    try:
        with open(os.path.join(NOTE_IMAGES, sha + ".jpg"), "rb") as f:
            return {"ok": True, "sha": sha, "jpeg": base64.b64encode(f.read()).decode()}
    except OSError:
        return {"ok": False, "msg": "That picture is gone"}


def prune_note_images(notes, now, grace=600):
    """Deletes pictures no note refers to. A fresh one (just attached, or its note just deleted) waits out
    `grace` seconds first, for the save that uses it or an undo."""
    used = {s for n in notes for s in n.get("images") or []}
    for f in glob.glob(os.path.join(NOTE_IMAGES, "*.jpg")):
        try:
            if os.path.basename(f)[:-4] not in used and os.path.getmtime(f) < now - grace:
                os.remove(f)
        except OSError:
            pass


def command_argv(c, term):
    """How a saved command runs: (shell string) or (argv list) for the detached kinds."""
    kind = c.get("kind", "shell")
    if kind == "url":
        return ["xdg-open", c["cmd"]]
    if kind == "app":
        return ["gtk-launch", c["cmd"]]
    if kind == "terminal":
        return [term, *TERMS.get(os.path.basename(term), ["-e"]), "sh", "-c", c["cmd"] + '; exec "${SHELL:-sh}"']
    return c["cmd"]


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def code_ok(given, pairing, now):
    """Pairing code check: constant-time, unexpired, not burned by too many failures."""
    if not pairing or not isinstance(given, str):
        return False
    if now > pairing.get("expires", 0) or pairing.get("fails", 0) >= 5:
        return False
    return hmac.compare_digest(given.strip().upper(), str(pairing.get("code", "")).upper())


# US layout: char -> (evdev key name, shift)
_US = {**{c: (f"KEY_{c.upper()}", False) for c in "abcdefghijklmnopqrstuvwxyz"},
       **{c: (f"KEY_{c}", True) for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"},
       **{str(d): (f"KEY_{d}", False) for d in range(10)},
       " ": ("KEY_SPACE", False), "\n": ("KEY_ENTER", False), "\t": ("KEY_TAB", False),
       "-": ("KEY_MINUS", False), "_": ("KEY_MINUS", True), "=": ("KEY_EQUAL", False), "+": ("KEY_EQUAL", True),
       "[": ("KEY_LEFTBRACE", False), "{": ("KEY_LEFTBRACE", True), "]": ("KEY_RIGHTBRACE", False),
       "}": ("KEY_RIGHTBRACE", True), "\\": ("KEY_BACKSLASH", False), "|": ("KEY_BACKSLASH", True),
       ";": ("KEY_SEMICOLON", False), ":": ("KEY_SEMICOLON", True), "'": ("KEY_APOSTROPHE", False),
       '"': ("KEY_APOSTROPHE", True), ",": ("KEY_COMMA", False), "<": ("KEY_COMMA", True),
       ".": ("KEY_DOT", False), ">": ("KEY_DOT", True), "/": ("KEY_SLASH", False), "?": ("KEY_SLASH", True),
       "`": ("KEY_GRAVE", False), "~": ("KEY_GRAVE", True), "!": ("KEY_1", True), "@": ("KEY_2", True),
       "#": ("KEY_3", True), "$": ("KEY_4", True), "%": ("KEY_5", True), "^": ("KEY_6", True),
       "&": ("KEY_7", True), "*": ("KEY_8", True), "(": ("KEY_9", True), ")": ("KEY_0", True)}


def keystrokes(text):
    """Text -> [(key name, shift)], or None if any char can't be typed on a US layout."""
    out = []
    for ch in text:
        if ch not in _US:
            return None
        out.append(_US[ch])
    return out


def parse_monitors(wlr_json):
    out = []
    for o in json.loads(wlr_json or "[]"):
        cur = next((m for m in o.get("modes", []) if m.get("current")), None)
        out.append({"name": o["name"], "description": o.get("description", ""), "enabled": bool(o.get("enabled")),
                    "mode": f"{cur['width']}x{cur['height']}@{round(cur['refresh'])}" if cur else "",
                    "internal": o["name"].startswith(("eDP", "LVDS", "DSI"))})
    return out


def monitor_change_ok(monitors, name, on):
    """Refuse to switch off the last enabled screen: there would be no way back from the laptop."""
    if not any(m["name"] == name for m in monitors):
        return False
    if on:
        return True
    return any(m["enabled"] and m["name"] != name for m in monitors)


def image_kind(data):
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def selftest():
    assert asyncio.run(exe("orbit-no-such-tool")) == (False, "orbit-no-such-tool isn't installed")
    assert far_ip(["127.0.0.1", "192.168.1.5", "100.101.2.3"]) == "100.101.2.3" and far_ip(["100.12.0.1", "10.0.0.2"]) is None
    far_ip()  # reads this computer's interfaces without failing
    async def busy():  # a taken port: wait for it, don't crash
        tries = []

        async def start():
            tries.append(1)
            if len(tries) == 1:
                raise OSError(errno.EADDRINUSE, "in use")
            return "up"
        real, asyncio.sleep = asyncio.sleep, lambda _s: real(0)
        try:
            return await when_free(start), len(tries)
        finally:
            asyncio.sleep = real
    assert asyncio.run(busy()) == ("up", 2)
    assert secret("/h/.ssh/id_ed25519", "/h") and secret("/h/.config/orbit", "/h") and secret("/h/.gnupg", "/h")
    assert not secret("/h/.sshfoo", "/h") and not secret("/h/Documents/.ssh-notes", "/h") and not secret("/h/.config", "/h")

    async def dropped():  # the phone's link drops mid-question: the window gets an answer and stays connected
        class Gone:
            async def send(self, _m):
                raise websockets.ConnectionClosed(None, None)

        class Out:
            lines = []
            write = lines.append

            async def drain(self):
                pass

            def close(self):
                pass
        hub, reader = Hub(), asyncio.StreamReader()
        hub.phones["p1"], hub.cur = Phone(Gone(), "p1", "Pixel", False), "p1"
        reader.feed_data(b'{"t": "phone_stats", "id": 1}\n{"t": "snapshot", "id": 2}\n')
        reader.feed_eof()
        await hub.local_client(reader, Out())
        return sorted((json.loads(x) for x in Out.lines[1:]), key=lambda r: r["id"])
    if websockets:
        first, second = asyncio.run(dropped())
        assert first["id"] == 1 and first["ok"] is False and second["id"] == 2

    async def no_queue():  # a phone slow to answer doesn't hold back the window's next request
        class Slow:
            async def send(self, m):
                m = json.loads(m)
                if "rid" in m:
                    asyncio.get_running_loop().call_later(.2, hub.waiters[m["rid"]][0].set_result, {"ok": True})

        class Out:
            lines = []
            write = lines.append

            async def drain(self):
                pass

            def close(self):
                pass
        hub, reader = Hub(), asyncio.StreamReader()
        hub.phones["p1"], hub.cur = Phone(Slow(), "p1", "Pixel", False), "p1"
        reader.feed_data(b'{"t": "gallery", "id": 1}\n{"t": "snapshot", "id": 2}\n')
        reader.feed_eof()
        await hub.local_client(reader, Out())
        return [json.loads(x)["id"] for x in Out.lines[1:]]
    assert asyncio.run(no_queue()) == [2, 1]

    async def link_kept():  # a request that fails on this computer answers so; a slow one lets the next through
        class Ws:
            got = []

            async def send(self, m):
                self.got.append(json.loads(m))
        server, ws = Server(""), Ws()

        async def dispatch(t, m, _ws):
            if t == "key":
                raise PermissionError("no uinput")
            await asyncio.sleep(.1 if t == "screen" else 0)
            return {"t": t}
        server.dispatch = dispatch
        await server.answer("key", {"id": 1}, ws)
        slow = asyncio.ensure_future(server.answer("screen", {"id": 2}, ws))
        await server.answer("ping", {"id": 3}, ws)
        await slow
        answered = [(r["id"], r.get("ok")) for r in ws.got]

        async def stats():
            return {"t": "stats"}
        server.laptop.stats, ws.got = stats, []
        watch = asyncio.ensure_future(server.push_stats(ws))
        await asyncio.sleep(.05)
        await server.answer("volume", {}, ws)
        await asyncio.sleep(.4)  # well before the next one on the clock
        watch.cancel()
        assert [r["t"] for r in ws.got] == ["stats", "volume", "stats"], ws.got
        return answered
    assert asyncio.run(link_kept()) == [(1, False), (3, None), (2, None)]

    async def two_phones():  # A asks B something through the laptop, and sends B a file; the windows can switch
        class Ws:
            def __init__(self):
                self.got = []

            async def send(self, m):
                self.got.append(json.loads(m) if isinstance(m, str) else m)

            async def close(self):
                pass
        hub, a, b = Hub(), Ws(), Ws()
        hub.broadcast = lambda ev: asyncio.sleep(0)
        await hub.attach(a, "Pixel", True, "aaa")
        await hub.attach(b, "Galaxy", False, "bbb")
        assert hub.cur == "aaa" and a.got[-1] == {"t": "peers", "you": "aaa", "phones": [
            {"id": "bbb", "name": "Galaxy", "battery": -1, "charging": False}]}
        A, B = hub.phones["aaa"], hub.phones["bbb"]
        assert await hub.relay(A, {"t": "ring", "peer": "bbb", "id": 7}) is None
        asked = b.got[-1]
        assert asked["t"] == "ring" and asked["from"] == "aaa" and asked["from_name"] == "Pixel" and "peer" not in asked
        await hub.event("ack", {"re": asked["rid"], "ok": True}, b)
        assert a.got[-1] == {"ok": True, "id": 7, "from": "bbb"} and not hub.relays
        assert (await hub.relay(A, {"t": "ring", "peer": "nobody", "id": 8}))["ok"] is False
        for bad in ({"t": "touch", "peer": "bbb", "id": 9}, {"t": "hello", "ok": False, "peer": "bbb"},
                    {"t": "type", "s": "x", "peer": "bbb"}):  # the laptop's own kinds never pass between phones
            n = len(b.got)
            assert (await hub.relay(A, bad))["ok"] is False and len(b.got) == n
        await hub.relay(A, {"t": "ring", "peer": "bbb", "id": 10})
        r = b.got[-1]["rid"]
        assert not await hub.event("media", {"t": "media", "player": "x", "a": "PlayPause"}, a) and not A.media  # for the computer's music
        await hub.event("ack", {"re": r, "ok": False}, a)  # A answering its own question to B: ignored
        assert r in hub.relays
        await hub.event("ack", {"re": r, "ok": True}, b)
        assert a.got[-1]["id"] == 10 and a.got[-1]["ok"] is True
        await hub.relay(A, {"t": "file_begin", "fid": "f1", "name": "x.jpg", "size": 3, "peer": "bbb"})
        assert await hub.pipe(A, "f1", b"abc") and b.got[-1] == {"t": "file_chunk", "fid": "f1", "data": "YWJj"}
        assert not await hub.pipe(B, "f1", b"abc")  # only the sender's own chunks are piped
        await hub.relay(A, {"t": "file_end", "fid": "f1", "peer": "bbb"})
        assert not hub.pipes
        assert (await hub.use("bbb"))["ok"] and hub.name == "Galaxy"
        await hub.detach(b)
        assert hub.cur == "aaa" and list(hub.phones) == ["aaa"] and a.got[-1]["phones"] == []
        a2 = Ws()  # the same phone reconnects: the new link counts at once, the old one's late goodbye changes nothing
        await hub.attach(a2, "Pixel", True, "aaa")
        await hub.detach(a)
        assert hub.cur == "aaa" and hub.ws is a2
    if websockets:
        asyncio.run(two_phones())
    n = clean_note({"text": "  buy milk ", "id": "bad"}, 100)
    assert n["text"] == "buy milk" and len(n["id"]) == 12 and n["time"] == 100 and not n["done"]
    assert clean_note({"text": "x", "id": n["id"], "done": 1}, 5)["id"] == n["id"] and clean_note({"text": " "}, 1) is None
    old = clean_note({"id": "0123456789ab", "text": "eggs", "done": True, "time": 50}, 99)  # an old phone's note
    assert old == {"id": "0123456789ab", "title": "", "text": "eggs", "done": True, "time": 50, "pinned": False,
                   "items": [], "remind": 0, "reminded": False, "images": []}
    n = clean_note({"title": "a\nb " * 99, "text": "x" * 30000, "time": "soon", "remind": 10 ** 30, "evil": 1,
                    "items": [{"text": " milk ", "done": 1}, {"text": ""}, "junk", {"text": "y" * 900}] + [{"text": "z"}] * 300,
                    "images": ["a" * 64, "a" * 64, "../../etc/passwd", "A" * 64, 7, "b" * 63] + ["%064x" % i for i in range(20)]}, 7)
    assert len(n["title"]) == 200 and "\n" not in n["title"] and len(n["text"]) == 20000 and n["time"] == 7 and "evil" not in n
    assert n["remind"] == 0 and len(n["items"]) == 198 and n["items"][0] == {"text": "milk", "done": True}
    assert len(n["items"][1]["text"]) == 500 and n["images"][:2] == ["a" * 64, "%064x" % 0] and len(n["images"]) == 10
    assert clean_note({"items": [{"text": "bread"}]}, 1)["text"] == "" and clean_note({"title": " ", "items": "x"}, 1) is None
    assert clean_note({"text": "x", "items": None, "images": {"a": 1}, "remind": "12"}, 1)["remind"] == 12
    later, soon = {"id": "a", "remind": 500}, {"id": "b", "remind": 300}
    assert next_reminder([later, soon, {"id": "c", "remind": 100, "reminded": True}, {"id": "d", "remind": 50, "done": True},
                          {"id": "e", "remind": 0}, {"id": "f"}, {"id": "g", "remind": "9"}]) is soon
    assert next_reminder([]) is None and next_reminder([{"id": "x", "remind": True}]) is None

    async def notes_kept(d):  # an old phone's save keeps what it doesn't know about; pictures come and go
        hub = Hub()
        hub.broadcast = lambda ev: asyncio.sleep(0)
        nid = (await hub.notes_op({"t": "note_save", "note": {"title": "Shop", "items": [{"text": "eggs"}], "remind": 50}},
                                  False))["notes"][0]["id"]
        await hub.notes_op({"t": "note_save", "note": {"id": nid, "reminded": True}}, False)
        n = (await hub.notes_op({"t": "note_save", "note": {"id": nid, "text": "for Sunday", "done": True}}, True))["notes"][0]
        assert n["title"] == "Shop" and n["items"] == [{"text": "eggs", "done": False}] and n["reminded"] and n["done"]
        assert not (await hub.notes_op({"t": "note_save", "note": {"id": nid, "remind": 60}}, False))["notes"][0]["reminded"]
        try:
            import gi
            gi.require_version("GdkPixbuf", "2.0")
            from gi.repository import GdkPixbuf
        except (ImportError, ValueError):
            return
        pb = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, 2000, 1000)
        pb.fill(0x3366ff80)
        pb.savev(os.path.join(d, "big.png"), "png", [], [])
        r = store_note_image(os.path.join(d, "big.png"))
        f = os.path.join(NOTE_IMAGES, r["sha"] + ".jpg")
        assert r["ok"] and GdkPixbuf.Pixbuf.get_file_info(f)[1:] == (1600, 800) and (WIN or os.stat(f).st_mode & 0o777 == 0o600)
        assert not store_note_image(os.path.join(d, "notes.json"))["ok"] and not store_note_image(d + "/nope")["ok"]
        assert read_note_image(r["sha"])["jpeg"] and not read_note_image("../notes")["ok"] and not read_note_image("f" * 64)["ok"]
        await hub.notes_op({"t": "note_save", "note": {"id": nid, "images": [r["sha"]]}}, False)
        prune_note_images(read_json(NOTES, []), time.time() + 3600)
        assert os.path.exists(f)  # in use
        await hub.notes_op({"t": "note_delete", "nid": nid}, False)
        assert read_json(NOTES, []) == [] and os.path.exists(f)  # deleted just now: kept a while for an undo
        prune_note_images([], time.time() + 3600)
        assert not os.path.exists(f)
    got = pickup_items([{"text": "https://www.example.com/garden/repotting-a-monstera.html", "from": "phone", "time": 5},
                        {"text": "https://mine.example", "from": "laptop", "time": 6}, {"text": "not a link", "from": "phone", "time": 7},
                        {"text": "https://maps.app.goo.gl/abc", "from": "phone", "time": 8}],
                       {"title": "Lisbon walk", "artist": "", "app": "YouTube", "pos": 761000}, 10)
    assert [(g["kind"], g["title"]) for g in got] == [("video", "Lisbon walk"), ("web", "Repotting a monstera"), ("map", "A place on the map")]
    assert got[0]["sub"] == "you were at 12:41" and got[0]["url"].endswith("search_query=Lisbon+walk") and got[1]["sub"] == "example.com"
    assert pickup_items([], {"title": "Song", "artist": "Band", "app": "Spotify"}, 0)[0]["url"] == "https://open.spotify.com/search/Song%20Band"
    assert pickup_items([], None, 0) == []
    assert clean_ink({"id": "a", "pts": [[2, -1], [.5, .5, .9], "x", [None, 1]], "c": "red", "w": 99, "tool": "x"}) == {
        "id": "a", "dev": "", "c": "#ececec", "w": 40.0, "tool": "pen", "pts": [[1.0, 0.0, .5], [.5, .5, .9]]}
    assert clean_ink({"id": "", "pts": [[0, 0]]}) is None and clean_ink({"id": "a", "pts": "no"}) is None

    async def board_shared(d):  # pieces of a stroke join up; others hear each change; undo takes the device's last
        hub, heard = Hub(), []
        hub.broadcast = lambda ev: heard.append(ev) or asyncio.sleep(0)
        await hub.board_op({"t": "board_ink", "id": "s1", "dev": "Pixel", "pts": [[.1, .1, .5]]})
        await hub.board_op({"t": "board_ink", "id": "s1", "dev": "Pixel", "pts": [[.2, .2, .6]], "done": True})
        await hub.board_op({"t": "board_ink", "id": "s2", "dev": "Laptop", "c": "#ff7a45", "pts": [[.5, .5]], "done": True})
        assert [x["id"] for x in (await hub.board_op({"t": "board"}))["strokes"]] == ["s1", "s2"]
        assert len(hub.board[0]["pts"]) == 2 and read_json(BOARD, [])[0]["pts"] == hub.board[0]["pts"]
        assert (await hub.board_op({"t": "board_undo", "dev": "Pixel"}))["ok"] and heard[-1] == {"t": "board_erase", "ids": ["s1"]}
        assert not (await hub.board_op({"t": "board_undo", "dev": "Pixel"}))["ok"]
        await hub.board_op({"t": "board_clear"})
        assert hub.board == [] and read_json(BOARD, None) == [] and heard[-1] == {"t": "board_clear"}
        assert [e["t"] for e in heard] == ["board_ink", "board_ink", "board_ink", "board_erase", "board_clear"]

    async def covers(d):  # each cover its own file, so a window sees the change; the phone's id can't leave the folder
        hub = Hub()
        hub.broadcast = lambda ev: asyncio.sleep(0)
        hub.phones["p"], hub.cur = Phone(None, "p", "Pixel", False), "p"
        jpg, got = base64.b64encode(b"\xff\xd8\xff\xe0x").decode(), []
        for art_id in ("aa11", "bb22", "../.."):
            await hub.event("media", {"t": "media", "art_id": art_id, "art": jpg})
            got.append(hub.media["art"])
        assert got == [os.path.join(d, "art-aa11.jpg"), os.path.join(d, "art-bb22.jpg"), ""], got

    import tempfile
    with tempfile.TemporaryDirectory() as d:
        was_run = RUN_DIR
        globals().update(RUN_DIR=d)
        try:
            asyncio.run(covers(d))
        finally:
            globals().update(RUN_DIR=was_run)
    with tempfile.TemporaryDirectory() as d:
        was_board = BOARD
        globals().update(BOARD=os.path.join(d, "board.json"))
        try:
            asyncio.run(board_shared(d))
        finally:
            globals().update(BOARD=was_board)
    with tempfile.TemporaryDirectory() as d:
        was = NOTES, NOTE_IMAGES
        globals().update(NOTES=os.path.join(d, "notes.json"), NOTE_IMAGES=os.path.join(d, "img"))
        try:
            asyncio.run(notes_kept(d))
        finally:
            globals().update(NOTES=was[0], NOTE_IMAGES=was[1])
    good = clean_command({"name": " Update ", "kind": "terminal", "cmd": "sudo dnf upgrade", "icon": "nope"}, {"update"})
    assert good == {"id": "update-2", "name": "Update", "kind": "terminal", "cmd": "sudo dnf upgrade",
                    "icon": "terminal", "confirm": False}
    assert clean_command({"name": "x", "kind": "url", "cmd": "file:///etc/passwd"}, set()) is None
    assert clean_command({"name": "x", "kind": "app", "cmd": "a;rm -rf ~"}, set()) is None
    assert clean_command({"name": "", "cmd": "ls"}, set()) is None and clean_command({"name": "a", "kind": "x", "cmd": "ls"}, set()) is None
    assert clean_command({"id": "lock", "name": "Lock", "cmd": "loginctl lock-session"}, {"lock"})["id"] == "lock"
    assert command_argv({"kind": "terminal", "cmd": "htop"}, "/usr/bin/foot")[:3] == ["/usr/bin/foot", "sh", "-c"]
    assert command_argv({"kind": "url", "cmd": "https://a.b"}, "") == ["xdg-open", "https://a.b"]
    assert wifi_seen("HomeWifi\nMy Phone\n", "My Phone") and not wifi_seen("HomeWifi\n", "My")
    assert not wifi_seen("x\n", "")
    assert battery_alert(80, True, True, False, "").startswith("Charged to 80%")
    assert battery_alert(81, True, True, False, "Charged to 80%, you can unplug the phone") == ""
    assert battery_alert(19, False, True, True, "").startswith("Phone battery at 19%")
    assert battery_alert(19, False, True, False, "") == "" and battery_alert(50, True, True, True, "") == ""
    p = {"code": "AB12CD", "expires": 100, "fails": 0}
    assert code_ok("ab12cd", p, 50) and not code_ok("AB12CE", p, 50) and not code_ok("AB12CD", p, 101)
    assert not code_ok("AB12CD", {**p, "fails": 5}, 50) and not code_ok(None, p, 50)
    assert keystrokes("Hi!") == [("KEY_H", True), ("KEY_I", False), ("KEY_1", True)]
    assert keystrokes("হ্যাঁ") is None
    tool, evs = pen_events(None, {"s": "hover", "x": 99999, "y": -5})
    assert tool == "BTN_TOOL_PEN" and ("EV_ABS", "ABS_X", PEN_MAX) in evs and ("EV_ABS", "ABS_Y", 0) in evs
    assert ("EV_ABS", "ABS_PRESSURE", 0) in evs and ("EV_KEY", "BTN_TOOL_PEN", 1) in evs and ("EV_KEY", "BTN_TOUCH", 0) in evs
    tool, evs = pen_events(tool, {"s": "down", "x": 10, "y": 10, "p": 1})
    assert ("EV_ABS", "ABS_PRESSURE", PEN_PRESSURE) in evs and ("EV_KEY", "BTN_TOUCH", 1) in evs
    assert not any(e and e[1] == "BTN_TOOL_PEN" for e in evs)  # already near the glass: not announced again
    tool, evs = pen_events(tool, {"s": "down", "r": True, "p": 0})
    assert tool == "BTN_TOOL_RUBBER" and ("EV_KEY", "BTN_TOOL_PEN", 0) in evs and ("EV_KEY", "BTN_TOOL_RUBBER", 1) in evs
    assert ("EV_ABS", "ABS_PRESSURE", 1) in evs  # touching never reads as zero pressure
    assert pen_events(tool, {"s": "out"}) == (None, [("EV_KEY", "BTN_TOUCH", 0), ("EV_ABS", "ABS_PRESSURE", 0),
                                                     ("EV_KEY", "BTN_TOOL_RUBBER", 0)])
    assert pen_events(None, {"s": "out"}) == (None, [])
    assert screen_aspect([{"enabled": True, "mode": "2560x1440@60"}, {"enabled": True, "mode": "1920x1200@60", "internal": True}]) == 1.6
    assert screen_aspect([]) == 16 / 9 and screen_aspect([{"enabled": False, "mode": "800x600@60"}]) == 16 / 9
    mons = parse_monitors(json.dumps([
        {"name": "eDP-1", "description": "Laptop", "enabled": True,
         "modes": [{"width": 1920, "height": 1080, "refresh": 60.02, "current": True}]},
        {"name": "HDMI-A-1", "description": "Dell", "enabled": False, "modes": []}]))
    assert mons[0]["mode"] == "1920x1080@60" and mons[0]["internal"] and not mons[1]["enabled"]
    assert not monitor_change_ok(mons, "eDP-1", False)  # last screen
    assert monitor_change_ok(mons, "HDMI-A-1", True) and not monitor_change_ok(mons, "nope", True)
    mons[1]["enabled"] = True
    assert monitor_change_ok(mons, "eDP-1", False)
    assert image_kind(b"\xff\xd8\xff\xe0xx") == "jpeg" and image_kind(b"<svg") is None
    assert safe_name("../../.bashrc") == "bashrc" and safe_name("a/b\\c.jpg") == "c.jpg" and safe_name("") == "file"
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        open(os.path.join(d, "x.txt"), "w").close()
        assert unique_path(d, "x.txt").endswith("x (1).txt") and unique_path(d, "y.txt").endswith("y.txt")
        d = os.path.realpath(d)
        var, away = ("USERPROFILE", "C:\\Windows") if WIN else ("HOME", "/etc")
        home_was = os.environ.get(var)
        os.environ[var] = d
        try:
            docs = os.path.join(d, "Docs")
            os.makedirs(os.path.join(docs, "deep"))
            open(os.path.join(docs, "deep", "a.txt"), "w").close()
            if WIN:  # a link there needs no administrator when it's a junction
                import _winapi
                _winapi.CreateJunction(away, os.path.join(docs, "out"))
            else:
                os.symlink(away, os.path.join(docs, "out"))
            safe = os.path.realpath(downloads_dir())
            assert save_folder(docs, "Trip/../day 1") == os.path.join(docs, "Trip", "day 1")
            assert os.path.realpath(save_folder(away, "")) == safe  # outside home: Downloads/Orbit instead
            os.makedirs(os.path.join(d, ".config", "autostart"))
            assert os.path.realpath(save_folder(os.path.join(d, ".config", "autostart"), "")) == safe  # hidden: never
            assert os.path.realpath(save_folder(docs, "out")) == safe  # a link out of home is refused
            assert list_dir(away)["path"] == d
            assert [i["name"] for i in list_dir(docs)["items"]][0] in ("deep", "out", "Trip")
            assert walk_files(os.path.join(docs, "deep")) == [(os.path.join(docs, "deep", "a.txt"), "deep")]
            assert all(f.startswith(docs) for f, _ in walk_files(docs))
            if WIN:
                os.rmdir(os.path.join(docs, "out"))  # the link itself, so cleaning up can't follow it
        finally:
            os.environ[var] = home_was or ""
    n = clean_notif({"key": "k", "title": "t" * 500, "actions": ["a", "b", "c", "d"]})
    assert len(n["title"]) == 200 and len(n["actions"]) == 3 and n["clearable"]
    assert parse_pid_stat("42 (Web Content (x)) S 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 99") == \
        ("Web Content (x)", "S", 23, 99)
    hrs = battery_hours([(1000, 50.4, 2), (4000, 60, 1), (9000, 80, 2), (9100, 0, 0)], 10800, 4)
    assert hrs == [None, [50, False], [60, True], [80, False]], hrs
    assert clean_ink({"id": 7, "stroke": "mine", "pts": [[0, 0, 1]], "dev": "d", "c": "ink", "w": 0.004, "tool": "pen"})["id"] == "mine"
    assert busy_hours({"1": [90, 3], "3": [10, 1]}, 3 * 3600 + 5, 4) == [None, [30, False], None, [10, False]]
    sinks = parse_sinks("Audio\n ├─ Sinks:\n │      51. Cannon HD Audio HDMI 3 Output [vol: 1.00]\n │  *   54. Cannon HD Audio Speaker [vol: 1.25 MUTED]\n"
                        " │  \n ├─ Sources:\n │  *   56. Cannon HD Audio Mic [vol: 1.00]\n")
    assert sinks == [{"id": 51, "name": "HDMI 3 Output", "on": False}, {"id": 54, "name": "Speaker", "on": True}], sinks
    assert parse_sinks("nothing") == [] and parse_sinks(" Sinks:\n │  *   7. USB Headset [vol: 0.4]\n Sources:")[0]["name"] == "USB Headset"
    assert parse_cpu_lines("cpu  1 2 3 4 5 6 7 8 0 0\ncpu0 1 1 1 1 1 1 1 1 0 0\n")["cpu"] == (9, 36)
    assert not kill_ok(1) and not kill_ok(os.getpid()) and kill_ok(os.getppid()) in (True, False)
    mon = Monitor()
    mon.sample()
    time.sleep(0.3)
    r = mon.sample()
    assert r["cores"] and r["mem"]["total"] > 0 and r["procs"] and 0 <= r["cpu"] <= 100, r["cpu"]
    print("selftest ok")


JOBS = set()


def background(coro):
    """A task nobody waits for: kept here until it's done, as asyncio itself only remembers it weakly and may drop it midway."""
    t = asyncio.ensure_future(coro)
    JOBS.add(t)
    t.add_done_callback(JOBS.discard)
    return t


# ---------------- config ----------------
def read_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)


def ensure_cert():
    """Self-signed EC cert, made once. Returns (cert path, key path, SHA-256 fingerprint hex)."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    cert_p, key_p = os.path.join(TLS_DIR, "cert.pem"), os.path.join(TLS_DIR, "key.pem")
    if not (os.path.exists(cert_p) and os.path.exists(key_p)):
        os.makedirs(TLS_DIR, mode=0o700, exist_ok=True)
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"orbit-{socket.gethostname()}")])
        now = datetime.datetime.now(datetime.timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
                .not_valid_after(now + datetime.timedelta(days=3650)).sign(key, hashes.SHA256()))
        fd = os.open(key_p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                      serialization.NoEncryption()))
        with open(cert_p, "wb") as f:
            f.write(cert.public_bytes(serialization.Encoding.PEM))
    with open(cert_p, "rb") as f:
        der = x509.load_pem_x509_certificate(f.read()).public_bytes(serialization.Encoding.DER)
    return cert_p, key_p, hashlib.sha256(der).hexdigest()


def far_ip(addrs=None):
    """This computer's Tailscale address (100.64.0.0/10), if it has one: a paired phone tries it when the home
    network can't reach here. Safe on any network, as the phone checks this computer's certificate."""
    if addrs is None:
        import fcntl
        import struct
        addrs = []
        for _i, name in socket.if_nameindex():
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:  # SIOCGIFADDR: the interface's IPv4
                    addrs.append(socket.inet_ntoa(fcntl.ioctl(s.fileno(), 0x8915, struct.pack("256s", name[:15].encode()))[20:24]))
            except OSError:
                continue
    return next((a for a in addrs if a.startswith("100.") and 64 <= int(a.split(".")[1]) <= 127), None)


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))  # no packet is sent; this only picks the outgoing interface
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def session_env():
    """systemd's copy of WAYLAND_DISPLAY can be stale here; use the socket that actually exists."""
    env = dict(os.environ)
    if WIN:
        return env
    rt = env.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    socks = sorted(p for p in glob.glob(os.path.join(rt, "wayland-*")) if not p.endswith(".lock"))
    if socks and not os.path.exists(os.path.join(rt, env.get("WAYLAND_DISPLAY", "") or "-")):
        env["WAYLAND_DISPLAY"] = os.path.basename(socks[-1])
    return env


ENV = session_env()


async def sh(cmd, timeout=10):
    """Run a shell command in the user's session; returns (ok, output)."""
    p = await asyncio.create_subprocess_shell(cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                                              env=ENV, start_new_session=True)
    try:
        out, _ = await asyncio.wait_for(p.communicate(), timeout)
    except asyncio.TimeoutError:
        await stop(p)
        return False, "timed out"
    return p.returncode == 0, out.decode(errors="replace").strip()


async def stop(p):
    """A helper that hung: end it, so it doesn't linger (it would every 2 s while the phone watches stats)."""
    try:
        p.kill()
    except ProcessLookupError:
        pass
    await p.wait()


async def exe(*argv, timeout=10):
    try:
        p = await asyncio.create_subprocess_exec(*argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                                                 env=ENV)
    except OSError:  # not installed on this computer: a failed answer, not a crash
        return False, f"{argv[0]} isn't installed"
    try:
        out, _ = await asyncio.wait_for(p.communicate(), timeout)
    except asyncio.TimeoutError:
        await stop(p)
        return False, "timed out"
    return p.returncode == 0, out.decode(errors="replace").strip()


async def launch(*argv):
    """Run a launcher (gtk-launch, xdg-open) in its own scope: the app it starts outlives the launcher and an
    orbitd restart (a service unit would kill it when the launcher exits), and holds no pipe of ours open."""
    p = await asyncio.create_subprocess_exec("systemd-run", "--user", "--scope", "--collect", "--quiet", *argv,
                                             stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
                                             stderr=asyncio.subprocess.DEVNULL, env=ENV)
    try:
        return await asyncio.wait_for(p.wait(), 20) == 0
    except asyncio.TimeoutError:
        return False


async def put_clipboard(text):
    p = await asyncio.create_subprocess_exec("wl-copy", stdin=asyncio.subprocess.PIPE, env=ENV)
    await p.communicate(text.encode())


# ---------------- input ----------------
PEN_MAX, PEN_PRESSURE = 32767, 4095


def screen_aspect(monitors):
    """The shape of the screen the pen draws on: the laptop's own screen if it's on, else the first one that is.
    shortcut: with two screens the pen covers one screen's shape; read the layout from wlr-randr if asked for."""
    on = [mon for mon in monitors if mon.get("enabled") and mon.get("mode")]
    mon = next((x for x in on if x.get("internal")), on[0] if on else None)
    w, h = (int(v) for v in mon["mode"].split("@")[0].split("x")) if mon else (16, 9)
    return w / h if w and h else 16 / 9


def pen_events(tool, m):
    """One pen message from the phone -> (new tool, [(event type name, code name, value)]).
    m: x, y in 0..PEN_MAX over the laptop's screen, p pressure 0..1, s hover/down/up/out, r eraser end, b side button.
    tool is the end that's near the glass now ("BTN_TOOL_PEN", "BTN_TOOL_RUBBER" or None)."""
    out = []
    if m.get("s") == "out":
        if tool:
            out += [("EV_KEY", "BTN_TOUCH", 0), ("EV_ABS", "ABS_PRESSURE", 0), ("EV_KEY", tool, 0)]
        return None, out
    want = "BTN_TOOL_RUBBER" if m.get("r") else "BTN_TOOL_PEN"
    if tool and tool != want:  # flipped the pen: the other end leaves first
        out += [("EV_KEY", "BTN_TOUCH", 0), ("EV_ABS", "ABS_PRESSURE", 0), ("EV_KEY", tool, 0), None]
    touching = m.get("s") == "down"
    out += [("EV_ABS", "ABS_X", max(0, min(PEN_MAX, int(m.get("x", 0))))),
            ("EV_ABS", "ABS_Y", max(0, min(PEN_MAX, int(m.get("y", 0))))),
            ("EV_ABS", "ABS_PRESSURE", max(1, min(PEN_PRESSURE, round(float(m.get("p", .5)) * PEN_PRESSURE))) if touching else 0)]
    if tool != want:
        out.append(("EV_KEY", want, 1))
    out += [("EV_KEY", "BTN_TOUCH", int(touching)), ("EV_KEY", "BTN_STYLUS", int(bool(m.get("b"))))]
    return want, out


class Pen:
    """The phone as a drawing tablet: a uinput pen, so drawing apps get pressure, hover and the eraser end."""

    def __init__(self, aspect=16 / 9):
        from evdev import UInput, AbsInfo, ecodes as e
        self.e, self.tool, self.idle = e, None, None
        res = 100  # units per mm: the phone's box is "327 mm" wide, as tall as the screen's shape says
        self.ui = UInput({
            e.EV_KEY: [e.BTN_TOOL_PEN, e.BTN_TOOL_RUBBER, e.BTN_TOUCH, e.BTN_STYLUS],
            e.EV_ABS: [(e.ABS_X, AbsInfo(0, 0, PEN_MAX, 0, 0, res)),
                       (e.ABS_Y, AbsInfo(0, 0, PEN_MAX, 0, 0, max(1, round(res * aspect)))),
                       (e.ABS_PRESSURE, AbsInfo(0, 0, PEN_PRESSURE, 0, 0, 0))],
        }, name="Orbit Link pen", input_props=[e.INPUT_PROP_POINTER])

    def write(self, m):
        e = self.e
        self.tool, evs = pen_events(self.tool, m)
        for ev in evs:
            if ev is None:
                self.ui.syn()
            else:
                self.ui.write(e.ecodes[ev[0]], e.ecodes[ev[1]], ev[2])
        self.ui.syn()
        # a phone that drops off mid-stroke must not leave the pen pressed down, drawing a line forever
        if self.idle:
            self.idle.cancel()
        self.idle = asyncio.get_running_loop().call_later(1, self.write, {"s": "out"}) if self.tool else None


class Input:
    def __init__(self):
        from evdev import UInput, ecodes as e
        self.e = e
        keys = [c for n, c in e.ecodes.items() if n.startswith("KEY_") and 0 < c < 0x2ff]
        keys += [e.BTN_LEFT, e.BTN_RIGHT, e.BTN_MIDDLE]
        self.ui = UInput({e.EV_KEY: sorted(set(keys)), e.EV_REL: [e.REL_X, e.REL_Y, e.REL_WHEEL, e.REL_HWHEEL]},
                         name="Orbit Link remote input")
        self.mods = {"ctrl": e.KEY_LEFTCTRL, "alt": e.KEY_LEFTALT, "shift": e.KEY_LEFTSHIFT, "super": e.KEY_LEFTMETA}
        self.buttons = {"left": e.BTN_LEFT, "right": e.BTN_RIGHT, "middle": e.BTN_MIDDLE}

    def _key(self, code, down):
        self.ui.write(self.e.EV_KEY, code, 1 if down else 0)
        self.ui.syn()

    def move(self, dx, dy):
        self.ui.write(self.e.EV_REL, self.e.REL_X, int(dx))
        self.ui.write(self.e.EV_REL, self.e.REL_Y, int(dy))
        self.ui.syn()

    def scroll(self, dy, dx=0):
        if dy:
            self.ui.write(self.e.EV_REL, self.e.REL_WHEEL, int(dy))
        if dx:
            self.ui.write(self.e.EV_REL, self.e.REL_HWHEEL, int(dx))
        self.ui.syn()

    def button(self, b, action):
        code = self.buttons.get(b)
        if code is None:
            return
        if action in ("down", "click"):
            self._key(code, True)
        if action in ("up", "click"):
            self._key(code, False)

    def key(self, name, mods=()):
        code = self.e.ecodes.get(name if name.startswith("KEY_") else f"KEY_{name.upper()}")
        if not isinstance(code, int):
            return False
        held = [self.mods[m] for m in mods if m in self.mods]
        for m in held:
            self._key(m, True)
        self._key(code, True)
        self._key(code, False)
        for m in reversed(held):
            self._key(m, False)
        return True

    async def text(self, s):
        strokes = keystrokes(s)
        if strokes is None:  # non-US characters (e.g. Bangla): paste instead of typing
            await put_clipboard(s)
            await asyncio.sleep(0.05)
            return self.key("KEY_V", ["ctrl"])
        for name, shift in strokes:
            self.key(name, ["shift"] if shift else [])
        return True


# ---------------- laptop state ----------------
class Laptop:
    def __init__(self):
        self.prev_cpu = None
        self.icon_cache = {}
        self.art_urls = {}  # cover id -> file:// URL of the playing track

    @staticmethod
    def cpu_ticks():
        """(idle, all) since the computer started; two of these tell how busy it was in between."""
        with open("/proc/stat") as f:
            vals = list(map(int, f.readline().split()[1:]))
        return vals[3] + vals[4], sum(vals)

    cpu_at, cpu_pct = 0.0, 0

    def cpu(self):
        if time.monotonic() - self.cpu_at < 1:  # an extra push just after the last: too short to measure anything
            return self.cpu_pct
        idle, total = self.cpu_ticks()
        if self.prev_cpu:
            di, dt = idle - self.prev_cpu[0], total - self.prev_cpu[1]
            self.cpu_pct = round(100 * (1 - di / dt)) if dt else 0
        self.prev_cpu, self.cpu_at = (idle, total), time.monotonic()
        return self.cpu_pct

    @staticmethod
    def memory():
        info = {}
        with open("/proc/meminfo") as f:
            for line in f:
                k, v = line.split(":")
                info[k] = int(v.split()[0])
        total, avail = info["MemTotal"], info["MemAvailable"]
        return {"used_gb": round((total - avail) / 1048576, 1), "total_gb": round(total / 1048576, 1),
                "pct": round(100 * (total - avail) / total)}

    @staticmethod
    def battery():
        for b in sorted(glob.glob("/sys/class/power_supply/BAT*")):
            try:
                return {"pct": int(open(f"{b}/capacity").read()), "status": open(f"{b}/status").read().strip()}
            except OSError:
                pass
        return None

    async def insomnia(self):
        return self.hub.awake.on

    async def locked(self):
        """The graphical session's lock state (DMS sets logind's LockedHint)."""
        ok, out = await exe("loginctl", "list-sessions", "-j")
        try:
            sid = next(x["session"] for x in json.loads(out) if x.get("uid") == os.getuid() and x.get("seat"))
        except (ValueError, StopIteration):
            return False
        ok, out = await exe("loginctl", "show-session", sid, "-p", "LockedHint", "--value")
        return ok and out.strip() == "yes"

    async def volume(self, what="@DEFAULT_AUDIO_SINK@"):
        ok, out = await exe("wpctl", "get-volume", what)
        m = re.search(r"([\d.]+)", out) if ok else None
        return {"pct": round(float(m.group(1)) * 100) if m else None, "muted": "MUTED" in out}

    async def sound(self):
        """The microphone and where sound can come out, for the phone's Controls panel."""
        mic, (ok, out) = await asyncio.gather(self.volume("@DEFAULT_AUDIO_SOURCE@"), exe("wpctl", "status"))
        return {"mic": mic if mic["pct"] is not None else None, "outputs": parse_sinks(out) if ok else []}

    async def brightness(self):
        ok, out = await exe("brightnessctl", "-m")
        m = re.search(r",(\d+)%,", out) if ok else None
        return int(m.group(1)) if m else None

    async def monitors(self):
        ok, out = await exe("wlr-randr", "--json")
        try:
            return parse_monitors(out) if ok else []
        except (ValueError, KeyError):
            return []

    async def media(self):
        # D-Bus calls that block: a player that hangs (a suspended browser) would stall every phone for a second each
        return await asyncio.to_thread(self._media)

    last_player = None

    def _media(self):
        from gi.repository import Gio, GLib
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION)
            names = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ListNames",
                                  None, None, Gio.DBusCallFlags.NONE, 1000, None).unpack()[0]
            found = []
            for n in (x for x in names if x.startswith("org.mpris.MediaPlayer2.") and "kdeconnect" not in x):
                props = bus.call_sync(n, "/org/mpris/MediaPlayer2", "org.freedesktop.DBus.Properties", "GetAll",
                                      GLib.Variant("(s)", ("org.mpris.MediaPlayer2.Player",)), None,
                                      Gio.DBusCallFlags.NONE, 1000, None).unpack()[0]
                md = props.get("Metadata", {})
                art = md.get("mpris:artUrl", "") or ""
                item = {"player": n, "status": props.get("PlaybackStatus", ""), "title": md.get("xesam:title", ""),
                        "artist": ", ".join(md.get("xesam:artist", []) or []), "album": md.get("xesam:album", "") or "",
                        "pos": int(props.get("Position", 0) or 0) // 1000, "len": int(md.get("mpris:length", 0) or 0) // 1000,
                        # Spotify gives a web address, browsers a file
                        "art": hashlib.sha256(f"{art} {cover_stamp(art)}".encode()).hexdigest()[:12] if art.startswith(("file://", "https://", "http://")) else "",
                        "seek": bool(props.get("CanSeek")) and bool(md.get("mpris:trackid"))}
                self.art_urls[item["art"]] = (art, cover_stamp(art))
                found.append(item)
                if item["status"] == "Playing":
                    break
            # nothing playing: the one that played last, not whichever comes first (an old paused video)
            best = next((x for x in found if x["status"] == "Playing"), None)
            if best:
                self.last_player = best["player"]
            return best or next((x for x in found if x["player"] == self.last_player), found[0] if found else None)
        except Exception:  # noqa: BLE001 -- a misbehaving player must not break the dashboard
            return None

    async def media_art(self, aid):
        """The laptop player's cover (by the id in stats media.art) as a small base64 JPEG."""
        try:
            data = await asyncio.to_thread(cover_jpeg, *self.art_urls.get(str(aid or ""), ("",)))
        except Exception:  # noqa: BLE001 -- a missing or odd cover just shows the note icon
            data = ""
        return {"id": aid, "data": data}

    async def media_seek(self, player, ms):
        if not player.startswith("org.mpris.MediaPlayer2."):
            return False
        from gi.repository import Gio, GLib
        bus = Gio.bus_get_sync(Gio.BusType.SESSION)

        def seek():
            md = bus.call_sync(player, "/org/mpris/MediaPlayer2", "org.freedesktop.DBus.Properties", "Get",
                               GLib.Variant("(ss)", ("org.mpris.MediaPlayer2.Player", "Metadata")), None,
                               Gio.DBusCallFlags.NONE, 1000, None).unpack()[0]
            bus.call_sync(player, "/org/mpris/MediaPlayer2", "org.mpris.MediaPlayer2.Player", "SetPosition",
                          GLib.Variant("(ox)", (md["mpris:trackid"], int(ms) * 1000)), None, Gio.DBusCallFlags.NONE, 2000, None)
        await asyncio.to_thread(seek)
        return True

    async def media_action(self, player, action):
        from gi.repository import Gio
        if action not in ("PlayPause", "Next", "Previous") or not player.startswith("org.mpris.MediaPlayer2."):
            return False
        await asyncio.to_thread(Gio.bus_get_sync(Gio.BusType.SESSION).call_sync, player, "/org/mpris/MediaPlayer2",
                                "org.mpris.MediaPlayer2.Player", action, None, None, Gio.DBusCallFlags.NONE, 2000, None)
        return True

    async def set_volume(self, v):
        return (await exe("wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{v}%"))[0]

    async def set_mic(self, v=None, mute=None):
        if mute is not None:
            return (await exe("wpctl", "set-mute", "@DEFAULT_AUDIO_SOURCE@", "1" if mute else "0"))[0]
        return (await exe("wpctl", "set-volume", "@DEFAULT_AUDIO_SOURCE@", f"{v}%"))[0]

    async def set_output(self, sink):
        return (await exe("wpctl", "set-default", str(sink)))[0]

    async def set_brightness(self, v):
        return (await exe("brightnessctl", "set", f"{v}%"))[0]

    async def set_monitor(self, name, on):
        return await exe("wlr-randr", "--output", name, "--on" if on else "--off")

    async def power_info(self):
        return await asyncio.to_thread(power_info, time.time())

    async def set_power_mode(self, mode):
        return await asyncio.to_thread(set_power_mode, mode)

    async def screen(self, args):
        """The second screen, this screen on the phone, an app on the phone (screen.py) -> (ok, answer)."""
        ok, out = await exe(sys.executable, "-I", SCREEN, *args, timeout=25)
        try:
            return ok, json.loads(out.splitlines()[-1])
        except (ValueError, IndexError):
            return ok, {"error": out}

    async def screen_on(self):
        return (await exe("systemctl", "--user", "is-active", "--quiet", "orbit-screen"))[0]

    async def open_app(self, app_id):
        return await launch("gtk-launch", app_id)

    async def run(self, cmd):
        """One of the saved commands -> (ok, what it said)."""
        term = os.environ.get("TERMINAL") or next((shutil.which(x) for x in TERMS if shutil.which(x)), "")
        run = command_argv(cmd, term)
        if isinstance(run, str):
            return await sh(run, timeout=30)
        if not run[0]:
            return False, "No terminal app found on the laptop"
        if cmd.get("kind") in ("url", "app"):  # launchers that hand off and exit
            return await launch(*run), ""
        ok, out = await exe("systemd-run", "--user", "--collect", "--quiet", *run)
        return ok, "" if ok else out

    @staticmethod
    def uptime():
        return int(float(open("/proc/uptime").read().split()[0]))

    async def apps(self):
        return await asyncio.to_thread(self._apps)

    @staticmethod
    def _apps():
        from gi.repository import Gio
        out = []
        for a in Gio.AppInfo.get_all():
            if not a.should_show() or not a.get_id():
                continue
            out.append({"id": a.get_id(), "name": a.get_display_name(),
                        "icon": a.get_icon().to_string() if a.get_icon() else ""})
        return sorted(out, key=lambda x: x["name"].lower())

    async def icon_png(self, icon, size=96):
        """Icon name or path -> base64 PNG (cached). Phones can't draw SVG themes, so render here."""
        if icon not in self.icon_cache:
            self.icon_cache[icon] = await asyncio.to_thread(self._render_icon, icon, size)
        return self.icon_cache[icon]

    def _render_icon(self, icon, size):
        path = icon if icon.startswith("/") and os.path.exists(icon) else self._find_icon(icon)
        data = None
        if path:
            try:
                import gi
                gi.require_version("GdkPixbuf", "2.0")
                from gi.repository import GdkPixbuf
                pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, size, size, True)
                ok, buf = pb.save_to_bufferv("png", [], [])
                data = base64.b64encode(buf).decode() if ok else None
            except Exception:  # noqa: BLE001 -- broken icon files are common; show a letter instead
                data = None
        return data

    @staticmethod
    def _find_icon(name):
        if not name or "/" in name:
            return None
        bases = [os.path.expanduser("~/.local/share/icons"), "/usr/share/icons",
                 os.path.expanduser("~/.local/share/flatpak/exports/share/icons"),
                 "/var/lib/flatpak/exports/share/icons"]
        sizes = ["scalable", "512x512", "256x256", "128x128", "96x96", "64x64", "48x48"]
        for base in bases:
            for theme in ("hicolor", "Adwaita"):
                for sz in sizes:
                    for ext in ("svg", "png"):
                        p = os.path.join(base, theme, sz, "apps", f"{name}.{ext}")
                        if os.path.exists(p):
                            return p
        for ext in ("svg", "png", "xpm"):
            p = f"/usr/share/pixmaps/{name}.{ext}"
            if os.path.exists(p):
                return p
        return None

    @staticmethod
    def model():
        try:
            return open("/sys/class/dmi/id/product_name").read().strip()
        except OSError:
            return ""

    @staticmethod
    def wallpaper_path():
        """The desktop wallpaper as a file. shortcut: knows DankMaterialShell and GNOME; add others as users ask."""
        path = read_json(DMS_SESSION, {}).get("wallpaperPath", "")
        if not path:
            try:
                out = subprocess.run(["gsettings", "get", "org.gnome.desktop.background", "picture-uri-dark"],
                                     capture_output=True, text=True, timeout=3).stdout.strip().strip("'")
                path = out[7:] if out.startswith("file://") else ""
            except (OSError, subprocess.SubprocessError):
                path = ""
        return path if path and os.path.isfile(path) else ""

    def wallpaper(self):
        """(id, jpeg bytes) of the desktop wallpaper scaled for a phone card; cached by path and mtime."""
        path = self.wallpaper_path()
        if not path:
            return "", b""
        key = f"{path}:{os.path.getmtime(path)}"
        if getattr(self, "wall_key", None) != key:
            data = b""
            try:
                import gi
                gi.require_version("GdkPixbuf", "2.0")
                from gi.repository import GdkPixbuf
                pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, 960, -1, True)
                if pb.get_has_alpha():  # JPEG has no alpha: flatten onto black (PNG wallpapers)
                    flat = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, pb.get_width(), pb.get_height())
                    flat.fill(0x000000ff)
                    pb.composite(flat, 0, 0, pb.get_width(), pb.get_height(), 0, 0, 1, 1, GdkPixbuf.InterpType.NEAREST, 255)
                    pb = flat
                ok, buf = pb.save_to_bufferv("jpeg", ["quality"], ["85"])
                data = bytes(buf) if ok else b""
            except Exception:  # noqa: BLE001 -- odd image formats: the phone keeps its last one
                data = b""
            self.wall_key, self.wall = key, (hashlib.sha256(key.encode()).hexdigest()[:16], data)
        return self.wall

    async def stats(self):
        wall = (await asyncio.to_thread(self.wallpaper))[0]  # may run gsettings, and renders a new wallpaper
        # all at once: on a machine where some tool is slow or missing, the wait is the slowest, not the sum
        insomnia, volume, locked, brightness, monitors, media, screen = await asyncio.gather(
            self.insomnia(), self.volume(), self.locked(), self.brightness(), self.monitors(), self.media(),
            self.screen_on())
        return {"t": "stats", "host": socket.gethostname(), "model": self.model(), "wall": wall, "cpu": self.cpu(), "mem": self.memory(),
                "battery": self.battery(), "uptime": self.uptime(), "kind": "laptop" if self.battery() or place.is_laptop() else "desktop",
                "insomnia": insomnia, "volume": volume, "locked": locked, "brightness": brightness, "monitors": monitors,
                "media": media, "screen": screen}


def cover_stamp(url):
    """When a cover that is a file last changed: some players write every song's cover over the same one."""
    u = urllib.parse.urlsplit(url)
    try:
        return os.stat(urllib.parse.unquote(u.path)).st_mtime_ns if u.scheme == "file" else 0
    except OSError:
        return 0


@functools.lru_cache(maxsize=8)
def cover_jpeg(url, stamp=0):  # stamp: only so a rewritten file isn't answered from the cache
    """A player's cover (a file or web address) -> base64 JPEG, at most 320 px. Raises when it can't (not cached)."""
    import gi
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf
    u = urllib.parse.urlsplit(url)
    if u.scheme in ("http", "https"):
        with urllib.request.urlopen(url, timeout=5) as r:
            loader = GdkPixbuf.PixbufLoader()
            loader.write(r.read(5 << 20))
            loader.close()
        pb = loader.get_pixbuf()
        k = min(1, 320 / max(pb.get_width(), pb.get_height()))
        pb = pb.scale_simple(max(1, round(pb.get_width() * k)), max(1, round(pb.get_height() * k)), GdkPixbuf.InterpType.BILINEAR)
    elif u.scheme == "file":
        pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(urllib.parse.unquote(u.path), 320, 320, True)
    else:
        raise ValueError(url)
    ok, buf = pb.save_to_bufferv("jpeg", ["quality"], ["85"])
    return base64.b64encode(bytes(buf)).decode() if ok else ""


# ---------------- the phone's Battery and Controls panels ----------------
def battery_hours(hist, now, n=24):
    """UPower's charge history [(time, pct, state)] -> n hourly bars, oldest first: [pct, was it charging], or None
    before the first reading."""
    hist, out = sorted(h for h in hist if h[1] > 0), []
    for i in range(n):
        end = now - (n - 1 - i) * 3600
        past = [h for h in hist if h[0] <= end]
        out.append([round(past[-1][1]), past[-1][2] == 1 or any(h[2] == 1 for h in past if h[0] > end - 3600)] if past else None)
    return out


def busy_hours(log, now, n=24):
    """{"hour since 1970": [sum of percents, how many]} -> n hourly bars, oldest first: [percent, false], or None while it was off."""
    hour, out = int(now // 3600), []
    for i in range(n):
        s = log.get(str(hour - n + 1 + i))
        out.append([round(s[0] / s[1]), False] if s and s[1] else None)
    return out


async def watch_busy(laptop, every=60):
    """A computer without a battery: how busy it is, a sample a minute, kept two days (written every ten minutes)."""
    if laptop.battery():
        return
    log, was, n = read_json(BUSYLOG, {}), laptop.cpu_ticks(), 0
    while True:
        await asyncio.sleep(every)
        idle, total = laptop.cpu_ticks()
        if total > was[1]:
            s = log.setdefault(str(int(time.time() // 3600)), [0, 0])
            s[0], s[1] = round(s[0] + 100 * (1 - (idle - was[0]) / (total - was[1])), 1), s[1] + 1
        was, n = (idle, total), n + 1
        laptop.busy = log
        if n % 10 == 1:
            old = int(time.time() // 3600) - 48
            for k in [k for k in log if int(k) < old]:
                del log[k]
            write_json(BUSYLOG, log)


def pc_info(laptop, now):
    """What fills the phone's Power panel on a computer without a battery."""
    d = shutil.disk_usage(os.path.expanduser("~"))
    return {"uptime": laptop.uptime(), "disk": {"free": d.free, "total": d.total}, "hours": busy_hours(getattr(laptop, "busy", None) or read_json(BUSYLOG, {}), now)}


def parse_sinks(text):
    """`wpctl status` -> [{"id", "name", "on"}]: where sound can come out. Words all the names start with are dropped."""
    part = text.split("Sinks:", 1)[-1].split("Sources:", 1)[0] if "Sinks:" in text else ""
    found = re.findall(r"^[^\d*\n]*(\*?)\s*(\d+)\.\s+(.+?)\s*(?:\[vol:.*)?$", part, re.M)
    names = [n.split() for _on, _id, n in found]
    same = len(os.path.commonprefix(names)) if len(names) > 1 else 0
    return [{"id": int(i), "name": " ".join(w[min(same, len(w) - 1):]), "on": bool(on)} for (on, i, _n), w in zip(found, names)]


def system_props(name, path, iface, timeout=1000):
    """All properties of a system D-Bus object, or {} when that service isn't here."""
    from gi.repository import Gio, GLib
    try:
        return Gio.bus_get_sync(Gio.BusType.SYSTEM).call_sync(name, path, "org.freedesktop.DBus.Properties", "GetAll",
                                                              GLib.Variant("(s)", (iface,)), None, Gio.DBusCallFlags.NONE,
                                                              timeout, None).unpack()[0]
    except GLib.Error:
        return {}


PROFILES = ("net.hadess.PowerProfiles", "/net/hadess/PowerProfiles", "net.hadess.PowerProfiles")


def power_info(now):
    """Asked only while the phone's Battery panel is open. The history is the one UPower keeps anyway."""
    from gi.repository import Gio, GLib
    out = {"battery": Laptop.battery(), "watts": 0, "left": 0, "hours": [], "mode": "", "modes": []}
    name = next((os.path.basename(b) for b in sorted(glob.glob("/sys/class/power_supply/BAT*"))), "")
    if name:
        path, dev = f"/org/freedesktop/UPower/devices/battery_{name}", "org.freedesktop.UPower.Device"
        b = system_props("org.freedesktop.UPower", path, dev)
        out["watts"] = round(b.get("EnergyRate", 0), 1)
        out["left"] = int(b.get("TimeToFull") or b.get("TimeToEmpty") or 0) // 60
        try:
            hist = Gio.bus_get_sync(Gio.BusType.SYSTEM).call_sync(
                "org.freedesktop.UPower", path, dev, "GetHistory", GLib.Variant("(suu)", ("charge", 2 * 86400, 600)), None,
                Gio.DBusCallFlags.NONE, 1000, None).unpack()[0]
            out["hours"] = battery_hours(hist, now) if hist else []
        except GLib.Error:
            pass
    p = system_props(*PROFILES)
    out["mode"], out["modes"] = p.get("ActiveProfile", ""), [x.get("Profile", "") for x in p.get("Profiles", [])]
    return out


def set_power_mode(mode):
    from gi.repository import Gio, GLib
    if mode not in [x.get("Profile") for x in system_props(*PROFILES).get("Profiles", [])]:
        return False
    try:
        Gio.bus_get_sync(Gio.BusType.SYSTEM).call_sync(PROFILES[0], PROFILES[1], "org.freedesktop.DBus.Properties", "Set",
                                                       GLib.Variant("(ssv)", (PROFILES[2], "ActiveProfile", GLib.Variant("s", mode))),
                                                       None, Gio.DBusCallFlags.NONE, 3000, None)
        return True
    except GLib.Error:
        return False


# ---------------- system monitor: what btop shows, read from /proc and /sys ----------------
CLK = 100 if WIN else os.sysconf("SC_CLK_TCK")


def parse_cpu_lines(text):
    """/proc/stat -> {"cpu": (idle, total), "cpu0": ...}"""
    out = {}
    for line in text.splitlines():
        if line.startswith("cpu"):
            name, *vals = line.split()
            v = list(map(int, vals))
            out[name] = (v[3] + v[4], sum(v[:8]))
    return out


def parse_pid_stat(text):
    """/proc/<pid>/stat -> (comm, state, cpu ticks, rss pages). comm may hold spaces and ')'."""
    a, b = text.index("("), text.rindex(")")
    rest = text[b + 2:].split()
    return text[a + 1:b], rest[0], int(rest[11]) + int(rest[12]), int(rest[21])


def pct(a, b):
    return round(100 * a / b, 1) if b else 0.0


class Monitor:
    """Deltas need the previous sample, so this lives as long as the daemon."""

    def __init__(self):
        self.prev, self.at = {}, 0.0

    @staticmethod
    def _read(path, default=""):
        try:
            with open(path) as f:
                return f.read()
        except OSError:
            return default

    def temps(self):
        best = {}
        for hw in glob.glob("/sys/class/hwmon/hwmon*"):
            name = self._read(f"{hw}/name").strip()
            for t in glob.glob(f"{hw}/temp*_input"):
                try:
                    c = int(self._read(t, "0")) / 1000
                except ValueError:
                    continue
                label = self._read(t.replace("_input", "_label")).strip() or name
                if 0 < c < 130:
                    best[f"{name}:{label}"] = c
        cpu = [v for k, v in best.items() if k.split(":")[0] in ("coretemp", "k10temp", "zenpower", "cpu_thermal")]
        return {"cpu": round(max(cpu or list(best.values()) or [0])), "max": round(max(best.values() or [0]))}

    def sample(self):
        now = time.monotonic()
        dt = max(now - self.at, 0.2) if self.at else 0
        prev = self.prev
        cur = {"cpu": parse_cpu_lines(self._read("/proc/stat"))}
        cores = []
        for name in sorted((k for k in cur["cpu"] if k != "cpu"), key=lambda k: int(k[3:])):
            i, t = cur["cpu"][name]
            pi, pt = prev.get("cpu", {}).get(name, (i, t))
            cores.append(100 - pct(i - pi, t - pt) if t != pt else 0.0)
        i, t = cur["cpu"]["cpu"]
        pi, pt = prev.get("cpu", {}).get("cpu", (i, t))
        total = 100 - pct(i - pi, t - pt) if t != pt else 0.0

        net = {}
        for line in self._read("/proc/net/dev").splitlines()[2:]:
            name, data = line.split(":", 1)
            name, v = name.strip(), data.split()
            if name != "lo" and not name.startswith(("veth", "docker", "br-", "virbr")):
                net[name] = (int(v[0]), int(v[8]))
        rx, tx = sum(v[0] for v in net.values()), sum(v[1] for v in net.values())
        cur["net"] = (rx, tx)
        prx, ptx = prev.get("net", (rx, tx))

        rd = wr = 0
        for line in self._read("/proc/diskstats").splitlines():
            f = line.split()
            if len(f) > 9 and re.fullmatch(r"(nvme\d+n\d+|sd[a-z]+|vd[a-z]+|mmcblk\d+)", f[2]):
                rd, wr = rd + int(f[5]) * 512, wr + int(f[9]) * 512
        cur["disk"] = (rd, wr)
        prd, pwr = prev.get("disk", (rd, wr))

        ticks, procs = {}, []
        uid = os.getuid()
        page = os.sysconf("SC_PAGE_SIZE")
        for d in os.listdir("/proc"):
            if not d.isdigit():
                continue
            try:
                comm, state, tk, rss = parse_pid_stat(self._read(f"/proc/{d}/stat"))
                own = os.stat(f"/proc/{d}").st_uid == uid
            except (ValueError, IndexError, OSError):
                continue
            pid = int(d)
            ticks[pid] = tk
            used = tk - prev.get("ticks", {}).get(pid, tk)
            procs.append({"pid": pid, "name": comm, "cpu": round(100 * used / CLK / dt, 1) if dt else 0.0,
                          "mem": rss * page, "own": own, "state": state})
        cur["ticks"] = ticks
        self.prev, self.at = cur, now

        mem = {}
        for line in self._read("/proc/meminfo").splitlines():
            k, v = line.split(":")
            mem[k] = int(v.split()[0]) * 1024
        disks, seen = [], set()
        for mnt in ("/", "/home", os.path.expanduser("~")):
            try:
                st = os.statvfs(mnt)
                dev = os.stat(mnt).st_dev
            except OSError:
                continue
            if dev in seen:
                continue
            seen.add(dev)
            disks.append({"mount": mnt, "used": (st.f_blocks - st.f_bfree) * st.f_frsize, "total": st.f_blocks * st.f_frsize})
        bat = None
        for b in sorted(glob.glob("/sys/class/power_supply/BAT*")):
            pw = self._read(f"{b}/power_now").strip()
            if not pw and self._read(f"{b}/current_now").strip():
                pw = str(int(self._read(f"{b}/current_now")) * int(self._read(f"{b}/voltage_now", "0") or 0) // 10 ** 6)
            bat = {"pct": int(self._read(f"{b}/capacity", "0") or 0), "status": self._read(f"{b}/status").strip(),
                   "watts": round(int(pw or 0) / 10 ** 6, 1)}
            break
        top = sorted(procs, key=lambda p: (-p["cpu"], -p["mem"]))[:40]
        rate = lambda a, b: max(0, round((a - b) / dt)) if dt else 0  # noqa: E731
        return {"t": "monitor", "host": socket.gethostname(), "cpu": round(total, 1), "cores": [round(c) for c in cores],
                "load": self._read("/proc/loadavg").split()[:3], "temp": self.temps(),
                "mem": {"total": mem.get("MemTotal", 0), "used": mem.get("MemTotal", 0) - mem.get("MemAvailable", 0),
                        "cache": mem.get("Cached", 0) + mem.get("Buffers", 0),
                        "swap_total": mem.get("SwapTotal", 0), "swap_used": mem.get("SwapTotal", 0) - mem.get("SwapFree", 0)},
                "net": {"rx": rate(rx, prx), "tx": rate(tx, ptx)}, "disk": {"read": rate(rd, prd), "write": rate(wr, pwr)},
                "disks": disks, "battery": bat, "uptime": int(float(self._read("/proc/uptime", "0").split()[0])),
                "tasks": len(procs), "procs": top}


def end_program(pid, force):
    """-> what went wrong, or nothing."""
    try:
        os.kill(pid, 9 if force else 15)
        return ""
    except OSError as e:
        return e.strerror


def kill_ok(pid, me=None):
    """Only this user's own processes, never init or Orbit Link's own service."""
    me = me or os.getpid()
    if pid <= 1 or pid == me:
        return False
    try:
        return os.stat(f"/proc/{pid}").st_uid == os.getuid()
    except OSError:
        return False


# ---------------- hub: the phone's live state, Caffeine Mode, and the local socket for the Orbit window ----------------
RUN_DIR = os.path.join(CONF_DIR, "run") if WIN else os.path.join(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"), "orbit")
SOCK = os.path.join(RUN_DIR, "orbitd.sock")
AWAKE = os.path.join(CONF_DIR, "awake.json")
CHUNK = 256 * 1024
MAX_FILE = 4 * 1024 ** 3
# requests the Orbit window may pass on to the phone; nothing else is forwarded
TO_PHONE = {"sms_threads", "sms_thread", "sms_send", "ring", "ring_stop", "notif_reply", "notif_dismiss", "notif_action",
            "media_ctl", "clip_set", "phone_stats", "ringer", "dnd", "torch", "media_vol", "media_seek",
            "adb_wifi", "gallery", "photo", "calls", "call", "albums", "app_icons", "contact_photos", "files", "pull",
            "backup", "timer", "alarm", "stream_vol", "storage_detail", "storage_settings", "cleanup", "cleanup_free",
            "saver", "wifi_scan", "wifi_allow", "wifi_pick", "net_panel"}
PHONE_READS = {"sms_threads", "sms_thread", "calls", "gallery", "albums", "photo", "app_icons", "contact_photos", "files",
               "phone_stats", "storage_detail", "cleanup", "wifi_scan"}  # their answers belong to the phone asked


def art_path(art_id):
    """A file per cover: with one name for all, the window kept showing the previous song's picture."""
    return os.path.join(RUN_DIR, f"art-{art_id}.jpg")


def save_art(art_id, data):
    os.makedirs(RUN_DIR, exist_ok=True)
    with open(art_path(art_id) + ".tmp", "wb") as f:
        f.write(data)
    os.replace(art_path(art_id) + ".tmp", art_path(art_id))
    for old in sorted(glob.glob(art_path("*")), key=os.path.getmtime)[:-8]:
        os.remove(old)



FILE_KINDS = ("file_begin", "file_chunk", "file_end")
# what one phone may ask another (the phone asked still decides: Peers.kt); everything else stays between phone and laptop
RELAYED = {"ring", "ring_stop", "phone_stats", "clip_set", "share_text", "sms_threads", "sms_thread", "sms_send", "calls",
           "gallery", "albums", "photo", "files", "pull", "contact_photos"}
MIRROR_HEAD = b"mirrorscreen"  # where a file chunk has its id


def camera_ask(m):
    return {"t": "camera", "on": True, "facing": int(bool(m.get("facing"))), "max": int(m.get("max", 1280)), "zoom": max(1, min(4, float(m.get("zoom", 1))))}


def mirror_frame(kind, data):
    """To the mirror window: J (JSON) or V (one H.264 picture), a 4-byte length, the bytes."""
    return kind + len(data).to_bytes(4, "big") + data


def battery_alert(pct, charging, hi, lo, said):
    """The alert to show for the phone's battery now, or '' (each one once until the level leaves the zone)."""
    msg = ""
    if hi and charging and pct >= 80:
        msg = f"Charged to {pct}%, you can unplug the phone"
    elif lo and not charging and 0 <= pct <= 20:
        msg = f"Phone battery at {pct}%, plug it in"
    return "" if not msg or said.split(" ")[0:2] == msg.split(" ")[0:2] else msg


async def wifi_near(ssid):
    ok, out = await exe("nmcli", "-t", "-f", "SSID", "device", "wifi", "list", "--rescan", "yes", timeout=20)
    return ok and wifi_seen(out, ssid)


async def wifi_join(ssid):
    return await exe("nmcli", "connection", "up", "id", ssid, timeout=40)


async def wifi_leave(ssid):
    await exe("nmcli", "connection", "down", "id", ssid)


def wifi_seen(nmcli_out, ssid):
    """nmcli -t -f SSID dev wifi list output -> is that network in range?"""
    return bool(ssid) and any(line.replace("\\:", ":") == ssid for line in nmcli_out.splitlines())


def user_dir(kind, usual):
    """The desktop's Downloads or Pictures folder (xdg-user-dir names it; it says home when none is set)."""
    ok = subprocess.run(["xdg-user-dir", kind], capture_output=True, text=True) if os.path.exists(
        "/usr/bin/xdg-user-dir") else None
    d = ok.stdout.strip() if ok and ok.returncode == 0 else ""
    return d if d and os.path.realpath(d) != os.path.realpath(os.path.expanduser("~")) else os.path.expanduser(usual)


def downloads_dir():
    return os.path.join(user_dir("DOWNLOAD", "~/Downloads"), "Orbit")


def pictures_dir():
    d = user_dir("PICTURES", "~/Pictures")
    os.makedirs(d, exist_ok=True)
    return d


def inside(path, home):
    try:
        return os.path.commonpath([path, home]) == home
    except ValueError:  # another drive (Windows)
        return False


def safe_name(name):
    """A file name from the phone, made safe to write: no folders, no hidden files, sane length."""
    name = os.path.basename(str(name).replace("\\", "/")).strip().lstrip(".")
    name = re.sub(r"[\x00-\x1f]", "", name)[:180]
    return name or "file"


def save_folder(to, rel):
    """Where a file from the phone lands: `to` (a folder in home the phone browsed to) or Downloads/Orbit,
    plus the folder path it had on the phone. Nothing outside home, whatever the phone says."""
    home = os.path.realpath(os.path.expanduser("~"))
    base = downloads_dir()
    if to:
        real = os.path.realpath(os.path.expanduser(str(to)))
        # .config/autostart runs things; so does the Startup folder inside AppData
        if os.path.isdir(real) and inside(real, home) and not secret(real, home) and \
                not any(x.startswith(".") for x in os.path.relpath(real, home).split(os.sep)):
            base = real
    parts = [safe_name(p) for p in str(rel or "").replace("\\", "/").split("/") if p.strip(" .")][:16]
    folder = os.path.join(base, *parts)
    os.makedirs(folder, exist_ok=True)
    if not inside(os.path.realpath(folder), home):  # a symlinked folder pointing out
        folder = downloads_dir()
        os.makedirs(folder, exist_ok=True)
    return folder


SECRETS = (".ssh", ".gnupg", ".password-store", ".pki", ".config/orbit", ".local/share/keyrings")


def secret(path, home):
    """Keys and passwords the phone never pulls: ssh, gpg, password stores, keyrings and Orbit's own pairing."""
    rel = os.path.relpath(path, home).replace(os.sep, "/")
    if WIN:  # C:\\Users\\Me\\APPDATA is the same folder
        rel = rel.lower()
    return any(rel == d or rel.startswith(d + "/") for d in (x.lower() if WIN else x for x in SECRETS))


def list_dir(path, hidden=False):
    """A folder in home for the phone's Files tab: folders first, then files, newest first within each."""
    home = os.path.realpath(os.path.expanduser("~"))
    real = os.path.realpath(os.path.expanduser(str(path))) if path else downloads_dir()
    if not path:
        os.makedirs(real, exist_ok=True)
    if not os.path.isdir(real) or not inside(real, home):
        real = home
    items = []
    with os.scandir(real) as it:
        for e in it:
            if e.name.startswith(".") and not hidden:
                continue
            try:
                st = e.stat()
                if getattr(st, "st_file_attributes", 0) & 2 and not hidden:  # Windows' own way to hide a file
                    continue
                items.append({"name": e.name, "dir": e.is_dir(), "size": 0 if e.is_dir() else st.st_size,
                              "mtime": int(st.st_mtime)})
            except OSError:
                continue
    items.sort(key=lambda i: (not i["dir"], -i["mtime"]))
    return {"path": real, "home": home, "items": items[:2000]}


def walk_files(path, limit=5000):
    """(file, folder path relative to the picked item's parent) for a file or a whole folder, symlinks skipped."""
    path = os.path.realpath(path)
    if os.path.isfile(path):
        return [(path, "")]
    out, parent = [], os.path.dirname(path)
    for root, dirs, files in os.walk(path):
        dirs[:] = sorted(d for d in dirs if not os.path.islink(os.path.join(root, d)))
        for f in sorted(files):
            full = os.path.join(root, f)
            if os.path.isfile(full) and not os.path.islink(full):
                out.append((full, os.path.relpath(root, parent)))
                if len(out) >= limit:
                    return out
    return out


def unique_path(folder, name):
    base, ext = os.path.splitext(name)
    path, n = os.path.join(folder, name), 1
    while os.path.exists(path) or os.path.exists(path + ".part"):
        path = os.path.join(folder, f"{base} ({n}){ext}")
        n += 1
    return path


def clip(s, n):
    return str(s or "")[:n]


def clean_notif(m):
    return {"key": clip(m.get("key"), 300), "app": clip(m.get("app"), 80), "pkg": clip(m.get("pkg"), 120),
            "title": clip(m.get("title"), 200), "text": clip(m.get("text"), 2000), "time": int(m.get("time") or 0),
            "reply": bool(m.get("reply")), "actions": [clip(a, 40) for a in (m.get("actions") or [])][:3],
            "clearable": bool(m.get("clearable", True))}


async def notify(title, body="", icon="io.github.sbferdous.OrbitLink"):
    await exe("notify-send", "-a", "Orbit Link", "-i", icon, "--", title, body, timeout=5)  # "--": a text starting with "-" isn't an option


async def listen_local(client):
    """The windows' door: a socket only this user can open."""
    if os.path.exists(SOCK):
        os.remove(SOCK)
    await asyncio.start_unix_server(client, path=SOCK, limit=1024 * 1024)
    os.chmod(SOCK, 0o600)


class Awake:
    """Keep the laptop running with the lid closed: a systemd-inhibit lock held while on.
    Battery rules: warn under 20%, switch off under 10% (only while discharging)."""

    def __init__(self, hub):
        self.hub, self.proc, self.watch, self.warned, self.cup = hub, None, None, False, None

    @property
    def on(self):
        return self.proc is not None and self.proc.returncode is None

    async def set(self, on, why="Kept awake from Orbit Link"):
        if on and not self.on:
            self.proc = await asyncio.create_subprocess_exec(
                "systemd-inhibit", "--what=sleep:idle:handle-lid-switch", "--who=Orbit Link", f"--why={why}",
                "--mode=block", "sleep", "infinity", env=ENV, stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL)
            await asyncio.sleep(0.3)
            if not self.on:
                self.proc = None
                return False
            self.warned = False
            self.watch = asyncio.create_task(self.battery_watch())
        elif not on and self.on:
            self.proc.terminate()
            await self.proc.wait()
            self.proc = None
            if self.watch:
                self.watch.cancel()
        write_json(AWAKE, {"on": bool(on)})
        if self.cup:
            self.cup(self.on)
        await self.hub.broadcast({"t": "awake", "on": self.on})
        return True

    async def tray(self):
        """The coffee cup in the system tray for as long as the service runs (tray.py, on a thread of its own):
        it shows Caffeine Mode and turns it on and off. No tray on this desktop is fine."""
        loop = asyncio.get_running_loop()
        later = lambda coro: asyncio.run_coroutine_threadsafe(coro, loop)

        def run():
            try:
                import importlib.util  # -I: the script's own folder isn't on the import path
                spec = importlib.util.spec_from_file_location(
                    "tray", os.path.join(os.path.dirname(os.path.abspath(__file__)), "tray.py"))
                tray = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(tray)
                tray.run(self.on, lambda on: later(self.set(on)),
                         lambda: later(launch("gtk-launch", "io.github.sbferdous.OrbitLink.desktop")),
                         lambda changed: setattr(self, "cup", changed))
            except Exception as e:  # noqa: BLE001 -- no tray (or no D-Bus) must never stop the service
                print(f"tray: {e!r}", file=sys.stderr)
        threading.Thread(target=run, name="tray", daemon=True).start()

    async def battery_watch(self):
        while self.on:
            b = Laptop.battery()
            if b and b["status"] == "Discharging":
                if b["pct"] < 10:
                    await self.set(False)
                    await self.hub.alert("Caffeine Mode turned off", f"Laptop battery at {b['pct']}%, letting it sleep")
                    return
                if b["pct"] < 20 and not self.warned:
                    self.warned = True
                    await self.hub.alert("Laptop battery low", f"{b['pct']}% left; Caffeine Mode switches off at 10%")
            elif b and b["status"] != "Discharging":
                self.warned = False
            await asyncio.sleep(60)


class Phone:
    """One connected phone. `pid` is stable across reconnects (from its pairing), and is how phones name each other."""

    def __init__(self, ws, pid, name, binary):
        self.ws, self.pid, self.name, self.bin = ws, pid, name, binary  # bin: takes file chunks as binary frames
        self.ip = (getattr(ws, "remote_address", None) or ("",))[0]
        self.info, self.notifs, self.media = {}, {}, None

    def card(self):
        return {"id": self.pid, "name": self.name, "battery": self.info.get("battery", -1),
                "charging": self.info.get("charging", False)}


class Hub:
    """Any number of connected phones; the windows show one of them (`cur`). Phones reach each other through here:
    a message with `peer` goes to that phone, and its answer comes back (see `relay`)."""

    def __init__(self):
        self.phones, self.cur = {}, None  # pid → Phone; the one the windows show
        self.relays, self.pipes = {}, {}  # rid → (asking phone, its id); fid → phone a relayed file goes to
        self.locals, self.waiters, self.rid, self.incoming = set(), {}, 0, {}
        self.saved = {}  # the last files safely on disk, by id: the photo backup asks before it counts one as done
        self.icons = os.path.join(RUN_DIR, "icons")
        self.awake = Awake(self)
        self.bat_said = ""
        self.mirror = None  # the window showing the phone's screen (desktop/mirror.py): its stream writer
        self.clips = []  # what crossed between the two devices; memory only, it may hold secrets
        # the windows' requests that must run one after another: files as picked, and switches flipped twice
        self.lanes = {t: asyncio.Lock() for t in ("send_file", "screen", "away")}
        self.board = None  # the whiteboard's strokes, read from BOARD the first time someone asks

    # the phone the windows show; code written for one phone keeps working through these
    phone = property(lambda self: self.phones.get(self.cur))
    ws = property(lambda self: self.phone.ws if self.phone else None)
    name = property(lambda self: self.phone.name if self.phone else "")
    ip = property(lambda self: self.phone.ip if self.phone else "")
    info = property(lambda self: self.phone.info if self.phone else {})
    notifs = property(lambda self: self.phone.notifs if self.phone else {})
    media = property(lambda self: self.phone.media if self.phone else None)
    bin = property(lambda self: self.phone.bin if self.phone else False)

    def by_ws(self, ws):
        return next((p for p in self.phones.values() if p.ws is ws), None)

    def snapshot(self):
        return {"t": "snapshot", "online": self.ws is not None, "name": self.name, "ip": self.ip, "info": self.info,
                "notifs": list(self.notifs.values()), "media": self.media, "awake": self.awake.on,
                "clips": self.clips, "notes": read_json(NOTES, []),
                "phones": [p.card() for p in self.phones.values()], "cur": self.cur,
                "core": bool(getattr(getattr(self, "server", None), "core", None))}  # with it: Settings → Away from home

    async def peers(self):
        """Every phone learns which other phones are here (and their battery); every window, which phones it can show."""
        cards = [p.card() for p in self.phones.values()]
        for p in list(self.phones.values()):
            try:
                await p.ws.send(json.dumps({"t": "peers", "you": p.pid, "phones": [c for c in cards if c["id"] != p.pid]}))
            except websockets.ConnectionClosed:
                pass
        await self.broadcast({"t": "phones", "phones": cards, "cur": self.cur})

    async def use(self, pid):
        """The windows switch to another phone."""
        if pid not in self.phones or pid == self.cur:
            return {"ok": pid in self.phones}
        self.cur = pid
        self.mirror_event({"state": "off", "why": "Switched to another phone"})
        await self.broadcast(self.snapshot())
        return {"ok": True}

    async def relay(self, src, m):
        """From one phone to another: `peer` names it. Requests (with `id`) get the other phone's answer back."""
        dst = self.phones.get(str(m.get("peer", "")))
        if not dst or dst is src:
            return {"ok": False, "msg": "That phone isn't connected"}
        t, fid = m.get("t"), clip(m.get("fid"), 40)
        if t in FILE_KINDS:  # a file: only its sender may continue it, and a fid in use can't be taken over
            if t == "file_begin" and (fid in self.pipes or fid in self.incoming):
                return {"ok": False, "msg": "That transfer is already going"}
            if t != "file_begin" and self.pipes.get(fid, (None,))[0] is not src:
                return None
        elif t not in RELAYED or "id" not in m:  # questions only, and only the kinds a phone answers another phone
            return {"ok": False, "msg": "Another phone can't do that"}
        if sum(1 for v in self.relays.values() if v[0] is src) >= 32:
            return {"ok": False, "msg": "Too many questions waiting"}
        out = {k: v for k, v in m.items() if k not in ("peer", "id", "rid", "re", "from", "from_name")}
        out.update({"from": src.pid, "from_name": src.name})
        if "id" in m and t not in FILE_KINDS:
            self.rid += 1
            self.relays[self.rid] = (src, m["id"], dst)
            out["rid"] = self.rid
        if t == "file_begin":
            self.pipes[fid] = (src, dst)
        elif t == "file_end":
            self.pipes.pop(fid, None)
        try:
            await dst.ws.send(json.dumps(out))
        except websockets.ConnectionClosed:
            return {"ok": False, "msg": "That phone just disconnected"}
        return None

    async def pipe(self, src, fid, data):
        """A file chunk on its way to another phone (binary frame). Returns False when it isn't one."""
        src_dst = self.pipes.get(fid)
        if not src_dst or src_dst[0] is not src:
            return False
        dst = src_dst[1]
        try:
            if dst.bin:
                await dst.ws.send(fid.encode() + data)
            else:
                await dst.ws.send(json.dumps({"t": "file_chunk", "fid": fid, "data": base64.b64encode(data).decode()}))
        except websockets.ConnectionClosed:
            self.pipes.pop(fid, None)
        return True

    def log_battery(self, pid, level, charging):
        """A point each time the charge or charging changes; two days kept."""
        if not 0 <= level <= 100:
            return
        log = read_json(BATLOG, {})
        mine = log.get(pid, [])
        if mine and mine[-1][1:] == [level, charging]:
            return
        now = int(time.time())
        log[pid] = [x for x in mine if x[0] > now - 2 * 86400][-1500:] + [[now, level, charging]]
        write_json(BATLOG, log)

    async def clipped(self, text, source):
        self.clips = ([{"text": text[:5000], "from": source, "time": int(time.time())}]
                      + [c for c in self.clips if c["text"] != text[:5000]])[:12]
        await self.broadcast({"t": "clips", "clips": self.clips})

    replan = None  # set while the reminder clock runs: a notes change wakes it to look again

    async def reminders(self):
        """Each note's reminder, once, as a desktop notification (phones ring their own alarm from the same field).
        Sleeps until the next one, at most a minute, and looks again after every notes change."""
        self.replan = asyncio.Event()
        while True:
            try:
                n = next_reminder(read_json(NOTES, []))
                wait = 60 if n is None else min(60, n["remind"] - time.time())
                if wait <= 0:
                    lines = (re.sub(r"^[#\-*\s]+|\*\*", "", l).strip() for l in str(n.get("text", "")).splitlines())
                    head = n.get("title") or next((l for l in lines if l), "") or "Note"
                    await notify(head[:120], "Reminder from your notes")
                    if not (await self.notes_op({"t": "note_save", "note": {"id": n["id"], "reminded": True}}, False))["ok"]:
                        await asyncio.sleep(60)  # couldn't mark it: don't ring again at once
                    continue
                self.replan.clear()
                await asyncio.wait_for(self.replan.wait(), wait)
            except asyncio.TimeoutError:
                pass
            except Exception as e:  # noqa: BLE001 -- a bad notes file must not stop reminders for good
                print(f"orbitd: reminders: {e!r}", file=sys.stderr, flush=True)
                await asyncio.sleep(60)

    async def board_op(self, m, ws=None):
        """The whiteboard: board / board_ink / board_erase / board_undo / board_clear from the window (ws None) or a
        phone (its ws). Each change goes on at once to every other device, so pens show while they draw."""
        if self.board is None:
            self.board = [x for x in read_json(BOARD, []) if isinstance(x, dict) and clean_ink(x)]
        b, t = self.board, m.get("t")
        if t == "board":
            return {"ok": True, "strokes": b}
        if t == "board_ink":
            ink = clean_ink(m)
            if not ink:
                return {"ok": False, "msg": "Not a stroke"}
            s = next((x for x in reversed(b) if x["id"] == ink["id"]), None)
            if s:
                s["pts"] = (s["pts"] + ink["pts"])[:INK_MAX]
            else:
                b.append(dict(ink))
                del b[:-BOARD_MAX]
            ev = {"t": "board_ink", **ink, "done": bool(m.get("done"))}
        elif t == "board_undo":  # that device's last stroke
            dev = str(m.get("dev", ""))[:40]
            last = next((x for x in reversed(b) if x["dev"] == dev), None)
            if not last:
                return {"ok": False, "msg": "Nothing to undo"}
            b.remove(last)
            ev = {"t": "board_erase", "ids": [last["id"]]}
        elif t == "board_erase":
            ids = {str(i) for i in m.get("ids", [])[:BOARD_MAX]} if isinstance(m.get("ids"), list) else set()
            b[:] = [x for x in b if x["id"] not in ids]
            ev = {"t": "board_erase", "ids": sorted(ids)}
        elif t == "board_clear":
            b.clear()
            ev = {"t": "board_clear"}
        else:
            return {"ok": False, "msg": "Unknown"}
        if t != "board_ink" or ev["done"]:  # a stroke is saved when it's finished, not at every piece
            write_json(BOARD, b)
        await self.broadcast(ev)
        line = json.dumps(ev)
        for ph in list(self.phones.values()):
            if ph.ws is not ws:  # the one that drew it has it already
                try:
                    await ph.ws.send(line)
                except Exception:  # noqa: BLE001
                    pass
        return {"ok": True}

    async def notes_op(self, m, from_phone):
        """notes / note_save / note_delete from the window or the phone; both sides see every change."""
        notes = read_json(NOTES, [])
        t = m.get("t")
        if t == "note_save":
            got = m.get("note")
            i = next((i for i, x in enumerate(notes) if isinstance(got, dict) and x["id"] == got.get("id")), None)
            old = notes[i] if i is not None else {}
            # what a sender leaves out keeps its value: phone apps from before checklists send only id, text, done
            n = clean_note({**old, **got} if isinstance(got, dict) else got, int(time.time()))
            if not n:
                return {"ok": False, "msg": "Write something first"}
            if old and n["remind"] != old.get("remind"):
                n["reminded"] = False  # a new time rings again
            new = i is None
            if new:
                notes.insert(0, n)
            else:
                notes[i] = n
        elif t == "note_delete":
            nid = m.get("nid", m.get("id"))  # window requests use "id" for replies
            for s in [s for x in notes if x["id"] == nid for s in x.get("images") or []]:
                try:  # its pictures wait out the grace time again, for an undo
                    os.utime(os.path.join(NOTE_IMAGES, s + ".jpg"))
                except OSError:
                    pass
            new, notes = False, [x for x in notes if x["id"] != nid]
        else:
            return {"ok": True, "notes": notes}
        write_json(NOTES, notes)
        prune_note_images(notes, time.time())
        if self.replan:
            self.replan.set()
        await self.broadcast({"t": "notes", "notes": notes})
        for ph in list(self.phones.values()):  # every phone keeps the same notes
            try:  # "fresh" makes the phone ring a notification for a note written on the laptop
                await ph.ws.send(json.dumps({"t": "notes", "notes": notes,
                                               "fresh": n["id"] if t == "note_save" and new and not from_phone else ""}))
            except Exception:  # noqa: BLE001
                pass
        return {"ok": True, "notes": notes}

    async def broadcast(self, ev):
        line = (json.dumps(ev) + "\n").encode()
        for w in list(self.locals):
            # never wait on a window: a busy or hung one would hold up the phone that's being read
            transport = getattr(w, "transport", None)
            if transport and transport.get_write_buffer_size() > 16 << 20:
                self.locals.discard(w)
                w.close()
                continue
            w.write(line)

    async def alert(self, title, text):
        await notify(title, text)
        for ph in list(self.phones.values()):
            try:
                await ph.ws.send(json.dumps({"t": "alert", "title": title, "text": text}))
            except Exception:  # noqa: BLE001
                pass

    # ----- the phone side -----
    async def attach(self, ws, name, binary=False, pid="phone"):
        old = self.phones.get(pid)
        if old and old.ws is not ws:  # the same phone again (a new connection): the old one is dead
            self.drop(old)
            background(old.ws.close())  # not awaited: a half-dead link takes seconds to close
        self.phones[pid] = Phone(ws, pid, name, binary)
        if self.cur not in self.phones:
            self.cur = pid
        await self.broadcast(self.snapshot())
        await self.peers()

    async def detach(self, ws):
        p = self.by_ws(ws)
        if not p:
            return
        self.drop(p)
        if p.pid == self.cur:
            self.cur = next(iter(self.phones), None)
        await self.broadcast(self.snapshot())
        await self.peers()

    def drop(self, p):
        """Forget what a connection had going; whoever calls updates the windows and phones."""
        del self.phones[p.pid]
        for fid in [f for f, x in self.incoming.items() if x.get("by") is p]:
            f = self.incoming.pop(fid)
            f["fh"].close()
            os.remove(f["path"] + ".part")
        for r, (src, their_id, dst) in list(self.relays.items()):
            if src is p:
                del self.relays[r]
            elif dst is p:  # it was asked something: the asker hears it went away
                del self.relays[r]
                background(self.tell(src, {"id": their_id, "ok": False, "from": p.pid, "msg": "That phone disconnected"}))
        self.pipes = {f: v for f, v in self.pipes.items() if p not in v}
        if p.pid == self.cur:
            for fut, _by in self.waiters.values():
                fut.cancel()
            self.waiters.clear()
            self.mirror_event({"state": "off", "why": "The phone disconnected"})
            background(self.stop_view_later())

    @staticmethod
    async def tell(p, m):
        try:
            await p.ws.send(json.dumps(m))
        except websockets.ConnectionClosed:
            pass

    async def stop_view_later(self):
        """The phone dropped off while showing this laptop's screen: stop sharing it unless it's back in a minute."""
        await asyncio.sleep(60)
        if not self.ws and read_json(os.path.join(CONF_DIR, "screen.json"), {}).get("mode") in ("view", "app"):
            await exe(sys.executable, "-I", SCREEN, "off", timeout=25)

    async def ask(self, msg, timeout=20):
        if not self.ws:
            return {"ok": False, "msg": "The phone isn't connected. Open Orbit Link on the phone."}
        self.rid += 1
        rid = self.rid
        fut = asyncio.get_running_loop().create_future()
        self.waiters[rid] = (fut, self.cur)
        try:
            await self.ws.send(json.dumps({**msg, "rid": rid}))
            return await asyncio.wait_for(fut, timeout)
        except (asyncio.TimeoutError, asyncio.CancelledError):
            return {"ok": False, "msg": "The phone didn't answer"}
        finally:
            self.waiters.pop(rid, None)

    async def event(self, t, m, ws=None):
        """Something a phone pushed. Returns True when handled."""
        p = self.by_ws(ws) if ws is not None else self.phone
        if p is None:
            return True
        shown = p is self.phone  # the phone the windows show: they hear about it
        if "re" in m:
            asked = self.relays.get(m.get("re"))
            if asked and asked[2] is p:  # another phone's question, answered by the phone asked: back to it
                src, their_id, _ = self.relays.pop(m["re"])
                reply = {k: v for k, v in m.items() if k != "re"}
                reply.update({"id": their_id, "from": p.pid})
                try:
                    await src.ws.send(json.dumps(reply))
                except websockets.ConnectionClosed:
                    pass
                return True
            fut, by = self.waiters.get(m.get("re"), (None, None))
            if fut and by == p.pid and not fut.done():  # only the phone that was asked can answer
                fut.set_result(m)
            return True
        if t == "mirror":
            self.mirror_event({k: m.get(k) for k in ("state", "w", "h", "touch", "why", "turn", "front") if k in m})
            return True
        if t == "phone":
            old = p.card()
            self.log_battery(p.pid, int(m.get("battery", -1)), bool(m.get("charging")))
            p.info = {"battery": int(m.get("battery", -1)), "charging": bool(m.get("charging")),
                      "net": clip(m.get("net"), 20), "signal": int(m.get("signal", -1)),
                      "wifi": clip(m.get("wifi"), 64), "maker": clip(m.get("maker"), 40),
                      "model": clip(m.get("model"), 60)}
            if p.card() != old:
                await self.peers()
            if not shown:
                return True
            await self.broadcast({"t": "phone", "info": self.info})
            st = read_json(SETTINGS, {})
            msg = battery_alert(self.info["battery"], self.info["charging"], st.get("bat_hi", False),
                                st.get("bat_lo", False), self.bat_said)
            if msg:
                self.bat_said = msg
                await notify("Phone battery", msg, "battery")
            elif 21 < self.info["battery"] < 80:
                self.bat_said = ""
        elif t == "ring_stopped":  # found: stopped on the phone itself
            await self.broadcast({"t": "ringing", "on": False})
        elif t == "appicon":
            os.makedirs(self.icons, exist_ok=True)
            try:
                data = base64.b64decode(m.get("png", ""), validate=True)
            except ValueError:
                return True
            if image_kind(data) == "png" and len(data) < 256 * 1024:
                with open(os.path.join(self.icons, safe_name(m.get("pkg")) + ".png"), "wb") as f:
                    f.write(data)
        elif t == "notifs":
            p.notifs = {n["key"]: n for n in list(map(clean_notif, m.get("items") or []))[:100]}
            if shown:
                await self.broadcast({"t": "notifs", "items": list(self.notifs.values())})
        elif t == "notif":
            n = clean_notif(m)
            new = n["key"] not in p.notifs
            p.notifs[n["key"]] = n
            if shown:
                await self.broadcast({"t": "notif", "item": n})
            if new and not m.get("silent"):
                icon = os.path.join(self.icons, safe_name(n["pkg"]) + ".png")
                title = f"{n['app']}: {n['title']}" if n["title"] else n["app"]
                await notify(title if len(self.phones) < 2 else f"{p.name} · {title}", n["text"][:300],
                             icon if os.path.exists(icon) else "io.github.sbferdous.OrbitLink")
        elif t == "notif_gone":
            if p.notifs.pop(clip(m.get("key"), 300), None) and shown:
                await self.broadcast({"t": "notif_gone", "key": clip(m.get("key"), 300)})
        elif t == "media" and "a" not in m:  # what the phone plays ("a": a button for this computer's music, see dispatch)
            art_id = re.sub(r"[^0-9a-f]", "", clip(m.get("art_id"), 40))  # it names a file
            if m.get("art") and art_id:  # sent only when the cover changes, so kept for a phone not shown too
                try:
                    data = base64.b64decode(m["art"], validate=True)
                except ValueError:
                    data = b""
                if image_kind(data) and len(data) < 1024 * 1024:
                    save_art(art_id, data)
            p.media = None if m.get("none") else {
                "title": clip(m.get("title"), 200), "artist": clip(m.get("artist"), 200), "album": clip(m.get("album"), 200),
                "playing": bool(m.get("playing")), "pos": int(m.get("pos") or 0), "dur": int(m.get("dur") or 0),
                "app": clip(m.get("app"), 80), "at": time.time(),
                "art": art_path(art_id) if art_id and os.path.exists(art_path(art_id)) else "",
                "vol": int(m.get("vol", -1)), "seek": bool(m.get("seek"))}
            if shown:
                await self.broadcast({"t": "media", "media": self.media})
        elif t == "clip":
            text = clip(m.get("text"), 100_000)
            await put_clipboard(text)
            await self.clipped(text, "phone")
            await self.broadcast({"t": "toast", "text": f"{p.name}'s clipboard copied to this laptop"})
            for other in list(self.phones.values()):  # one clipboard: the other phones get it too
                if other is not p:
                    try:
                        await other.ws.send(json.dumps({"t": "clip_set", "text": text, "from": p.pid, "rid": 0}))
                    except websockets.ConnectionClosed:
                        pass
        elif t == "sms_new":
            await self.broadcast({"t": "sms_new", "thread": m.get("thread")})
        elif t == "file_begin":
            size = int(m.get("size") or 0)
            if not 0 <= size <= MAX_FILE or len(self.incoming) > 4 or clip(m.get("fid"), 40) in self.incoming:
                return True
            backup = m.get("backup") is True  # the phone's photo backup: into Pictures, no word about each one
            try:
                folder = save_folder(pictures_dir() if backup else m.get("to"), m.get("dir"))
                name, same = safe_name(m.get("name")), None
                # a photo the backup sends again (favourited, say): it replaces itself rather than making "name (1)"
                if backup and os.path.isfile(os.path.join(folder, name)) and os.path.getsize(os.path.join(folder, name)) == size:
                    same = os.path.join(folder, name)
                path = same or unique_path(folder, name)
                fh = open(path + ".part", "wb")
            except OSError:
                return True
            self.incoming[clip(m.get("fid"), 40)] = {"path": path, "fh": fh, "size": size, "got": 0,
                                                     "quiet": bool(m.get("dir")) or backup, "backup": backup, "by": p}
        elif t == "file_chunk":
            try:
                data = base64.b64decode(m.get("data", ""), validate=True)
            except ValueError:
                data = b""
            self.chunk(clip(m.get("fid"), 40), data, p)
        elif t == "file_end":
            f = self.incoming.get(clip(m.get("fid"), 40))
            if f and f["by"] is p:  # only its sender ends it
                del self.incoming[clip(m.get("fid"), 40)]
                f["fh"].close()
                os.replace(f["path"] + ".part", f["path"])
                self.saved[clip(m.get("fid"), 40)] = True
                if len(self.saved) > 500:
                    del self.saved[next(iter(self.saved))]
                name = os.path.basename(f["path"])
                if not f["quiet"]:  # files of a folder: one note at the end (files_done) instead of hundreds
                    await notify(f"Received from {p.name}", name, "folder-download")
                if not f["backup"]:  # the window's "received" list is for files someone sent
                    await self.broadcast({"t": "received", "path": f["path"], "name": name})
        elif t == "files_done":
            await notify("Received from phone", f"{clip(m.get('name'), 120)} · {int(m.get('n') or 0)} files",
                         "folder-download")
        else:
            return False
        return True

    # ----- the phone's screen (desktop/mirror.py shows it) -----
    def mirror_event(self, ev):
        if self.mirror:
            self.mirror.write(mirror_frame(b"J", json.dumps(ev).encode()))

    def mirror_video(self, data):
        w = self.mirror
        if not w:
            return
        if w.transport.get_write_buffer_size() > 16 << 20:  # the window hangs: let go of it rather than fill memory
            return w.close()
        w.write(mirror_frame(b"V", data))

    async def mirror_session(self, m, reader, writer):
        """One window showing the phone's screen. Frames go down; touch and keys come up as JSON lines. The phone
        captures only as long as this connection is open. {"t": "camera"}: its camera instead, the same way."""
        cam = m.get("t") == "camera"
        if self.mirror:
            writer.write(mirror_frame(b"J", b'{"state": "off", "why": "The phone\'s screen or camera is already open here. Close that first"}'))
            return
        self.mirror = writer
        try:
            r = await self.ask(camera_ask(m) if cam else {"t": "mirror", "on": True, "max": int(m.get("max", 1600)), "fps": int(m.get("fps", 60))})
            if not r.get("ok"):
                why = r.get("msg") or "The phone couldn't share its screen"
                return self.mirror_event({"state": "off", "why": "Update Orbit Link on the phone first"
                                          if why == "Unknown request" else why})
            self.mirror_event({"state": "ask"})
            while line := await reader.readline():
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if self.ws and e.get("t") in ("touch", "nav", "type"):
                    await self.ws.send(json.dumps(e))
                elif cam and self.ws and e.get("t") == "camera":  # other settings while it runs
                    await self.ask(camera_ask(e))
        finally:
            self.mirror = None
            if self.ws:
                await self.ws.send(json.dumps({"t": "camera" if cam else "mirror", "on": False, "rid": 0}))  # nobody waits for the answer

    def chunk(self, fid, data, by=None):
        f = self.incoming.get(fid)
        if not f or (by is not None and f["by"] is not by):  # only the phone sending a file adds to it
            return
        f["got"] += len(data)
        if f["got"] > f["size"]:
            f["fh"].close()
            os.remove(f["path"] + ".part")
            self.incoming.pop(fid)
        else:
            f["fh"].write(data)

    async def send_file(self, path, rel="", quiet=False, to=None):
        """One file to a phone (`to`, or the one shown); `rel` is the folder it goes in under Download/Orbit there."""
        ph = to or self.phone
        if not ph:
            return {"ok": False, "msg": "The phone isn't connected"}
        try:
            size = os.path.getsize(path)
            fh = open(path, "rb")
        except OSError as e:
            return {"ok": False, "msg": str(e)}
        fid, ws = secrets.token_hex(6), ph.ws
        with fh:
            await ws.send(json.dumps({"t": "file_begin", "fid": fid, "name": os.path.basename(path),
                                      "size": size, "dir": rel, "quiet": quiet}))
            while data := fh.read(CHUNK):
                if ph.bin:  # 12-byte id, then the bytes: a third smaller and no JSON to parse
                    await ws.send(fid.encode() + data)
                else:
                    await ws.send(json.dumps({"t": "file_chunk", "fid": fid, "data": base64.b64encode(data).decode()}))
            await ws.send(json.dumps({"t": "file_end", "fid": fid}))
        return {"ok": True}

    async def send_tree(self, path, to=None):
        """A file or a whole folder to a phone, one file after another."""
        for full, rel in walk_files(path):
            if not (await self.send_file(full, rel, quiet=True, to=to))["ok"]:  # the phone asked: its Files tab shows them
                return

    # ----- the Orbit window side (unix socket, newline JSON) -----
    async def local_reply(self, m, writer):
        try:
            try:
                async with self.lanes.get(m.get("t")) or asyncio.Lock():
                    reply = await self.local(m)
            except websockets.ConnectionClosed:  # the phone's link, not this window's: answer, don't hang up
                reply = {"ok": False, "msg": "The phone disconnected. Try again in a moment."}
            except Exception as e:  # noqa: BLE001 -- the window still hears back
                print(f"orbitd: {m.get('t')}: {e!r}", file=sys.stderr, flush=True)
                reply = {"ok": False, "msg": "That didn't work"}
            reply["id"] = m.get("id")
            writer.write((json.dumps(reply) + "\n").encode())
            await writer.drain()
        except (ConnectionError, RuntimeError):
            pass

    async def local_client(self, reader, writer):
        self.locals.add(writer)
        jobs = set()
        try:
            writer.write((json.dumps(self.snapshot()) + "\n").encode())
            while line := await reader.readline():
                try:
                    m = json.loads(line)
                except ValueError:
                    continue
                if m.get("t") in ("mirror", "camera"):  # from here on this connection carries video, not events
                    self.locals.discard(writer)
                    return await self.mirror_session(m, reader, writer)
                # not awaited: the next request (pause, ring) must not queue behind a slow gallery or a sleeping phone
                job = background(self.local_reply(m, writer))
                jobs.add(job)
                job.add_done_callback(jobs.discard)
            await asyncio.gather(*jobs)
        except (ConnectionError, asyncio.IncompleteReadError, websockets.ConnectionClosed):
            pass
        finally:
            self.locals.discard(writer)
            writer.close()

    async def local(self, m):
        t = m.get("t")
        if t == "clip_set":
            await self.clipped(str(m.get("text", "")), "laptop")
        if t in ("clip_forget", "clip_clear"):  # one item (by its text) or all of them
            self.clips = [c for c in self.clips if t == "clip_forget" and c["text"] != str(m.get("text", ""))[:5000]]
            await self.broadcast({"t": "clips", "clips": self.clips})
            return {"ok": True}
        if t == "battery_log":  # the shown phone's charge: [[unix time, percent, charging], ...]
            return {"ok": True, "log": read_json(BATLOG, {}).get(self.cur or "", [])}
        if t in TO_PHONE:
            was = self.cur
            r = await self.ask({k: v for k, v in m.items() if k != "id"})
            if t in PHONE_READS and self.cur != was:  # it's the other phone's: a reply to it would go to this one
                return {"ok": False, "msg": "Switched to another phone"}
            return r
        if t in ("notes", "note_save", "note_delete"):
            return await self.notes_op(m, False)
        if t in BOARD_OPS:
            return await self.board_op(m)
        if t == "pickup":
            return {"ok": True, "items": pickup_items(self.clips, self.media, time.time())}
        if t == "note_image":
            return read_note_image(m.get("sha"))
        if t == "note_image_put":  # a picture the window picked, for a note
            return await asyncio.to_thread(store_note_image, str(m.get("path", "")))
        if t == "lapart":
            return {"ok": True, **await self.server.laptop.media_art(m.get("art"))}
        if t == "use_phone":
            return await self.use(str(m.get("phone", "")))
        if t == "snapshot":
            return self.snapshot()
        if t == "core_link":  # the pairing QR's second half: works from anywhere (core/DESIGN.md)
            core = getattr(self.server, "core", None)  # at home the QR's own address is enough: no second half
            return {"ok": bool(core), "link": core[0].pair_link() if core and self.server.away else ""}
        if t == "away":  # the window's switch: reachable from other networks (it keeps the setting itself)
            if not getattr(self.server, "core", None):
                return {"ok": False, "has": False}
            if "on" in m and bool(m["on"]) != self.server.away:
                await self.server.start_core(bool(m["on"]))
            return {"ok": True, "has": True, "on": self.server.away}
        if t == "awake":
            if "on" in m:
                ok = await self.awake.set(bool(m["on"]))
                return {"ok": ok, "on": self.awake.on, "msg": "" if ok else "Couldn't hold the sleep lock"}
            return {"ok": True, "on": self.awake.on}
        if t == "send_file":
            return await self.send_file(str(m.get("path", "")))
        if t == "hotspot":
            return await self.hotspot(bool(m.get("on")))
        if t in ("stats", "volume", "brightness", "monitor", "screen", "top", "kill"):  # the window's own laptop panel, same code as the phone's
            r = await self.server.dispatch(t, m, None)
            if t == "stats":
                r["wall_path"] = self.server.laptop.wallpaper_path()  # the window draws it on its desk card
            return {"ok": True, **r}
        return {"ok": False, "msg": f"unknown request {t!r}"}

    async def hotspot(self, on, ask_phone=True):
        """Going out: the phone puts up its hotspot (Android only lets the user flip it), this laptop joins it.
        Coming back: drop it, and NetworkManager returns to the home Wi-Fi by itself."""
        ssid = read_json(SETTINGS, {}).get("hotspot", "")
        if not ssid:
            return {"ok": False, "msg": "Pick the phone's hotspot in Orbit Link Settings first"}
        if not on:
            await wifi_leave(ssid)
            return {"ok": True}
        if ask_phone:  # from the laptop window; the phone's own card shows its prompt itself
            r = await self.ask({"t": "hotspot"})
            if not r.get("ok"):
                return r
        self.join_task = asyncio.create_task(self.join_hotspot(ssid))
        return {"ok": True, "msg": "Tap the notification on the phone to turn its hotspot on"}

    async def join_hotspot(self, ssid):
        for _ in range(24):  # two minutes for the user to tap
            await asyncio.sleep(5)
            if await wifi_near(ssid):
                ok, out = await wifi_join(ssid)
                await self.broadcast({"t": "toast", "text": f"Joined {ssid}" if ok else f"Couldn't join {ssid}"})
                await self.alert("Hotspot", f"Laptop joined {ssid}" if ok else f"Couldn't join {ssid}: {out[-120:]}")
                return
        await self.broadcast({"t": "toast", "text": f"Didn't see {ssid}; is the phone's hotspot on?"})

    async def serve_local(self):
        os.makedirs(RUN_DIR, mode=0o700, exist_ok=True)
        os.chmod(RUN_DIR, 0o700)
        await listen_local(self.local_client)
        if read_json(AWAKE, {}).get("on"):
            await self.awake.set(True)  # survive a restart of the service
        await self.awake.tray()
        self.reminder = asyncio.create_task(self.reminders())  # kept: tasks need a reference


# ---------------- server ----------------
# requests that can take from a tenth of a second to half a minute: answered beside the others
SLOW = {"screen", "run", "launch", "apps", "icon", "lapart", "power_info", "sound", "lfiles"}
# the phone's buttons that change what the stats say
CHANGES = {"media", "volume", "brightness", "mic", "output", "run", "monitor", "insomnia"}


class Server:
    def __init__(self, fingerprint):
        self.fp = fingerprint
        self.strangers = 0  # connections that haven't logged in yet
        self.input = None
        self.pen = None  # the phone as a drawing tablet: made the first time it's used
        self.laptop = Laptop()
        self.hub = Hub()
        self.laptop.hub = self.hub
        self.hub.server = self
        self.monitor = Monitor()
        # one at a time each, in the order asked (an older cover must not arrive after a newer one)
        self.lanes = {t: asyncio.Lock() for t in ("screen", "icon", "lapart")}
        self.pokes = {}  # ws of a phone watching stats → set to push them now

    core = None  # (node, bridge) when the Rust core is built (corelink.py)
    away = False  # it's reachable from other networks too
    start_core = None

    def paired_hashes(self):
        return set(read_json(DEVICES, {}))

    async def received(self, sender, name, path):
        """A file another device sent over the core: into Downloads/Orbit, like a phone's."""
        to = unique_path(save_folder("", ""), safe_name(name))
        await asyncio.to_thread(shutil.move, path, to)
        await notify(f"Received from {sender}", os.path.basename(to), "folder-download")
        await self.hub.broadcast({"t": "received", "path": to, "name": os.path.basename(to)})
        return to

    def core_hello(self, msg, token, ws):
        """A paired phone with the core gets this computer's core id and, if it isn't one of its core devices yet, a
        private one-time code to join with (no question: the token proves it). The id it claims is believed only
        when a tunnel from that very id says hello with the token (bridge.proved)."""
        if not self.core:
            return {}
        node, bridge = self.core
        h = token_hash(token)
        if getattr(ws, "frm", None):  # a tunnel: the core vouches for which device this is
            bridge.proved(ws.frm, h)
        cid = str(msg.get("core") or "")
        if not re.fullmatch(r"[0-9a-f]{64}", cid):
            return {}
        out = {"core_id": node.id()}
        now = time.time()
        bridge.given = {k: t for k, t in bridge.given.items() if now - t < 300}
        if not any(d.id == cid for d in node.devices()) and h not in bridge.given:
            bridge.given[h] = now  # one code per phone per 5 minutes: they'd crowd out the one on screen
            out["core"] = node.trusted_link()
        return out

    async def get_pen(self):
        if self.pen is None:
            self.pen = Pen(screen_aspect(await self.laptop.monitors()))
        return self.pen

    def get_input(self):
        if self.input is None:
            self.input = Input()  # created on first use, so an idle daemon holds no device
        return self.input

    @staticmethod
    def commands():
        cmds = read_json(COMMANDS, None)
        if cmds is None:
            write_json(COMMANDS, DEFAULT_COMMANDS)
            cmds = DEFAULT_COMMANDS
        return cmds

    def authorize(self, token):
        devices = read_json(DEVICES, {})
        h = token_hash(token) if isinstance(token, str) else ""
        for known, info in devices.items():
            if hmac.compare_digest(known, h):
                info["last_seen"] = int(time.time())
                write_json(DEVICES, devices)
                return {**info, "pid": known[:12]}  # how other phones and windows name this one
        return None

    def pair(self, code, name):
        pairing = read_json(PAIRING, None)
        if not code_ok(code, pairing, time.time()):
            if pairing:
                pairing["fails"] = pairing.get("fails", 0) + 1
                write_json(PAIRING, pairing)
            return None
        os.remove(PAIRING)  # one use only
        token = secrets.token_urlsafe(32)
        devices = read_json(DEVICES, {})
        devices[token_hash(token)] = {"name": str(name)[:60] or "Phone", "paired": int(time.time()),
                                      "last_seen": int(time.time())}
        write_json(DEVICES, devices)
        return token

    async def handler(self, ws):
        device = None
        stats_task = None
        if self.strangers >= 4:  # not logged in yet: few at a time, as each may send a big message
            return await ws.close(1013, "busy")
        self.strangers += 1
        stranger = True
        bounced = asyncio.get_running_loop().call_later(15, lambda: device is None and asyncio.ensure_future(ws.close(1008, "too slow")))
        try:
            async for raw in ws:
                if isinstance(raw, bytes):  # a file chunk: 12-byte id, then data
                    if device is None or len(raw) <= 12:
                        continue
                    fid = raw[:12].decode("ascii", "replace")
                    if raw[:12] == MIRROR_HEAD:  # the phone's screen, one picture
                        if ws is self.hub.ws:
                            self.hub.mirror_video(raw[12:])
                    elif not await self.hub.pipe(self.hub.by_ws(ws), fid, raw[12:]):  # not on its way to another phone
                        self.hub.chunk(fid, raw[12:], self.hub.by_ws(ws))
                    continue
                try:
                    msg = json.loads(raw)
                    t = msg.get("t")
                except (ValueError, AttributeError):
                    continue
                if device is None:  # only hello/pair until authenticated
                    if t == "hello":
                        device = self.authorize(msg.get("token"))
                        await ws.send(json.dumps({"t": "hello", "ok": bool(device), "host": socket.gethostname(),
                                                  "bin": True, **({"far": far_ip()} if device and far_ip() else {}),
                                                  **(self.wall_have(device["pid"]) if device else {}),
                                                  **(self.core_hello(msg, msg.get("token"), ws) if device else {})}))
                        if not device:
                            return
                        await self.hub.attach(ws, device.get("name", "Phone"), bool(msg.get("bin")), device["pid"])
                    elif t == "pair":
                        token = self.pair(msg.get("code"), msg.get("name", "Phone"))
                        await ws.send(json.dumps({"t": "paired", "ok": bool(token), "token": token,
                                                  "host": socket.gethostname()}))
                        if not token:
                            return
                        return  # the phone connects again with its token
                    if device is not None and stranger:  # logged in: no longer counts as a stranger
                        self.strangers -= 1
                        stranger = False
                    continue
                try:
                    if "peer" in msg and "re" not in msg:  # for another phone
                        reply = await self.hub.relay(self.hub.by_ws(ws), msg)
                        if reply is not None and "id" in msg:
                            await ws.send(json.dumps({**reply, "id": msg["id"]}))
                        continue
                    if await self.hub.event(t, msg, ws):
                        continue
                except websockets.ConnectionClosed:
                    raise
                except Exception as e:  # noqa: BLE001 -- one bad message must not drop the link
                    print(f"orbitd: {t}: {e!r}", file=sys.stderr, flush=True)
                    continue
                if t in SLOW:  # touchpad, buttons and pings keep flowing meanwhile
                    background(self.answer(t, msg, ws))
                else:
                    await self.answer(t, msg, ws)
                if t == "subscribe" and (stats_task is None or stats_task.done()):
                    stats_task = asyncio.create_task(self.push_stats(ws))
                elif t == "unsubscribe" and stats_task:  # the phone's app went to the background: save both batteries
                    stats_task.cancel()
                    stats_task = None
        except websockets.ConnectionClosed:
            pass
        except Exception as e:  # noqa: BLE001 -- one bad client must not take the daemon down
            print(f"client error: {e!r}", file=sys.stderr)
        finally:
            bounced.cancel()
            if stranger:
                self.strangers -= 1
            if stats_task:
                stats_task.cancel()
            self.pokes.pop(ws, None)
            await self.hub.detach(ws)

    async def answer(self, t, msg, ws):
        try:
            async with self.lanes.get(t) or asyncio.Lock():
                reply = await self.dispatch(t, msg, ws)
        except websockets.ConnectionClosed:
            return
        except Exception as e:  # noqa: BLE001 -- say it failed; dropping the link over it would be worse
            print(f"orbitd: {t}: {e!r}", file=sys.stderr, flush=True)
            reply = {"t": "ack", "ok": False, "msg": "The computer couldn't do that"}
        if t in CHANGES and ws in self.pokes:
            self.pokes[ws].set()
        if reply is None:
            return
        if "id" in msg:
            reply["id"] = msg["id"]
        try:
            await ws.send(json.dumps(reply))
        except websockets.ConnectionClosed:
            pass

    def wall_have(self, pid):
        """Which of the phone's wallpapers is on this computer, so the phone sends it again when the copy here is old
        or gone. Only with one phone: they share the one file."""
        if any(p != pid for p in self.hub.phones):
            return {}
        try:
            with open(WALLPAPER, "rb") as f:
                return {"wall_have": hashlib.sha256(f.read()).hexdigest()}
        except OSError:
            return {"wall_have": ""}

    async def push_stats(self, ws):
        said = False
        poke = self.pokes[ws] = asyncio.Event()
        while True:
            try:
                await ws.send(json.dumps(await self.laptop.stats()))
            except websockets.ConnectionClosed:
                return
            except Exception as e:  # one bad reading (an odd machine, a vanished sensor) must not stop the stream
                if not said:
                    print(f"orbitd: stats: {e!r}", file=sys.stderr, flush=True)
                    said = True
            try:  # every 2 s, and right after the phone changed something, so its slider or button is confirmed
                await asyncio.wait_for(poke.wait(), 2)
                poke.clear()
                await asyncio.sleep(.15)  # a player takes a moment to say it paused
            except asyncio.TimeoutError:
                pass

    sleep_at, sleeper = 0, None

    def sleep_in(self, minutes):
        if self.sleeper:
            self.sleeper.cancel()
        self.sleeper, self.sleep_at = None, int(time.time()) + minutes * 60 if minutes else 0
        if minutes:
            self.sleeper = asyncio.create_task(self.sleep_then(minutes))

    async def sleep_then(self, minutes):
        await asyncio.sleep(minutes * 60 - 60)
        await notify("Sleeping in one minute", "Your phone set a sleep timer. Cancel it there, on Home → Power")
        await asyncio.sleep(60)
        self.sleep_at = 0
        await self.laptop.run(next(c for c in DEFAULT_COMMANDS if c["id"] == "sleep"))

    async def dispatch(self, t, m, ws):
        inp = self.get_input if t in ("move", "scroll", "button", "key", "text") else None
        if t == "pen":
            (await self.get_pen()).write(m)
        elif t == "move":
            inp().move(m.get("dx", 0), m.get("dy", 0))
        elif t == "scroll":
            inp().scroll(m.get("dy", 0), m.get("dx", 0))
        elif t == "button":
            inp().button(m.get("b", "left"), m.get("a", "click"))
        elif t == "key":
            return {"t": "ack", "ok": inp().key(str(m.get("k", "")), m.get("mods", []))}
        elif t == "text":
            return {"t": "ack", "ok": await inp().text(str(m.get("s", ""))[:2000])}
        elif t == "stats":
            return await self.laptop.stats()
        elif t == "screen":  # phone as a second screen; reply carries the stream's one-time password
            do = m.get("do")
            if do == "layout":
                args = ["layout", str(m.get("side", "")), str(m.get("orient", "")), str(m.get("text", ""))]
            elif do in ("terminal", "move", "status", "view"):
                args = [do]
            elif do == "app":  # a laptop app on the phone, on a screen of its own
                app_id = str(m.get("app", ""))
                if not any(a["id"] == app_id for a in await self.laptop.apps()):  # only real, visible apps
                    return {"t": "screen", "ok": False, "error": "That app isn't on the laptop"}
                args = ["app", str(m.get("size", ""))[:20], str(m.get("scale", ""))[:8], app_id]
            else:
                args = ["on", str(m.get("size", ""))[:20]] if m.get("on") else ["off"]
            ok, res = await self.laptop.screen(args)
            if do == "view" and res.get("viewing"):  # never watched unseen
                await notify("Your phone is viewing this screen", "It stops when you close it on the phone")
            if do == "app" and res.get("app"):
                await notify("A laptop app is open on your phone", "It comes back here when you close it on the phone")
            return {"t": "screen", "ok": ok, **res}
        elif t in ("subscribe", "unsubscribe"):
            return None
        elif t == "hotspot":  # the phone's Caffeine card: put the hotspot up, this laptop joins it
            return {"t": "ack", **(await self.hub.hotspot(bool(m.get("on")), ask_phone=False))}
        elif t == "insomnia":
            ok = await self.hub.awake.set(bool(m.get("on")))
            return {"t": "ack", "ok": ok, "msg": "" if ok else "Couldn't hold the sleep lock"}
        elif t == "volume":
            v = max(0, min(150, int(m.get("v", 0))))
            return {"t": "ack", "ok": await self.laptop.set_volume(v)}
        elif t == "power_info":
            info = await self.laptop.power_info()
            return {"t": "power_info", "ok": True, **info, **({} if info.get("battery") else pc_info(self.laptop, time.time())), "sleep_at": self.sleep_at}
        elif t == "sleep_in":  # {min}: puts the computer to sleep after that long; 0 forgets it
            self.sleep_in(max(0, min(720, int(m.get("min") or 0))))
            return {"t": "ack", "ok": True, "sleep_at": self.sleep_at}
        elif t == "power_mode":
            ok = await self.laptop.set_power_mode(str(m.get("mode", "")))
            return {"t": "ack", "ok": ok, "msg": "" if ok else "The laptop couldn't change its power mode"}
        elif t == "sound":
            return {"t": "sound", "ok": True, **await self.laptop.sound()}
        elif t == "mic":  # {v} sets its level, {mute} silences it or not
            ok = await (self.laptop.set_mic(mute=bool(m["mute"])) if "mute" in m else self.laptop.set_mic(max(0, min(100, int(m.get("v", 0))))))
            return {"t": "ack", "ok": ok}
        elif t == "output":  # only one of the outputs the laptop itself listed
            if m.get("sink") not in [x["id"] for x in (await self.laptop.sound())["outputs"]]:
                return {"t": "ack", "ok": False, "msg": "That speaker isn't there any more"}
            return {"t": "ack", "ok": await self.laptop.set_output(m["sink"])}
        elif t == "brightness":
            v = max(1, min(100, int(m.get("v", 50))))
            return {"t": "ack", "ok": await self.laptop.set_brightness(v)}
        elif t == "monitor":
            name, on = str(m.get("name", "")), bool(m.get("on"))
            if not monitor_change_ok(await self.laptop.monitors(), name, on):
                return {"t": "ack", "ok": False, "msg": "Can't turn off the only screen"}
            ok, out = await self.laptop.set_monitor(name, on)
            return {"t": "ack", "ok": ok, "msg": "" if ok else out}
        elif t in ("notes", "note_save", "note_delete"):
            return {"t": "notes", **await self.hub.notes_op(m, True)}
        elif t in BOARD_OPS:
            return {"t": "board", **await self.hub.board_op(m, ws)}
        elif t == "note_image":  # the phone has only the hash of a picture in a note
            return {"t": "note_image", **read_note_image(m.get("sha"))}
        elif t == "lapart":
            return {"t": "lapart", **await self.laptop.media_art(m.get("art"))}  # ("id" is the request's own number)
        elif t == "media" and m.get("a") == "seek":
            player = str(m.get("player", ""))
            try:
                ok = await self.laptop.media_seek(player, int(m.get("ms") or 0))
            except Exception:  # noqa: BLE001
                ok = False
            return {"t": "ack", "ok": ok}
        elif t == "media":
            try:
                ok = await self.laptop.media_action(str(m.get("player", "")), str(m.get("a", "")))
            except Exception:  # noqa: BLE001
                ok = False
            return {"t": "ack", "ok": ok}
        elif t == "top":  # btop-like sample for the phone's Monitor tab
            return self.monitor.sample()
        elif t == "lapwall":  # the desktop wallpaper, sent only when the phone's copy is stale
            wid, data = self.laptop.wallpaper()
            if not data or m.get("have") == wid:
                return {"t": "lapwall", "id": wid}
            return {"t": "lapwall", "id": wid, "data": base64.b64encode(data).decode()}
        elif t == "kill":
            pid = int(m.get("pid") or 0)
            if not kill_ok(pid):
                return {"t": "ack", "ok": False, "msg": "Orbit Link only ends your own programs"}
            msg = end_program(pid, bool(m.get("force")))
            return {"t": "ack", "ok": not msg, "msg": msg}
        elif t == "apps":
            return {"t": "apps", "apps": await self.laptop.apps()}
        elif t == "lfiles":  # the phone's Files tab browsing this laptop's home
            try:
                return {"t": "lfiles", "ok": True, **list_dir(m.get("path", ""), bool(m.get("hidden")))}
            except OSError as e:
                return {"t": "lfiles", "ok": False, "msg": e.strerror}
        elif t == "lpull":
            home = os.path.realpath(os.path.expanduser("~"))
            paths = [os.path.realpath(str(p)) for p in (m.get("paths") or [])[:200]]
            paths = [p for p in paths if os.path.exists(p) and inside(p, home) and not secret(p, home)]
            if not paths:
                return {"t": "ack", "ok": False, "msg": "Nothing to send"}

            async def pull():
                for p in paths:
                    await self.hub.send_tree(p, self.hub.by_ws(ws))  # to the phone that asked
            background(pull())  # the link keeps answering while the files stream
            return {"t": "ack", "ok": True, "n": sum(len(walk_files(p)) for p in paths)}
        elif t == "icon":
            return {"t": "icon", "icon": m.get("icon", ""), "png": await self.laptop.icon_png(str(m.get("icon", "")))}
        elif t == "launch":
            app_id = str(m.get("app", ""))
            if not any(a["id"] == app_id for a in await self.laptop.apps()):  # only real, visible apps
                return {"t": "ack", "ok": False}
            ok = await self.laptop.open_app(app_id)
            return {"t": "ack", "ok": ok, "msg": "" if ok else "The app wouldn't start"}
        elif t == "commands":
            return {"t": "commands", "commands": self.commands()}
        elif t in ("command_save", "command_delete"):  # the paired phone edits the laptop's list; the laptop is told
            cmds = [c for c in self.commands() if c["id"] != (m.get("cmd") if t == "command_delete" else None)]
            if t == "command_save":
                new = clean_command(m.get("command"), {c["id"] for c in cmds})
                if not new:
                    return {"t": "ack", "ok": False, "msg": "That command isn't complete"}
                i = next((i for i, c in enumerate(cmds) if c["id"] == new["id"]), None)
                if i is None:
                    cmds.append(new)
                else:
                    cmds[i] = new
                await notify(f"Phone saved the command “{new['name']}”", new["cmd"][:200])
            write_json(COMMANDS, cmds)
            return {"t": "commands", "ok": True, "commands": cmds}
        elif t == "run":
            cmd = next((c for c in self.commands() if c["id"] == m.get("cmd")), None)
            if not cmd:  # only commands from the laptop's own list ever run
                return {"t": "ack", "ok": False}
            ok, out = await self.laptop.run(cmd)
            return {"t": "ack", "ok": ok, "msg": out[-300:]}
        elif t == "wallpaper":
            try:
                data = base64.b64decode(m.get("data", ""), validate=True)
            except ValueError:
                data = b""
            if not data or len(data) > MAX_WALLPAPER or not image_kind(data):
                return {"t": "ack", "ok": False}
            tmp = WALLPAPER + ".tmp"
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, WALLPAPER)
            return {"t": "ack", "ok": True}
        elif t == "ping":
            return {"t": "pong"}
        elif t == "file_saved":  # answered in order, so a file ended just before is in by now (or was thrown away)
            return {"t": "file_saved", "ok": clip(m.get("fid"), 40) in self.hub.saved}
        return None


class Discovery(asyncio.DatagramProtocol):
    """Answers 'ORBIT?' broadcasts so the phone finds the laptop after its IP changes."""

    def __init__(self, fp):
        self.reply = json.dumps({"orbit": 1, "port": PORT, "fp": fp, "host": socket.gethostname()}).encode()

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        if data.strip() == b"ORBIT?":
            self.transport.sendto(self.reply, addr)


def code_stamp(folder=os.path.dirname(os.path.realpath(__file__))):
    """The app's own files and when they last changed: a package upgrade replaces them under a running service."""
    return {f: os.stat(f).st_mtime_ns for f in sorted(glob.glob(os.path.join(folder, "*.py")))}


async def restart_on_upgrade(hub, every=30, folder=os.path.dirname(os.path.realpath(__file__))):
    """An upgrade doesn't restart a user service, so the old code would keep running (and miss every fix)
    until logout. Once the new files have settled, exit and let systemd start the new version."""
    start, seen = code_stamp(folder), None
    while True:
        await asyncio.sleep(every)
        now = code_stamp(folder)
        if now == start:
            continue
        if now != seen:  # still being written: wait for one quiet round
            seen = now
            continue
        if hub.awake.on:  # keep a closed laptop from sleeping in the seconds before the new service holds it again
            await exe("systemd-run", "--user", "--collect", "systemd-inhibit", "--what=sleep:idle:handle-lid-switch",
                      "--who=Orbit Link", "--why=Updating Orbit Link", "--mode=block", "sleep", "30")
        print("orbitd: updated on disk, restarting", flush=True)
        os._exit(75)  # non-zero: Restart=on-failure brings up the new version


async def when_free(start):
    """Starts a listener; while the port is taken (another user's Orbit Link), waits instead of crashing."""
    said = False
    while True:
        try:
            return await start()
        except OSError as e:
            if e.errno not in (errno.EADDRINUSE, 10048):  # 10048: Windows' own number for it
                raise
            if not said:
                print(f"port {PORT} or {DISCOVERY_PORT} is in use, probably by another user's Orbit Link; waiting for it", flush=True)
            said = True
            await asyncio.sleep(3)


async def main():
    cert, key, fp = ensure_cert()
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(cert, key)
    server = Server(fp)
    server.commands()
    loop = asyncio.get_running_loop()
    try:
        sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))  # python -I leaves this folder out
        import corelink
        kind = "laptop" if Laptop.battery() else "computer"
        info = {"name": socket.gethostname(), "kind": kind, "os": "windows" if WIN else "linux"}

        async def core(away):
            """Starts the core, or starts it again after "Away from home" was switched (its phones reconnect)."""
            if server.core:
                old, server.core = server.core, None
                await corelink.stop(old)
            server.core = await corelink.start(server, CONF_DIR, info, websockets.ConnectionClosed, away)
            server.away = away
        server.start_core = core
        await core(read_json(SETTINGS, {}).get("away") is True)
        if server.core:
            print(f"orbitd: core {server.core[0].id()[:16]}…", flush=True)
    except Exception as e:  # noqa: BLE001 -- without the core, phones still connect the old way
        print(f"orbitd: no core: {e!r}", file=sys.stderr, flush=True)
    await when_free(lambda: loop.create_datagram_endpoint(lambda: Discovery(fp), local_addr=("0.0.0.0", DISCOVERY_PORT)))
    await server.hub.serve_local()
    server.hub.busy = asyncio.create_task(watch_busy(server.laptop))
    server.hub.upgrader = asyncio.create_task(restart_on_upgrade(server.hub))  # kept: tasks need a reference
    # compression off: files and video are compressed already; zipping them again costs battery
    listener = await when_free(lambda: websockets.serve(server.handler, "0.0.0.0", PORT, ssl=ctx, max_size=MAX_WALLPAPER * 2,
                                                        ping_interval=20, ping_timeout=20, compression=None))
    print(f"orbitd on {lan_ip()}:{PORT} fp={fp[:16]}…", flush=True)
    try:
        await asyncio.Future()
    finally:
        listener.close()


try:
    import websockets
except ImportError:  # only the daemon needs it; --selftest/--info work without
    websockets = None

if WIN:
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))  # python -I leaves this folder out
    import winhost
    winhost.take_over(sys.modules[__name__])

if __name__ == "__main__":
    if sys.argv[1:] == ["--selftest"]:
        selftest()
    elif sys.argv[1:] == ["--info"]:  # used by the Orbit window to build the pairing QR
        _, _, fp = ensure_cert()
        print(json.dumps({"host": lan_ip(), "port": PORT, "fp": fp, "name": socket.gethostname()}))
    else:
        asyncio.run(main())
