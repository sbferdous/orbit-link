"""Orbit Link's service on Windows: stands in for everything in orbitd.py that is Linux's own.

orbitd calls take_over() at the start and stays the same program on both systems: links, pairing, files, notes, the
board, everything the phone sends. What Windows itself does (sound, music, brightness, pen, screen, tray, notifications)
goes to orbit-engine.exe (engine/, Rust), one JSON line each way; processes, memory and disks come from psutil."""
import asyncio
import base64
import ctypes
import hashlib
import io
import json
import os
import re
import secrets
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
ENGINE = os.environ.get("ORBIT_ENGINE") or os.path.join(os.path.dirname(HERE), "bin", "orbit-engine.exe")
HIDDEN = 0x08000000  # CREATE_NO_WINDOW: no console flashes up
MODES = ("on", "view")


# ---------------- pure helpers (covered by --selftest) ----------------
def near(netsh, ssid):
    """`netsh wlan show networks`: "SSID 3 : My phone" lines (the word SSID stays English in every language)."""
    return bool(ssid) and ssid in [m.strip() for m in re.findall(r"^SSID \d+\s*: ?(.*)$", netsh, re.M)]


def shell_line(cmd):
    """What a saved command means here: "orbit:lock" is ours, the rest is cmd.exe's."""
    return ("orbit", cmd[6:]) if cmd.startswith("orbit:") else ("cmd", cmd)


def selftest():
    out = "Interface name : Wi-Fi\nThere are 2 networks currently visible.\n\nSSID 1 : Home-5G\n    Network type\n\nSSID 2 : Pixel 8\n"
    assert near(out, "Pixel 8") and not near(out, "Pixel") and not near(out, "")
    assert shell_line("orbit:lock") == ("orbit", "lock") and shell_line("dir") == ("cmd", "dir")
    print("winhost selftest ok")


# ---------------- the engine ----------------
class Engine:
    """orbit-engine.exe, started on first use and again if it ever dies."""

    def __init__(self):
        self.jobs = set()
        self.p, self.n, self.waiting, self.lock, self.on_event = None, 0, {}, None, None

    async def up(self):
        self.lock = self.lock or asyncio.Lock()
        async with self.lock:
            if self.p and self.p.returncode is None:
                return
            self.p = await asyncio.create_subprocess_exec(ENGINE, *(["--tray"] if self.on_event else []), stdin=subprocess.PIPE,
                                                          stdout=subprocess.PIPE, creationflags=HIDDEN, limit=32 << 20)
            self.reader = asyncio.create_task(self.read(self.p))

    async def read(self, p):
        while line := await p.stdout.readline():
            try:
                m = json.loads(line)
            except ValueError:
                continue
            if "id" in m:
                f = self.waiting.pop(m["id"], None)
                if f and not f.done():
                    f.set_result(m)
            elif self.on_event:
                self.on_event(m)
        for f in self.waiting.values():
            if not f.done():
                f.set_result({"ok": False, "msg": "Orbit Link's Windows engine stopped"})
        self.waiting.clear()

    async def ask(self, do, timeout=15, **kw):
        try:
            await self.up()
            self.n += 1
            n, f = self.n, asyncio.get_running_loop().create_future()
            self.waiting[n] = f
            self.p.stdin.write((json.dumps({"id": n, "do": do, **kw}) + "\n").encode())
            return await asyncio.wait_for(f, timeout)
        except asyncio.TimeoutError:
            self.waiting.pop(n, None)
            return {"ok": False, "msg": "Windows took too long"}
        except (OSError, ConnectionError) as e:
            return {"ok": False, "msg": f"Orbit Link's Windows engine didn't start: {e}"}

    def tell(self, do, **kw):
        """No answer wanted (mouse, pen): in order, and never waits."""
        if self.p and self.p.returncode is None:
            self.p.stdin.write((json.dumps({"do": do, **kw}) + "\n").encode())
        else:
            t = asyncio.ensure_future(self.ask(do, **kw))
            self.jobs.add(t)  # asyncio remembers it only weakly
            t.add_done_callback(self.jobs.discard)


engine = Engine()


def known_folder(guid, usual):
    class GUID(ctypes.Structure):
        _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16), ("d", ctypes.c_ubyte * 8)]
    g, p = GUID(), ctypes.c_wchar_p()
    ctypes.windll.ole32.CLSIDFromString(guid, ctypes.byref(g))
    if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(p)) == 0 and p.value:
        return p.value
    return os.path.expanduser(usual)


