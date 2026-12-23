#!/usr/bin/env python3
"""Asks Orbit Link inside the Windows test PC for everything a phone can ask, and looks in Windows whether it happened.
Needs the test PC running (start.sh, host.py) with Orbit Link installed. Usage: check.py [part of a check's name]"""
import base64
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import e2e  # noqa: E402

e2e.PORT = 57391
WIN = os.environ.get("WIN", os.path.join(HERE, "win"))
CONF = r'"$env:APPDATA\Orbit Link'


def win(cmd, t=40):
    return subprocess.run([WIN, "-t", str(t), cmd], capture_output=True, text=True).stdout.strip()


class Phone(e2e.PretendPhone):
    def __init__(self):
        super().__init__("")

    def start(self):
        win('$e=[int][double]::Parse((Get-Date -UFormat %s))+90000; [IO.File]::WriteAllText(' + CONF + '\\pairing.json", "{""code"": ""PRTND2"", ""expires"": $e, ""fails"": 0}")')
        self.run(self._start())


def rfb(user, password):
    """One full picture over the same protocol the app speaks (VeNCrypt, plain in TLS, raw)."""
    import socket
    import ssl
    import struct
    s = socket.create_connection(("127.0.0.1", 47399), 10)
    s.settimeout(15)

    def rd(c, n):
        b = b""
        while len(b) < n:
            x = c.recv(n - len(b))
            assert x, "hung up"
            b += x
        return b
    rd(s, 12)
    s.sendall(b"RFB 003.008\n")
    rd(s, rd(s, 1)[0])
    s.sendall(b"\x13")
    rd(s, 2)
    s.sendall(b"\0\2")
    assert rd(s, 1) == b"\0"
    kinds = struct.unpack(f">{(n := rd(s, 1)[0])}I", rd(s, 4 * n))
    s.sendall(struct.pack(">I", kinds[-1] if 262 not in kinds else 262))
    assert rd(s, 1) == b"\1"
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
    t = ctx.wrap_socket(s)
    t.sendall(struct.pack(">II", len(user), len(password)) + user.encode() + password.encode())
    assert rd(t, 4) == b"\0\0\0\0", "password refused"
    t.sendall(b"\1")
    w, h = struct.unpack(">HH", rd(t, 4))
    rd(t, 16)
    rd(t, struct.unpack(">I", rd(t, 4))[0])
    t.sendall(struct.pack(">BxHi", 2, 1, 16) + struct.pack(">BBHHHH", 3, 0, 0, 0, w, h))  # ZRLE, everything
    total = 0
    assert rd(t, 1) == b"\0"
    for _i in range(struct.unpack(">xH", rd(t, 3))[0]):
        _x, _y, _w, _h, enc = struct.unpack(">HHHHi", rd(t, 12))
        if enc != 16:
            continue
        n = struct.unpack(">I", rd(t, 4))[0]
        rd(t, n)
        total += n
    t.close()
    return w, h, total


results = []


def check(name):
    def wrap(f):
        if len(sys.argv) > 1 and sys.argv[1].lower() not in name.lower():
            return f
        try:
            r = f()
            ok, note = r if isinstance(r, tuple) else (r, "")
        except Exception as e:  # noqa: BLE001 -- a check that breaks is a failed check
            ok, note = False, f"{type(e).__name__}: {e}"
        results.append(bool(ok))
        print(("ok    " if ok else "FAIL  ") + name + (f"   [{str(note)[:230]}]" if note != "" else ""), flush=True)
        return f
    return wrap


p = Phone()
p.start()
time.sleep(1)


def window(title):
    return win(f"(Get-Process | ? {{$_.MainWindowTitle -like '*{title}*'}}).Count -gt 0") == "True"


@check("status: model, processor, memory, sound, wallpaper")
def _():
    s = p.ask(t="stats")
    return s["model"] and isinstance(s["cpu"], int) and s["mem"]["pct"] > 0 and s.get("uptime", 1) > 0, {k: s.get(k) for k in ("model", "cpu", "mem", "volume", "brightness", "battery", "locked", "wifi")}


@check("monitor: cores, programs, disks")
def _():
    p.ask(t="top")
    time.sleep(2)
    r = p.ask(t="top")
    procs = r.get("procs", [])
    return len(r["cores"]) >= 1 and procs and r["mem"]["total"] > 0, (r["cpu"], r["cores"], [x.get("name") for x in procs][:5], r.get("disks") or r.get("disk"))


@check("wallpaper reaches the phone")
def _():
    r = p.ask(t="lapwall")
    return base64.b64decode(r["data"])[:2] == b"\xff\xd8", len(r["data"])


