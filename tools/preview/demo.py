"""A made-up phone for the preview (preview.py): Phone.answer(m) is what the window's request m gets back, as from
orbitd and the phone, and the events the real service pushes (notes, clips, a photo that landed) go to emit(m).
Every name, number, photo, song and word here is invented. Needs desktop/ on sys.path, as preview.py sets it."""
import asyncio
import base64
import colorsys
import datetime
import io
import math
import os
import random
import time

import cairo
import gi

gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, GLib  # noqa: E402

import notepad  # noqa: E402
import orbit  # noqa: E402
import orbitd  # noqa: E402

AT = datetime.datetime.combine(datetime.date.today(), datetime.time(9, 41)).timestamp()  # the drawn phone's fixed clock
PID = "a" * 12  # the service's id for the sample "Pixel 8": the start of its key in the sample devices.json


def ago(mins):
    """Milliseconds since 1970, `mins` minutes before the clock."""
    return int((AT - mins * 60) * 1000)


# ---------------------------------------------------------------- pictures
def picture(i, w, h, shot=False):
    """A made-up photo (a sky, a sun, two hills, in colours of its own), or a made-up chat screenshot: a cairo surface."""
    s = cairo.ImageSurface(cairo.FORMAT_RGB24, w, h)
    cr = cairo.Context(s)
    hue = (i * 0.137) % 1
    tint = lambda dh, sat, v: colorsys.hsv_to_rgb((hue + dh) % 1, sat, v)  # noqa: E731
    if shot:
        cr.set_source_rgb(0.96, 0.96, 0.97)
        cr.paint()
        cr.set_source_rgb(*tint(0, 0.5, 0.45))
        cr.rectangle(0, 0, w, h * 0.08)
        cr.fill()
        for k in range(10):  # chat bubbles, theirs on the left, mine on the right
            mine = k % 3 == 1
            bw = w * (0.4 + 0.2 * ((k * 0.37 + i * 0.11) % 1))
            cr.set_source_rgb(*(tint(0, 0.45, 0.85) if mine else (0.86, 0.87, 0.9)))
            cr.rectangle(w * 0.95 - bw if mine else w * 0.05, h * (0.12 + k * 0.08), bw, h * 0.055)
            cr.fill()
        return s
    sky = cairo.LinearGradient(0, 0, 0, h)
    sky.add_color_stop_rgb(0, *tint(0, 0.6, 0.85))
    sky.add_color_stop_rgb(1, *tint(0.09, 0.3, 1))
    cr.set_source(sky)
    cr.paint()
    cr.set_source_rgb(1, 0.93, 0.78)
    cr.arc(w * (0.25 + 0.5 * ((i * 0.31) % 1)), h * 0.33, min(w, h) * 0.11, 0, 2 * math.pi)
    cr.fill()
    for k, (top, v) in enumerate(((0.58, 0.5), (0.7, 0.34))):  # a far hill, then a near one
        cr.move_to(0, h)
        for x in range(0, w + 48, max(1, w // 48)):
            cr.line_to(x, h * (top + 0.06 * math.sin(x / w * (6 + 3 * k) + i + k)))
        cr.line_to(w, h)
        cr.close_path()
        cr.set_source_rgb(*tint(0.45 + 0.05 * k, 0.55, v))
        cr.fill()
    return s


def jpeg(surface):
    png = io.BytesIO()
    surface.write_to_png(png)
    loader = GdkPixbuf.PixbufLoader()
    loader.write(png.getvalue())
    loader.close()
    return bytes(loader.get_pixbuf().save_to_bufferv("jpeg", ["quality"], ["85"])[1])


def save(surface, path):
    if path.endswith(".png"):
        return surface.write_to_png(path)
    with open(path, "wb") as f:
        f.write(jpeg(surface))


# ---------------------------------------------------------------- the phone's things
ALBUMS = {"101": "Camera", "102": "Screenshots", "103": "Holiday 2026", "104": "Downloads"}
SIZES = [(2400, 1800), (1800, 2400), (2400, 1800), (1080, 2400), (2400, 1350)]


def photos():
    out = []
    for i in range(72):
        w, h = SIZES[i % len(SIZES)]
        t = int(AT - 1500 - i * 9000 - i * 2671 % 3600)  # every few hours, back over a week
        shot = h > 2 * w
        out.append({"id": 1000 + i, "time": t, "w": w, "h": h, "shot": shot,
                    "name": time.strftime("Screenshot_%Y%m%d-%H%M%S.png" if shot else "IMG_%Y%m%d_%H%M.jpg", time.localtime(t)),
                    "album": "102" if shot else "103" if 20 <= i < 40 else "104" if i % 7 == 6 else "101"})
    return out


PHOTOS = photos()

# who, number, messages oldest first: (minutes before the clock, sent from this phone, text)
THREADS = [("Plumber", "+1 555 0101", [(1520, False, "Hello, it's about the kitchen tap. Is Thursday OK?"),
                                       (1500, True, "Thursday works. Morning or afternoon?"),
                                       (14, False, "I can come Thursday at 10. Leave the cupboard under the sink empty please")]),
           ("Book club", "+1 555 0123", [(3000, False, "Next book: the one with the lighthouse on the cover"),
                                         (2950, True, "Got it, halfway through already"),
                                         (55, False, "We moved to Friday 7 pm, same café")]),
           ("Bike shop", "+1 555 0144", [(200, True, "Hi, is my bike ready?"),
                                         (130, False, "Yes! New chain and brakes done. Open until 6")]),
           ("Parcel service", "55501", [(300, False, "Your parcel arrives today between 13:00 and 15:00. Code 4821")]),
           ("Neighbour, flat 4B", "+1 555 0177", [(2900, False, "Thanks for watering the plants!"), (2890, True, "Any time 🙂")])]
CALLS = [("Plumber", "+1 555 0101", "missed", 25, 0), ("Bike shop", "+1 555 0144", "in", 140, 95),
         ("", "+1 555 0190", "missed", 300, 0), ("Book club", "+1 555 0123", "out", 1600, 412),
         ("Neighbour, flat 4B", "+1 555 0177", "in", 2950, 63), ("Bakery", "+1 555 0160", "out", 4400, 48)]
NOTIFS = [{"key": "n1", "app": "Messages", "pkg": "org.example.messages", "title": "Plumber", "time": ago(14),
           "text": "I can come Thursday at 10. Leave the cupboard under the sink empty please", "reply": True,
           "actions": ["Mark as read"]},
          {"key": "n2", "app": "Calendar", "pkg": "org.example.calendar", "title": "Dentist at 10:30",
           "text": "In 50 minutes · Main Street clinic", "time": ago(2)},
          {"key": "n3", "app": "Weather", "pkg": "org.example.weather", "title": "Rain from 3 pm",
           "text": "Take an umbrella if you go out this afternoon", "time": ago(45)}]
CLIPS = [("https://example.com/recipes/lentil-soup", "phone", 2),
         ("Meeting moved to Thursday 3 pm, room 4B. Bring the printed budget.", "laptop", 30),
         ("Hi! Thanks again for feeding the cat while we were away. The spare key is back under the blue pot, and "
          "there's a jar of plum jam on your doorstep, from the tree in the garden.\n\nWe're back on Sunday evening. "
          "If the parcel for flat 4B comes before then, could you keep it for them? They asked last week.\n\n"
          "Shop list for the weekend: eggs, rice, tomatoes, bread, milk, two lemons.", "laptop", 90),
         ("sudo dnf install scrcpy android-tools", "laptop", 1750), ("482913", "phone", 2160)]
APPS = sorted(({"name": n, "pkg": "org.example." + n.lower().replace(" ", ""), "system": s} for n, s in (
    ("Bus Times", False), ("Budget", False), ("Calculator", True), ("Calendar", False), ("Camera", True),
    ("Clock", True), ("Contacts", True), ("Files", True), ("Gallery", False), ("Maps", False), ("Messages", True),
    ("Music", False), ("Notes", False), ("Orbit Link", False), ("Phone", True), ("Podcasts", False),
    ("Recipes", False), ("Settings", True), ("Weather", False), ("Wallet", False))),
              key=lambda a: (a["system"], a["name"].lower()))
# the phone's storage, as the Files page browses it: name, a folder, size (a folder: how many items), minutes ago
FILES = {"": [("Alarms", True, 0, 9000), ("DCIM", True, 1, 25), ("Documents", True, 3, 2000), ("Download", True, 6, 95),
              ("Music", True, 24, 30000), ("Pictures", True, 1, 25), ("Recordings", True, 2, 7000)],
         "DCIM": [("Camera", True, sum(p["album"] != "102" for p in PHOTOS), 25)],
         "Pictures": [("Screenshots", True, sum(p["shot"] for p in PHOTOS), 160)],
         "Documents": [("Recipe book.pdf", False, 4_200_000, 2000), ("Budget 2026.ods", False, 38_000, 5200),
                       ("Bike service receipt.pdf", False, 160_000, 130)],
         "Download": [("Bus timetable.pdf", False, 820_000, 95), ("Train tickets.pdf", False, 240_000, 1300),
                      ("lentil-soup-recipe.txt", False, 2_100, 2), ("Holiday map.png", False, 1_900_000, 9000),
                      ("podcast-episode-12.mp3", False, 48_000_000, 12000), ("photos-backup.zip", False, 310_000_000, 20000)],
         "Recordings": [("Voice memo 1.m4a", False, 1_200_000, 7000), ("Voice memo 2.m4a", False, 3_400_000, 300)]}
STORAGE = {"total": 128_000_000_000, "free": 41_300_000_000, "photos": 18_200_000_000, "videos": 31_400_000_000,
           "audio": 2_100_000_000, "downloads": 4_600_000_000}
# Make room: big videos (MB, days ago, a name or None for the camera's own) and old downloads (name, MB, days ago)
VIDEOS = [(1480, 41, "School concert.mp4"), (1210, 96, None), (990, 12, None), (870, 160, "Screen recording 2026-07-03.mp4"),
          (760, 64, None), (690, 230, None), (640, 33, None), (590, 300, "Holiday 2026 - the boat.mp4"), (520, 180, None),
          (470, 21, None), (430, 120, None), (390, 75, None), (350, 9, None), (320, 260, None)]
OLD_DOWNLOADS = [("game-data-installer.zip", 920, 400), ("maps-offline-region.zip", 540, 300), ("photos-backup.zip", 310, 200),
                 ("photo-editor-beta.apk", 118, 210), ("budget-app-3.2.apk", 64, 150), ("podcast-episode-12.mp3", 48, 120),
                 ("Holiday brochure.pdf", 22, 380), ("keyboard-theme.apk", 12, 500)]
NETS = [("Home-5G", 4, True), ("Home-2.4G", 3, True), ("Neighbour-Guest", 2, False), ("Flat-4B", 1, True),
        ("Corner Café", 1, False)]
RSSI = [-88, -80, -72, -63, -54]  # a Wi-Fi level 0..4 as dBm, for the stats after a switch


def cleanup_lists():
    """The sample phone's big videos and old downloads, as `cleanup` lists them (times in seconds, as MediaStore)."""
    vids = [{"id": 5000 + i, "size": mb * 1_000_000, "time": int(AT - days * 86400 - i * 3917),
             "name": name or time.strftime("VID_%Y%m%d_%H%M%S.mp4", time.localtime(AT - days * 86400 - i * 3917))}
            for i, (mb, days, name) in enumerate(VIDEOS)]
    return vids, [{"id": 7000 + i, "name": name, "size": mb * 1_000_000, "time": int(AT - days * 86400)}
                  for i, (name, mb, days) in enumerate(OLD_DOWNLOADS)]


WORDS = ["Morning light on the window", "Coffee going cold again", "We said we'd leave by seven", "Now it's half past ten",
         "", "Keys are on the table", "Shoes beside the door", "Every road leads somewhere", "We haven't been before"]


def battery_log(now):
    """48 h, a point per change: days drain ~4 %/h, nights ~0.6 %/h, three charges, plugged in for the last 25 min."""
    charges = [(now - 41 * 3600, now - 40.2 * 3600, 1.6), (now - 31 * 3600, now - 27.5 * 3600, 0.35),
               (now - 15 * 3600, now - 14.4 * 3600, 1.5), (now - 25 * 60, now + 1, 0.55)]
    t, pct, out, last = now - 48 * 3600, 71.0, [], None
    while t <= now:
        chg = next((rate for a, b, rate in charges if a <= t < b), None)
        pct = min(100.0, pct + chg) if chg else max(3.0, pct - (0.6 if time.localtime(t).tm_hour < 7 else 4.2) / 60)
        if (int(pct), bool(chg)) != last:
            last = (int(pct), bool(chg))
            out.append([int(t), int(pct), bool(chg)])
        t += 60
    return out


def rates(k):
    """Download and upload speed at poll k: busy, then quieter, a little noise; the same in every run."""
    return (int(1_400_000 + 1_100_000 * math.sin(k / 3) ** 2 + 300_000 * random.Random(k).random()),
            int(90_000 + 120_000 * abs(math.sin(k / 2.3))))



def sample_board():
    """A quick sketch on the whiteboard: a box with a squiggle, an arrow to a circle, a highlighted line."""
    def stroke(sid, dev, c, pts, tool="pen", w=3.0):
        return {"id": sid, "dev": dev, "c": c, "w": w, "tool": tool,
                "pts": [[round(x, 4), round(y, 4), round(.45 + .35 * math.sin(i / 3), 3)] for i, (x, y) in enumerate(pts)]}
    box = [(.08, .18), (.3, .18), (.3, .4), (.08, .4), (.08, .18)]
    box = [(a[0] + (b[0] - a[0]) * t / 12, a[1] + (b[1] - a[1]) * t / 12) for a, b in zip(box, box[1:]) for t in range(12)]
    wave = [(.11 + i * .012, .29 + .025 * math.sin(i / 1.6)) for i in range(15)]
    arrow = [(.32 + i * .014, .29 + .12 * (i / 15) ** 2) for i in range(16)]
    head = [(.51, .38), (.535, .41), (.505, .43)]
    ring = [(.62 + .1 * math.cos(a / 20 * math.pi), .44 + .16 * math.sin(a / 20 * math.pi)) for a in range(41)]
    peak = [(.78, .78), (.85, .58), (.93, .74)]
    peak = [(a[0] + (b[0] - a[0]) * t / 10, a[1] + (b[1] - a[1]) * t / 10) for a, b in zip(peak, peak[1:]) for t in range(11)]
    hl = [(.1 + i * .02, .62) for i in range(16)]
    scrib = [(.11 + i * .011, .615 + .02 * math.sin(i / 1.3)) for i in range(26)]
    return [stroke("b1", "Laptop", "#ececec", box), stroke("b2", "Laptop", "#ececec", wave, w=2.4),
            stroke("b3", "Laptop", "#ececec", arrow), stroke("b4", "Laptop", "#ececec", head),
            stroke("b5", "Sam's phone", "#ff7a45", ring, w=3.4), stroke("b6", "Pixel 8", "#4ade80", peak, w=3.2),
            stroke("b7", "Laptop", "#ffd34d", hl, "marker", 4), stroke("b8", "Laptop", "#ececec", scrib, w=2.2)]

class Phone:
    """The sample phone and the service in front of it. Its notes go through orbitd's own code, into the sample home."""
    replan, phones = None, {}  # what orbitd's Hub.notes_op looks at besides broadcast

    def __init__(self, home, emit, still=False):
        self.home, self.emit, self.still = home, emit, still  # still: the same numbers every poll (recordings)
        self.polls, self.thumbs, self.backup = 0, {}, False
        self.log = battery_log(time.time())
        live = self.log[-1][1]
        self.info = {"battery": live, "charging": True, "net": "LTE", "signal": 3, "wifi": True}
        self.stats = {"ok": True, "battery": live, "charging": True, "health": "Good", "temp": 33.4, "watts": 18.2,
                      "cycles": 312, "storage_total": STORAGE["total"], "storage_free": STORAGE["free"],
                      "ram_total": 8_000_000_000, "ram_free": 2_900_000_000, "wifi": True, "rssi": -54, "ringer": "normal",
                      "dnd": False, "torch": False, "has_torch": True, "vol": 60, "full_in": 4200, "saver": False,
                      "ssid": "Home-5G", "volumes": {"media": 60, "ring": 80, "notification": 70, "alarm": 90, "call": 50}}
        self.storage = dict(STORAGE)
        vids, dls = cleanup_lists()
        self.clean = {"backed_up": {"count": 1830, "bytes": 6_200_000_000}, "videos": vids, "downloads": dls}
        self.clips = [{"text": text, "from": side, "time": int(AT - mins * 60)} for text, side, mins in CLIPS]
        self.notifs = {n["key"]: dict(n) for n in NOTIFS}
        self.threads = [(who, num, list(msgs)) for who, num, msgs in THREADS]
        cover = os.path.join(home, "cover.png")
        picture(5, 300, 300).write_to_png(cover)
        self.media = {"title": "Half Past Ten", "artist": "The Sample Band", "album": "Made Up", "playing": True,
                      "pos": 13000, "dur": 201000, "at": time.time(), "app": "Music", "art": cover, "vol": 60, "seek": True}
        orbitd.NOTES = os.path.join(home, "notes.json")
        orbitd.NOTE_IMAGES = notepad.IMAGES = os.path.join(home, "note-images")
        self.sample_notes()
        os.makedirs(orbit.DOWNLOADS, exist_ok=True)  # things received before: a photo, a timetable, a recipe
        for name, mins, write in ((PHOTOS[30]["name"], 2900, lambda p: save(picture(1030, 2400, 1800), p)),
                                  ("Bus timetable.pdf", 95, self.paper), ("lentil-soup-recipe.txt", 2, self.paper)):
            path = os.path.join(orbit.DOWNLOADS, name)
            write(path)
            os.utime(path, (AT - mins * 60, AT - mins * 60))

    def sample_notes(self):
        pic = os.path.join(self.home, "walk.png")
        picture(11, 1400, 1000).write_to_png(pic)
        sha = orbitd.store_note_image(pic)["sha"]  # as orbitd keeps a picture the window picked
        at = datetime.datetime.fromtimestamp(AT)
        tomorrow9 = (at + datetime.timedelta(days=1)).replace(hour=9, minute=0).timestamp()
        raw = [{"id": "a1a1a1a1a1a1", "title": "Shopping", "time": AT - 25 * 60, "pinned": True,
                "text": "For the weekend. Check the **market** first, it's cheaper.",
                "items": [{"text": "Rice, 5 kg", "done": True}, {"text": "Milk", "done": True}, {"text": "Eggs", "done": False},
                          {"text": "Tomatoes", "done": False}, {"text": "Bread", "done": False}]},
               {"id": "b2b2b2b2b2b2", "title": "Call the plumber", "time": AT - 3 * 3600, "remind": tomorrow9,
                "text": "About the leaking kitchen tap.\n- ask about the _second_ visit\n- mention the bathroom window latch"},
               {"id": "c3c3c3c3c3c3", "title": "Hill walk on Sunday", "time": AT - 26 * 3600, "images": [sha],
                "text": "# The ridge path\n- start at the car park by the lake\n- bring water and **sun cream**\n- back before 5"},
               {"id": "d4d4d4d4d4d4", "title": "Gift ideas", "time": AT - 2 * 86400,
                "text": "- a plant for the new flat\n- board game for the cousins\n- warm socks, the _good_ ones"},
               {"id": "e5e5e5e5e5e5", "title": "", "time": AT - 6 * 86400, "done": True,
                "text": "Pay the electricity bill\nbefore the 25th"}]
        orbitd.write_json(orbitd.NOTES, [orbitd.clean_note(n, int(AT)) for n in raw])

    @staticmethod
    def paper(path):
        with open(path, "w") as f:
            f.write("A made-up file from the Orbit Link preview.\n")

    async def broadcast(self, ev):  # orbitd's Hub.notes_op tells the windows through this
        self.emit(ev)

    def snapshot(self):
        """What orbitd sends a window that connects."""
        return {"t": "snapshot", "online": True, "name": "Pixel 8", "ip": "192.168.1.20", "info": self.info,
                "notifs": list(self.notifs.values()), "media": dict(self.media), "awake": False, "clips": self.clips,
                "notes": orbitd.read_json(orbitd.NOTES, []), "cur": PID,
                "phones": [{"id": PID, "name": "Pixel 8", "battery": self.info["battery"]}]}

    def land(self, name, write):
        """A file from the phone: it lands in Downloads/Orbit a moment later, and the window hears of it."""
        def go():
            path = os.path.join(orbit.DOWNLOADS, name)
            write(path)
            self.emit({"t": "received", "path": path, "name": name})
            return False
        GLib.timeout_add(400, go)
        return {"ok": True}

    def free(self, m):
        """cleanup_free: the phone shows its delete dialog; a moment later the person said yes, and the numbers shrink."""
        c, ids = self.clean, set(m.get("ids") or [])
        if m.get("what") == "backed_up":
            n, gone = c["backed_up"]["count"], {"photos": c["backed_up"]["bytes"]}
        else:
            hit = {k: [f for f in c[k] if f["id"] in ids] for k in ("videos", "downloads")}
            n, gone = sum(map(len, hit.values())), {k: sum(f["size"] for f in v) for k, v in hit.items()}
        if not n:
            return {"ok": True, "asked": False, "count": 0, "msg": "Nothing there to remove any more"}

        def yes():
            if m.get("what") == "backed_up":
                c["backed_up"] = {"count": 0, "bytes": 0}
            for k in ("videos", "downloads"):
                c[k] = [f for f in c[k] if f["id"] not in ids]
            for k, b in gone.items():
                self.storage[k] = max(0, self.storage[k] - b)
                self.storage["free"] += b
                self.stats["storage_free"] += b
            return False
        GLib.timeout_add(2500, yes)
        return {"ok": True, "asked": True, "count": n, "msg": "Confirm on the phone"}

    def thumb(self, p):
        if p["id"] not in self.thumbs:
            k = 240 / max(p["w"], p["h"])
            self.thumbs[p["id"]] = base64.b64encode(jpeg(picture(p["id"], round(p["w"] * k), round(p["h"] * k),
                                                                 p["shot"]))).decode()
        return self.thumbs[p["id"]]

    def answer(self, m):
        t = m.get("t")
        if t == "phone_stats":
            self.polls += not self.still
            rx, tx = rates(self.polls)
            return {**self.stats, "volumes": dict(self.stats["volumes"]), "rx": rx, "tx": tx}
        if t == "battery_log":
            return {"ok": True, "log": self.log}
        if t == "storage_detail":
            return {"ok": True, **self.storage}
        if t == "cleanup":
            c = self.clean
            return {"ok": True, "backed_up": dict(c["backed_up"]), "videos": list(c["videos"]),
                    "downloads": list(c["downloads"]), "msg": ""}
        if t == "cleanup_free":
            return self.free(m)
        if t == "storage_settings":
            return {"ok": True, "msg": "Storage settings are open on the phone"}
        if t == "board":
            return {"ok": True, "strokes": sample_board()}
        if t in ("board_ink", "board_erase", "board_clear", "board_undo"):
            return {"ok": True}
        if t == "pickup":
            now = int(time.time() * 1000)
            return {"ok": True, "msg": "", "items": [
                {"kind": "web", "title": "Repotting a monstera, step by step", "app": "Chrome", "sub": "example.com",
                 "url": "https://example.com/repotting", "time": now - 4 * 60000},
                {"kind": "video", "title": "Lisbon in 4K: a slow walking tour", "app": "YouTube", "sub": "at 12:41",
                 "url": "https://www.youtube.com/results?search_query=Lisbon+walking+tour", "time": now - 25 * 60000},
                {"kind": "map", "title": "Route to Central Station", "app": "Maps", "sub": "18 min by car",
                 "url": "https://www.google.com/maps/dir/?api=1&destination=Central+Station", "time": now - 70 * 60000}]}
        if t == "net_panel":
            return {"ok": True, "msg": "Network settings are open on the phone"}
        if t == "saver":
            self.stats["saver"] = bool(m.get("on"))
            return {"ok": True, "on": self.stats["saver"]}
        if t == "wifi_scan":
            return {"ok": True, "nets": [{"ssid": s, "level": lv, "secure": sec, "now": s == self.stats["ssid"]}
                                         for s, lv, sec in NETS]}
        if t == "wifi_pick":
            ssid = str(m.get("ssid", ""))
            level = next((lv for s, lv, _sec in NETS if s == ssid), None)
            if level is None:
                return {"ok": False, "msg": "That network is out of reach"}
            GLib.timeout_add(2000, lambda: self.stats.update(ssid=ssid, rssi=RSSI[level]) or False)  # the person tapped it
            return {"ok": True, "msg": f"Tap {ssid} on the phone"}
        if t in ("ringer", "dnd", "torch"):
            self.stats[t] = m.get("mode", m.get("on"))
        if t in ("media_vol", "stream_vol"):
            stream = m.get("stream", "media")
            self.stats["volumes"][stream] = m.get("v", 0)
            if stream == "media":
                self.stats["vol"] = m.get("v", 0)
        if t == "clip_set":
            text = str(m.get("text", ""))[:5000]
            self.clips = ([{"text": text, "from": "laptop", "time": int(time.time())}]
                          + [c for c in self.clips if c["text"] != text])[:12]
        if t in ("clip_forget", "clip_clear"):
            self.clips = [c for c in self.clips if t == "clip_forget" and c["text"] != m.get("text")]
        if t in ("clip_set", "clip_forget", "clip_clear"):
            self.emit({"t": "clips", "clips": self.clips})
        if t == "timer":
            return {"ok": True, "exact": True, "msg": "Timer set on the phone"}
        if t == "alarm":
            return {"ok": True, "exact": True, "msg": f"Alarm set on the phone for {m.get('hour')}:{m.get('minute', 0):02d}"}
        if t == "gallery":
            pool = [p for p in PHOTOS if not m.get("album") or p["album"] == m["album"]]
            start = m.get("offset", 0)
            return {"ok": True, "photos": [{"id": p["id"], "name": p["name"], "time": p["time"], "thumb": self.thumb(p)}
                                           for p in pool[start:start + min(m.get("n", 24), 24)]]}
        if t == "albums":
            return {"ok": True, "albums": [{"id": a, "name": name, "count": sum(p["album"] == a for p in PHOTOS),
                                            "cover": self.thumb(next(p for p in PHOTOS if p["album"] == a))}
                                           for a, name in ALBUMS.items()]}
        if t == "photo":
            p = next((p for p in PHOTOS if p["id"] == m.get("photo")), None)
            if not p:
                return {"ok": False, "msg": "That photo isn't on the phone any more"}
            return self.land(p["name"], lambda path: save(picture(p["id"], p["w"], p["h"], p["shot"]), path))
        if t == "backup":
            self.backup = m.get("on", self.backup)
            return {"ok": True, "on": self.backup, "note": "Last backup today 09:12 · 3 new photos wait for Wi-Fi" if self.backup else ""}
        if t in ("notes", "note_save", "note_delete"):
            return asyncio.run(orbitd.Hub.notes_op(self, m, False))
        if t == "note_image":
            return orbitd.read_note_image(m.get("sha"))
        if t == "note_image_put":
            return orbitd.store_note_image(str(m.get("path", "")))
        if t == "stats":  # the laptop: its screen and wallpaper, for the second-screen card
            return {"ok": True, "wall_path": os.path.join(self.home, "desk.png"),
                    "monitors": [{"name": "eDP-1", "enabled": True, "internal": True, "mode": "1920x1080@60"}]}
        if t == "sms_threads":
            return {"ok": True, "threads": [{"thread": i, "name": who, "address": num, "snippet": msgs[-1][2],
                                             "date": ago(msgs[-1][0]), "out": msgs[-1][1],
                                             "unread": not msgs[-1][1] and msgs[-1][0] < 60}
                                            for i, (who, num, msgs) in enumerate(self.threads)]}
        if t == "sms_thread" and 0 <= m.get("thread", -1) < len(self.threads):
            return {"ok": True, "messages": [{"body": text, "date": ago(mins), "out": out}
                                             for mins, out, text in self.threads[m["thread"]][2]]}
        if t == "sms_send":
            for _who, num, msgs in self.threads:
                if num == m.get("address"):
                    msgs.append(((AT - time.time()) / 60, True, str(m.get("text", ""))))
        if t == "calls":
            return {"ok": True, "calls": [{"name": who, "number": num, "type": kind, "time": int(AT - mins * 60), "secs": secs}
                                          for who, num, kind, mins, secs in CALLS]}
        if t == "contact_photos":
            return {"ok": True, "photos": {}}
        if t == "files":
            path = str(m.get("path", "")).strip("/")
            if path in ("DCIM/Camera", "Pictures/Screenshots"):
                files = [{"name": p["name"], "dir": False, "size": 900_000 + p["id"] * 7919 % 2_600_000,
                          "date": p["time"] * 1000} for p in PHOTOS if p["shot"] == (path != "DCIM/Camera")]
            else:
                files = [{"name": n, "dir": d, "size": size, "date": ago(mins)} for n, d, size, mins in FILES.get(path, [])]
            return {"ok": True, "path": path, "files": files}
        if t == "pull":
            name = os.path.basename(str(m.get("path", ""))) or "file"
            pic = name.lower().endswith((".jpg", ".png"))
            return self.land(name, lambda path: save(picture(len(name), 2400, 1800), path) if pic else self.paper(path))
        if t in ("media_ctl", "media_seek"):
            md, now = self.media, time.time()
            if md["playing"]:
                md["pos"] = min(md["dur"], md["pos"] + int((now - md["at"]) * 1000))
            md["at"] = now
            if t == "media_seek":
                md["pos"] = int(m.get("ms", 0))
            elif m.get("a") == "PlayPause":
                md["playing"] = not md["playing"]
            else:  # Next, Previous: the one song starts again
                md["pos"] = 0
            self.emit({"t": "media", "media": dict(md)})
        if t == "notif_dismiss":
            self.notifs.pop(m.get("key"), None)
            self.emit({"t": "notif_gone", "key": m.get("key")})
        return {"ok": True}


def music(win, still):
    """Made-up words for the made-up song, and sound bars moving as if it played."""
    import player
    player.lookup = lambda *a: {"synced": [(i * 4000, w) for i, w in enumerate(WORDS)], "plain": "", "instrumental": False}
    win.settings["lyrics"] = True
    if still:
        win.media_now = lambda md: 13000  # still frames: the fourth line is being sung
    t = [0.0]

    def bars():
        t[0] += 0.05
        if getattr(win, "player", None) and (win.ph.get("media") or {}).get("playing"):
            win.player.feed([int(255 * max(0.05, min(1, (0.85 - i / 40) * (0.6 + 0.4 * math.sin(t[0] * 3 + i * 0.5)))))
                             for i in range(32)])
        return True
    GLib.timeout_add(40, bars)