def take_over(o):
    """Put the Windows versions in orbitd's place. `o` is the orbitd module."""
    import psutil

    COMMANDS = [
        {"id": "lock", "name": "Lock screen", "icon": "lock", "cmd": "orbit:lock"},
        {"id": "sleep", "name": "Sleep", "icon": "bedtime", "cmd": "orbit:sleep", "confirm": True},
        {"id": "mute", "name": "Mute / unmute", "icon": "volume_off", "cmd": "orbit:mute"},
        {"id": "screenshot", "name": "Screenshot", "icon": "screenshot", "cmd": "orbit:screenshot"},
        {"id": "reboot", "name": "Restart", "icon": "restart_alt", "cmd": "shutdown /r /t 3", "confirm": True},
        {"id": "poweroff", "name": "Shut down", "icon": "power_settings_new", "cmd": "shutdown /s /t 3", "confirm": True},
    ]

    async def exe(*argv, timeout=10):
        try:
            p = await asyncio.create_subprocess_exec(*argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=HIDDEN)
        except OSError:
            return False, f"{argv[0]} isn't installed"
        try:
            out, _ = await asyncio.wait_for(p.communicate(), timeout)
        except asyncio.TimeoutError:
            await o.stop(p)
            return False, "timed out"
        return p.returncode == 0, out.decode("utf-8", "replace").strip()

    async def sh(cmd, timeout=10):
        p = await asyncio.create_subprocess_shell(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=HIDDEN,
                                                  cwd=os.path.expanduser("~"))
        try:
            out, _ = await asyncio.wait_for(p.communicate(), timeout)
        except asyncio.TimeoutError:
            await o.stop(p)
            return False, "timed out"
        return p.returncode == 0, out.decode(errors="replace").strip()

    async def notify(title, body="", icon=""):
        await engine.ask("toast", title=title, body=body)

    async def put_clipboard(text):
        await engine.ask("clip", text=text)

    class Pen:
        def __init__(self, aspect=16 / 9):
            self.idle, self.near = None, False

        def write(self, m):
            engine.tell("pen", **{k: m[k] for k in ("x", "y", "p", "s", "r", "b") if k in m})
            self.near = m.get("s") != "out"
            if self.idle:  # a phone that drops off mid-stroke must not leave the pen pressed down
                self.idle.cancel()
            self.idle = asyncio.get_running_loop().call_later(1, self.write, {"s": "out"}) if self.near else None

    class Input:
        part = [0.0, 0.0]  # slow moves are fractions of a pixel: carried over, not lost

        def move(self, dx, dy):
            x, y = self.part[0] + dx, self.part[1] + dy
            self.part = [x - int(x), y - int(y)]
            if int(x) or int(y):
                engine.tell("move", dx=int(x), dy=int(y))

        def scroll(self, dy, dx=0):
            engine.tell("scroll", dx=int(dx), dy=int(dy))

        def button(self, b, action):
            engine.tell("button", b=b, a=action)

        def key(self, name, mods=()):
            engine.tell("key", k=name, mods=list(mods))
            return True

        async def text(self, s):  # Windows types any script by itself: Bangla too
            return (await engine.ask("text", s=s))["ok"]

    class Laptop(o.Laptop):
        app_cache, app_at, players = [], 0, {}
        shown = None  # {"mode", "name", "user", "password", "size"} while the phone shows a screen of this PC

        def cpu(self):
            return round(psutil.cpu_percent(None))

        @staticmethod
        def cpu_ticks():
            t = psutil.cpu_times()
            return t.idle, t.user + t.system + t.idle  # (Windows counts interrupts inside system)

        @staticmethod
        def memory():
            m = psutil.virtual_memory()
            return {"used_gb": round((m.total - m.available) / 2 ** 30, 1), "total_gb": round(m.total / 2 ** 30, 1), "pct": round(m.percent)}

        @staticmethod
        def battery():
            b = psutil.sensors_battery()
            if not b:
                return None
            return {"pct": round(b.percent), "status": "Discharging" if not b.power_plugged else "Full" if b.percent >= 99 else "Charging"}

        @staticmethod
        def uptime():
            return int(time.time() - psutil.boot_time())

        async def locked(self):
            return bool((await engine.ask("locked")).get("locked"))

        async def volume(self, what=""):
            return (await engine.ask("sound")).get("volume") or {"pct": None, "muted": False}

        async def sound(self):
            r = await engine.ask("sound")
            return {"mic": r.get("mic"), "outputs": [{k: x[k] for k in ("id", "name", "on")} for x in r.get("outputs", [])]}

        async def set_volume(self, v):
            return (await engine.ask("set_volume", v=v))["ok"]

        async def set_mic(self, v=None, mute=None):
            return (await (engine.ask("mute", mic=True, on=mute) if mute is not None else engine.ask("set_mic", v=v)))["ok"]

        async def set_output(self, sink):
            return (await engine.ask("output", sink=sink))["ok"]

        async def brightness(self):  # asking an outside monitor takes a while: not every two seconds
            if time.monotonic() - getattr(self, "bright_at", -99) > 10:
                self.bright_at, self.bright = time.monotonic(), (await engine.ask("brightness")).get("pct")
            return self.bright

        async def set_brightness(self, v):
            self.bright, self.bright_at = v, time.monotonic()
            return (await engine.ask("set_brightness", v=v))["ok"]

        async def monitors(self):
            return (await engine.ask("monitors")).get("monitors", [])

        async def set_monitor(self, name, on):
            return False, "Turn screens on and off in Windows' display settings"

        async def media(self):
            m = (await engine.ask("media")).get("media")
            if not m:
                return None
            aid = hashlib.sha256(f"{m['player']}\n{m['title']}\n{m['artist']}\n{m['album']}".encode()).hexdigest()[:12] if m.pop("cover") else ""
            self.players = {aid: m["player"]}
            return {**m, "art": aid}

        async def media_art(self, aid):
            player = self.players.get(str(aid or ""))
            r = await engine.ask("art", player=player) if player else {}
            return {"id": aid, "data": await asyncio.to_thread(jpeg, base64.b64decode(r.get("data") or ""), 320)}

        async def media_seek(self, player, ms):
            return (await engine.ask("media_do", player=player, a="seek", ms=ms))["ok"]

        async def media_action(self, player, action):
            return action in ("PlayPause", "Next", "Previous") and (await engine.ask("media_do", player=player, a=action))["ok"]

        async def apps(self):
            if time.monotonic() - self.app_at > 60 or not self.app_cache:
                got = (await engine.ask("apps", timeout=40)).get("apps", [])
                self.app_cache, self.app_at = [{"id": a["id"], "name": a["name"], "icon": "app:" + a["id"]} for a in got], time.monotonic()
            return self.app_cache

        async def open_app(self, app_id):
            return (await engine.ask("launch", app=app_id))["ok"]

        async def icon_png(self, icon, size=96):
            if icon not in self.icon_cache:
                self.icon_cache[icon] = (await engine.ask("icon", app=icon[4:], size=size)).get("png") if icon.startswith("app:") else None
            return self.icon_cache[icon]

        @staticmethod
        def model():
            import winreg
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\BIOS") as k:
                    maker, name = (str(winreg.QueryValueEx(k, x)[0]).strip() for x in ("SystemManufacturer", "SystemProductName"))
                return name if name and "O.E.M" not in name and "System Product" not in name else maker if "O.E.M" not in maker else "Windows PC"
            except OSError:
                return "Windows PC"

        @staticmethod
        def wallpaper_path():
            b = ctypes.create_unicode_buffer(520)
            ctypes.windll.user32.SystemParametersInfoW(0x73, 520, b, 0)  # SPI_GETDESKWALLPAPER
            return b.value if os.path.isfile(b.value) else ""

        def wallpaper(self):
            path = self.wallpaper_path()
            if not path:
                return "", b""
            key = f"{path}:{os.path.getmtime(path)}"
            if getattr(self, "wall_key", None) != key:
                with open(path, "rb") as f:
                    data = base64.b64decode(jpeg(f.read(), 960))
                self.wall_key, self.wall = key, (hashlib.sha256(key.encode()).hexdigest()[:16], data)
            return self.wall

        async def power_info(self):
            r = await engine.ask("power")
            now = time.time()
            log = [(t, p, 1 if c else 2) for t, p, c in o.read_json(o.BATLOG, {}).get("this", []) if t > now - 2 * 86400]
            return {"battery": r.get("battery"), "watts": r.get("watts", 0), "left": r.get("left", 0), "mode": r.get("mode", ""), "modes": r.get("modes", []),
                    "hours": o.battery_hours(log, now) if log and r.get("battery") else []}

        async def set_power_mode(self, mode):
            return (await engine.ask("power_mode", mode=mode))["ok"]

        async def run(self, cmd):
            kind = cmd.get("kind", "shell")
            if kind in ("url", "app"):
                r = await (engine.ask("open", path=cmd["cmd"]) if kind == "url" else engine.ask("launch", app=cmd["cmd"]))
                return r["ok"], r.get("msg", "")
            if kind == "terminal":  # its own window, which stays open afterwards
                subprocess.Popen(["cmd.exe", "/k", cmd["cmd"]], creationflags=subprocess.CREATE_NEW_CONSOLE, cwd=os.path.expanduser("~"))
                return True, ""
            whose, what = shell_line(cmd["cmd"])
            if whose == "cmd":
                return await sh(what, timeout=30)
            if what == "screenshot":
                return await asyncio.to_thread(screenshot)
            if what not in ("lock", "sleep", "mute"):
                return False, "No such command"
            r = await engine.ask(what)
            return r["ok"], r.get("msg", "")

        # ----- this PC's screen on the phone -----
        def screen_state(self):
            s = self.shown or {}
            return {"on": s.get("mode") == "on", "viewing": s.get("mode") == "view", "app": False, "port": 47393, "user": "orbit",
                    "password": s.get("password", ""), "output": s.get("name", ""), "size": s.get("size", ""), "layout": self.layout()}

        @staticmethod
        def layout():
            return {"side": "right", "portrait": False, "text": "M", **o.read_json(os.path.join(o.CONF_DIR, "screen-layout.json"), {})}

        async def screen_on(self):
            return (self.shown or {}).get("mode") == "on"

        async def screen(self, args):
            do = args[0]
            if do in ("off", "status"):
                if do == "off":
                    await engine.ask("screen_off")
                    if (self.shown or {}).get("mode") == "on":
                        await engine.ask("second_off")
                    self.shown = None
                return True, self.screen_state()
            if do == "layout":
                new = {"side": args[1] if args[1] in ("left", "right", "top", "bottom") else "right", "portrait": args[2] == "portrait",
                       "text": args[3] if args[3] in ("S", "M", "L") else "M"}
                o.write_json(os.path.join(o.CONF_DIR, "screen-layout.json"), new)
                return True, self.screen_state()
            if do == "app":  # one screen at the phone, with the app opened on it
                if not (await engine.ask("launch", app=args[3]))["ok"]:
                    return False, {"error": "The app wouldn't start"}
                do = "view"
            if do not in MODES:
                return False, {"error": "Not on Windows"}
            if self.shown and self.shown["mode"] != do:
                return False, {"error": "The phone is already showing this PC; close that first"}
            name = ""
            if do == "on":
                size = re.fullmatch(r"(\d{3,5})x(\d{3,5})", args[1] if len(args) > 1 else "")
                w, h = sorted((int(size[1]), int(size[2])) if size else (2400, 1080), reverse=not self.layout()["portrait"])
                extra = await engine.ask("second_on", w=w, h=h, side=self.layout()["side"], timeout=20)
                if not extra["ok"]:
                    return False, {"error": extra.get("msg") if (await engine.ask("second")).get("there") else
                                   "One small thing first: open Orbit Link on the PC → Screens, and press Set it up"}
                name = extra["name"]
            word = secrets.token_urlsafe(12)
            r = await engine.ask("screen_on", name=name, user="orbit", password=word, cert=os.path.join(o.TLS_DIR, "cert.pem"),
                                 key=os.path.join(o.TLS_DIR, "key.pem"))
            if not r["ok"]:
                return False, {"error": r.get("msg", "The screen couldn't be shown")}
            self.shown = {"mode": do, "name": r["screen"]["name"], "password": word, "size": f"{r['screen']['w']}x{r['screen']['h']}"}
            return True, {**self.screen_state(), **({"app": True, "viewing": False} if args[0] == "app" else {})}

    class Monitor(o.Monitor):
        def sample(self):
            now, was = time.monotonic(), self.at
            dt = now - was if was else 0
            cores = psutil.cpu_percent(None, percpu=True)
            net, disk = psutil.net_io_counters(), psutil.disk_io_counters()
            cur = {"rx": net.bytes_recv, "tx": net.bytes_sent, "rd": disk.read_bytes if disk else 0, "wr": disk.write_bytes if disk else 0}
            rate = lambda k: max(0, round((cur[k] - self.prev.get(k, cur[k])) / dt)) if dt else 0  # noqa: E731
            speeds = {k: rate(k) for k in cur}
            self.prev, self.at = cur, now
            me, n, procs = psutil.Process().username(), psutil.cpu_count() or 1, []
            for p in psutil.process_iter(["pid", "name", "cpu_percent", "memory_info", "username", "status"]):
                i = p.info
                if i["pid"] and i["name"] and i["memory_info"]:
                    procs.append({"pid": i["pid"], "name": i["name"].removesuffix(".exe"), "cpu": round((i["cpu_percent"] or 0) / n, 1),
                                  "mem": i["memory_info"].rss, "own": i["username"] == me, "state": "R" if i["status"] == "running" else "S"})
            m, sw, disks = psutil.virtual_memory(), psutil.swap_memory(), []
            for d in psutil.disk_partitions():
                try:
                    u = psutil.disk_usage(d.mountpoint)
                    disks.append({"mount": d.mountpoint, "used": u.used, "total": u.total})
                except OSError:
                    continue
            return {"t": "monitor", "host": o.socket.gethostname(), "cpu": round(sum(cores) / max(1, len(cores)), 1), "cores": [round(c) for c in cores],
                    "load": [f"{x:.2f}" for x in psutil.getloadavg()], "temp": {}, "mem": {"total": m.total, "used": m.total - m.available, "cache": 0,
                                                                                         "swap_total": sw.total, "swap_used": sw.used},
                    "net": {"rx": speeds["rx"], "tx": speeds["tx"]}, "disk": {"read": speeds["rd"], "write": speeds["wr"]}, "disks": disks,
                    "battery": Laptop.battery(), "uptime": Laptop.uptime(), "tasks": len(procs), "procs": sorted(procs, key=lambda p: (-p["cpu"], -p["mem"]))[:40]}

    def end_program(pid, force):
        try:
            p = psutil.Process(pid)
            if not force and ask_close(pid):  # like clicking its ✕: it may ask to save first
                return ""
            p.kill()
            return ""
        except psutil.AccessDenied:
            return "Windows protects that one: it runs as administrator"
        except psutil.NoSuchProcess:
            return "It already ended"

    def ask_close(pid):
        """Asks a program's windows to close; False when it has none."""
        found = []
        u = ctypes.windll.user32
        kind = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def one(w, _):
            owner = ctypes.c_ulong()
            u.GetWindowThreadProcessId(ctypes.c_void_p(w), ctypes.byref(owner))
            if owner.value == pid and u.IsWindowVisible(ctypes.c_void_p(w)):
                found.append(bool(u.PostMessageW(ctypes.c_void_p(w), 0x10, None, None)))  # WM_CLOSE
            return True
        u.EnumWindows(kind(one), None)
        return any(found)

    def kill_ok(pid, me=None):
        try:
            return pid > 4 and pid != (me or os.getpid()) and psutil.Process(pid).username() == psutil.Process().username()
        except psutil.Error:
            return False

    class Awake(o.Awake):
        held = False
        on = property(lambda self: self.held)

        async def set(self, on, why=""):
            if on != self.held:
                r = await engine.ask("awake", on=on)
                if on and not r["ok"]:
                    return False
                self.held, self.warned = on, False
                if self.watch:
                    self.watch.cancel()
                self.watch = asyncio.create_task(self.battery_watch()) if on else None
            o.write_json(o.AWAKE, {"on": on})
            await engine.ask("tray", on=on)
            await self.hub.broadcast({"t": "awake", "on": on})
            return True

        async def tray(self):
            def said(e):
                if e.get("ev") == "tray":
                    {"caffeine": lambda: asyncio.ensure_future(self.set(not self.held)), "open": open_window,
                     "quit": lambda: asyncio.ensure_future(leave(self))}.get(e.get("a"), lambda: None)()
                elif e.get("ev") == "screen_off":  # the phone closed it, or nobody came
                    self.hub.server.laptop.shown = None
                elif e.get("ev") == "ready" and self.held:  # a new engine after a crash: hold on again
                    self.held = False
                    o.background(self.set(True))
            engine.on_event = said
            if engine.p:  # started without the tray by an early question
                engine.p.terminate()
                await engine.p.wait()
            await engine.up()
            self.keep = asyncio.create_task(self.look_after())

        async def look_after(self):
            """The engine and its tray cup come back if they ever go; this PC's charge is noted for the battery graph."""
            while True:
                await engine.up()
                b = Laptop.battery()
                if b:
                    self.hub.log_battery("this", b["pct"], b["status"] == "Charging")
                await asyncio.sleep(60)

    async def leave(awake):
        await awake.set(False)
        o.write_json(o.AWAKE, {"on": False})
        os._exit(0)  # 0: the launcher doesn't start it again

    def open_window():
        subprocess.Popen([sys.executable], creationflags=HIDDEN)

    async def listen_local(client):
        """Windows' Python has no Unix sockets: a door on this PC only, with a secret in a file only this user can read."""
        secret = secrets.token_hex(24)

        async def checked(reader, writer):
            try:
                if not o.hmac.compare_digest((await asyncio.wait_for(reader.readline(), 5)).strip(), secret.encode()):
                    return writer.close()
            except (asyncio.TimeoutError, ValueError, ConnectionError):
                return writer.close()
            await client(reader, writer)
        srv = await asyncio.start_server(checked, "127.0.0.1", 0, limit=1024 * 1024)
        with open(o.SOCK + ".new", "w") as f:
            f.write(f"{srv.sockets[0].getsockname()[1]} {secret}")
        os.replace(o.SOCK + ".new", o.SOCK)

    async def wifi_near(ssid):
        return near((await exe("netsh", "wlan", "show", "networks"))[1], ssid)

    async def wifi_join(ssid):
        return await exe("netsh", "wlan", "connect", f"name={ssid}", timeout=30)

    async def wifi_leave(ssid):
        await exe("netsh", "wlan", "disconnect")

    def far_ip(addrs=None):
        got = addrs if addrs is not None else [a.address for v in psutil.net_if_addrs().values() for a in v if a.family == o.socket.AF_INET]
        return next((a for a in got if a.startswith("100.") and 64 <= int(a.split(".")[1]) <= 127), None)

    def user_dir(kind, usual):
        return known_folder({"DOWNLOAD": "{374DE290-123F-4565-9164-39C4925E467B}", "PICTURES": "{33E28130-4E1E-4676-835A-98395C3BC3BB}"}[kind], usual)

    def screenshot():
        from PIL import ImageGrab
        d = os.path.join(user_dir("PICTURES", "~/Pictures"), "Screenshots")
        os.makedirs(d, exist_ok=True)
        ImageGrab.grab(all_screens=True).save(os.path.join(d, time.strftime("Orbit %Y-%m-%d %H%M%S.png")))
        return True, ""

    o.DEFAULT_COMMANDS = COMMANDS
    o.SECRETS = (*o.SECRETS, "AppData", ".azure", ".aws", ".kube")
    for x in (exe, sh, notify, put_clipboard, Pen, Input, Laptop, Monitor, kill_ok, end_program, Awake, listen_local, wifi_near, wifi_join, wifi_leave, far_ip, user_dir):
        setattr(o, x.__name__, x)


def jpeg(data, size):
    """A picture from anywhere, small enough for the phone, as base64 JPEG ('' if it can't be read)."""
    from PIL import Image
    try:
        im = Image.open(io.BytesIO(data)).convert("RGB")
        im.thumbnail((size, size * 4))
        out = io.BytesIO()
        im.save(out, "JPEG", quality=85)
        return base64.b64encode(out.getvalue()).decode()
    except (OSError, ValueError):
        return ""


def ask_owner(title, text, yes, no="Don't allow", seconds=55):
    """A question on top of everything; True only for a clear yes, None if nobody answered."""
    # YESNO | question mark | topmost | setforeground
    r = ctypes.windll.user32.MessageBoxTimeoutW(None, f"{text}\n\nYes: {yes}\nNo: {no}", f"Orbit Link: {title}", 0x4 | 0x20 | 0x40000 | 0x10000, 0, seconds * 1000)
    return {6: True, 7: False}.get(r)


if __name__ == "__main__" and sys.argv[1:] == ["--selftest"]:
    selftest()