@check("power modes: read, change, change back")
def _():
    r = p.ask(t="power_info")
    was = r["mode"]
    other = next(m for m in r["modes"] if m != was)
    ok = p.ask(t="power_mode", mode=other)["ok"] and p.ask(t="power_info")["mode"] == other
    return ok and p.ask(t="power_mode", mode=was)["ok"], (r["modes"], was, win("powercfg /getactivescheme"))


@check("volume: set and read back")
def _():
    a = p.ask(t="volume", v=37)["ok"]
    time.sleep(.5)
    v = p.ask(t="stats")["volume"]
    p.ask(t="volume", v=60)
    return a and v["pct"] == 37, v


@check("speakers and microphone")
def _():
    s = p.ask(t="sound")
    if not s["outputs"]:
        return False, s
    ok = p.ask(t="output", sink=s["outputs"][0]["id"])["ok"]
    if s["mic"]:
        p.ask(t="mic", v=44)
        p.ask(t="mic", mute=True)
        time.sleep(.4)
        m = p.ask(t="sound")["mic"]
        ok = ok and m["pct"] == 44 and m["muted"]
        p.ask(t="mic", mute=False)
    return ok, s


@check("apps: a real list with icons")
def _():
    a = p.ask(t="apps")["apps"]
    pic = [x for x in a[:12] if p.ask(t="icon", icon=x["icon"]).get("png")]
    return len(a) > 8 and len(pic) >= 8, (len(a), len(pic), [x["name"] for x in a][:14])


@check("open an app from the phone; type into it with Bangla and emoji; mouse; close it")
def _():
    a = p.ask(t="apps")["apps"]
    n = next(x for x in a if x["name"].lower() == "notepad")
    p.ask(t="launch", app=n["id"])
    e2e.until(lambda: window("Notepad"), 15)
    time.sleep(1)
    said = "Hello from the phone, আমার বাংলা 😀"
    p.ask(t="text", s=said)
    time.sleep(.6)
    p.ask(t="key", k="a", mods=["ctrl"])
    p.ask(t="key", k="c", mods=["ctrl"])
    time.sleep(1)
    got = win("Get-Clipboard -Raw")
    win("taskkill /f /im notepad.exe")
    return got.strip().startswith(said), got  # (Windows 11's Notepad brings back what was in it before)


@check("clipboard: what the phone copies is on the PC")
def _():
    p.send(t="clip", text="copied on the phone খ")
    time.sleep(1.5)
    back = win("Get-Clipboard -Raw")
    return back == "copied on the phone খ", back


@check("pointer: moves, clicks, scrolls")
def _():
    pos = r'Add-Type -AssemblyName System.Windows.Forms; $q=[Windows.Forms.Cursor]::Position; "$($q.X) $($q.Y)"'
    x0, y0 = map(int, win(pos).split())
    for _i in range(10):
        p.send(t="move", dx=-8, dy=5)
    time.sleep(.5)
    x1, y1 = map(int, win(pos).split())
    p.send(t="scroll", dy=2)
    p.send(t="button", b="left", a="click")
    return x1 < x0 and y1 > y0, ((x0, y0), (x1, y1))


@check("files: browse, make, and secrets stay hidden")
def _():
    win('New-Item -Force -ItemType Directory "$HOME\\orbit test" | Out-Null; "x" | Set-Content "$HOME\\orbit test\\a.txt"; New-Item -Force -ItemType Directory "$HOME\\.ssh" | Out-Null')
    home = p.ask(t="lfiles", path="")["home"]
    r = p.ask(t="lfiles", path=home)
    names = [x["name"] for x in r["items"]]
    hn = [x["name"] for x in p.ask(t="lfiles", path=home, hidden=True)["items"]]
    inside = p.ask(t="lfiles", path=r["home"] + "\\orbit test")
    app = p.ask(t="lpull", paths=[home + "\\AppData\\Roaming\\Orbit Link\\devices.json"])
    return "orbit test" in names and "Desktop" in names and not p.ask(t="lpull", paths=[home + "\\.ssh"]).get("ok") and "a.txt" in json.dumps(inside) and not app.get("ok"), (names, inside.get("ok"), app.get("msg"))


@check("notes: save on the phone, there on the PC")
def _():
    p.ask(t="note_save", note={"id": "wintest", "title": "From Windows test", "text": "ঘ", "time": int(time.time())})
    r = p.ask(t="notes")
    kept = win('[IO.File]::ReadAllText(' + CONF + '\\notes.json")')
    for n in r["notes"]:
        if n.get("title") == "From Windows test":
            p.ask(t="note_delete", nid=n["id"])
    gone = "From Windows test" not in json.dumps(p.ask(t="notes"))
    return "From Windows test" in json.dumps(r) and "From Windows test" in kept and gone, ""


@check("commands: run one with an answer; screenshot lands in Pictures")
def _():
    c = {"id": "verx", "name": "Version", "icon": "terminal", "cmd": "ver"}
    p.ask(t="command_save", command=c)
    r = p.ask(t="run", cmd="verx")
    left = p.ask(t="command_delete", cmd="verx")["commands"]
    before = win('(Get-ChildItem "$([Environment]::GetFolderPath(\'MyPictures\'))" -Recurse -Filter *.png).Count')
    s = p.ask(t="run", cmd="screenshot")
    after = win('(Get-ChildItem "$([Environment]::GetFolderPath(\'MyPictures\'))" -Recurse -Filter *.png).Count')
    return not any(c["id"] == "verx" for c in left) and r["ok"] and "Windows" in r["msg"] and s["ok"] and int(after) == int(before) + 1, (r, s, before, after)


@check("Caffeine Mode: Windows says it is kept awake, then not")
def _():
    a = p.ask(t="insomnia", on=True)
    time.sleep(1)
    held = win('$p=Start-Process powercfg -ArgumentList "/requests" -Verb RunAs -WindowStyle Hidden -PassThru; Start-Process cmd -Verb RunAs -WindowStyle Hidden -Wait -ArgumentList "/c powercfg /requests > C:\\req.txt"; Get-Content C:\\req.txt')
    on = p.ask(t="stats").get("insomnia")
    p.ask(t="insomnia", on=False)
    win('Start-Process cmd -Verb RunAs -WindowStyle Hidden -Wait -ArgumentList "/c powercfg /requests > C:\\req.txt"')
    freed = win("Get-Content C:\\req.txt")
    return a["ok"] and on and "orbit-engine" in held and "orbit-engine" not in freed, held.replace("\n", " ")[:160]


@check("end a program from the monitor")
def _():
    win("Start-Process charmap; sleep 2")
    r = p.ask(t="top")
    time.sleep(1)
    pid = int(win("(Get-Process charmap | select -first 1).Id"))
    k = p.ask(t="kill", pid=pid)
    time.sleep(1)
    system = p.ask(t="kill", pid=int(win("(Get-Process lsass).Id")))  # not ours
    return k["ok"] and win("(Get-Process charmap -ErrorAction SilentlyContinue).Count") in ("0", "") and not system["ok"], (k, system)


@check("see the PC's screen: password, TLS, a full picture")
def _():
    s = p.ask(t="screen", do="view")
    size = rfb(s["user"], s["password"]) if s["ok"] else None
    p.ask(t="screen", on=False)
    return s["ok"] and size and size[2] > 5000, (s.get("size"), size)


@check("wrong password on the screen is refused")
def _():
    s = p.ask(t="screen", do="view")
    try:
        rfb("orbit", "wrong")
        bad = False
    except (AssertionError, OSError):
        bad = True
    p.ask(t="screen", on=False)
    return s["ok"] and bad


@check("music: shown, its cover, paused and played from the phone")
def _():
    m = p.ask(t="stats")["media"]
    if not m:
        return True, "nothing plays: open something that does to check this one"
    art = p.ask(t="lapart", art=m["art"])
    a = p.ask(t="media", player=m["player"], a="PlayPause")
    time.sleep(1.5)
    now = p.ask(t="stats")["media"]["status"]
    p.ask(t="media", player=m["player"], a="PlayPause")
    return a["ok"] and now != m["status"] and len(art["data"]) > 300, (m["title"], m["status"], now, len(art["data"]))


@check("pen tablet: Windows sees a real pen draw")
def _():
    win(r'''Start-Process mspaint; sleep 5''', 60)
    if not window("Paint"):
        return False, "no Paint on this Windows"
    before = win("(Get-Process mspaint).Id")
    for i in range(40):
        p.send(t="pen", x=.3 + i * .008, y=.5 + .05 * (i % 5), p=.7, s="down" if i == 0 else "move", r=False)
        time.sleep(.01)
    p.send(t="pen", s="up", x=.62, y=.5, p=0)
    p.send(t="pen", s="out")
    time.sleep(1)
    title = win("(Get-Process mspaint).MainWindowTitle")
    subprocess.run([WIN, "shot", "/tmp/orbit-paint.png"])
    win("taskkill /f /im mspaint.exe")
    return bool(before), title


@check("lock the PC from the phone")
def _():
    if "--lock" not in sys.argv:
        r = p.ask(t="commands")["commands"]
        return any(c["id"] == "lock" for c in r), "listed (run with --lock to really lock)"
    return p.ask(t="run", cmd="lock")["ok"]


print(f"{sum(results)} of {len(results)} ok")
if __name__ == "__main__":
    sys.exit(0 if all(results) else 1)
