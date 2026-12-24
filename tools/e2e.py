#!/usr/bin/env python3
"""The real phone app (debug build, in an emulator) against the real service from this checkout.

  python3 tools/e2e.py            builds the app, starts an emulator if none runs, prints ✓/✗ per check
  python3 tools/e2e.py --no-build uses the last debug build

The service runs in a folder of its own, on its own ports: nothing touches your phone, pairing or running Orbit Link."""
import json
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
APK = os.path.join(ROOT, "android/app/build/outputs/apk/debug/app-debug.apk")
PORT = int(os.environ.get("E2E_PORT", 57391))  # a second computer uses another
NODE = os.path.join(ROOT, "core/target/release/orbit-node")  # another phone, straight to this one (the Rust core)
CODE = os.environ.get("E2E_CODE", "DEMQ42")


def service():
    """In its own process: orbitd with side ports, and nothing that reaches this desktop."""
    sys.path.insert(0, os.path.join(ROOT, "desktop"))
    import asyncio
    import orbitd as o

    async def no(*_a, **_k):
        return None

    class NoInput:
        def __getattr__(self, _n):
            return lambda *a, **k: None
    o.PORT, o.DISCOVERY_PORT, o.notify, o.Awake.tray, o.Server.get_input = PORT, PORT + 1, no, no, lambda _s: NoInput()

    class PenLog:  # the pen's strokes go to a file, never to this desktop's pointer
        def write(self, m):
            with open(os.path.expanduser("~/pen.log"), "a") as f:
                f.write(json.dumps(m) + "\n")
    pen = PenLog()

    async def get_pen(_s):
        return pen
    o.Server.get_pen = get_pen

    async def sound(_s):  # the test's service can't reach this laptop's sound, on purpose
        return {"mic": {"pct": 40, "muted": False}, "outputs": []}
    o.Laptop.sound = sound
    import corelink  # the core's questions ("Add …?") would pop up on this desktop: the test's owner says yes
    corelink.ask_owner = lambda *_a, **_k: True
    _, _, fp = o.ensure_cert()
    o.write_json(o.PAIRING, {"code": CODE, "expires": time.time() + 600, "fails": 0})
    print(f"orbit://pair?h=10.0.2.2&p={PORT}&f={fp}&c={CODE}&n=e2e", flush=True)
    asyncio.run(o.main())


class Window:
    """What the laptop's windows do: a connection to the service's private socket."""

    def __init__(self, sock):
        self.s = socket.socket(socket.AF_UNIX)
        self.s.settimeout(30)
        self.s.connect(sock)
        self.f = self.s.makefile("rb")
        self.first = json.loads(self.f.readline())
        self.n, self.states, self.pictures = 0, [], []

    def send(self, m):
        self.s.sendall((json.dumps(m) + "\n").encode())

    def ask(self, **m):
        self.n += 1
        self.send({**m, "id": self.n})
        while True:
            r = json.loads(self.f.readline())
            if r.get("id") == self.n:
                return r

    def mirror(self, **m):
        self.send({"t": "mirror", **m})
        self.s.settimeout(None)
        threading.Thread(target=self._frames, daemon=True).start()

    def _frames(self):
        try:
            while head := self.f.read(5):
                data = self.f.read(int.from_bytes(head[1:], "big"))
                (self.pictures if head[:1] == b"V" else self.states).append(data if head[:1] == b"V" else json.loads(data))
        except (OSError, ValueError):
            pass

    def state(self, want, seconds=20):
        return until(lambda: any(s["state"] == want for s in self.states), seconds)

    def close(self):
        self.s.shutdown(socket.SHUT_RDWR)
        self.s.close()


def strangers():
    """Connections that never log in: the fifth waiting at once is turned away, and all go after 15 s."""
    import asyncio
    import ssl
    import websockets
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE

    async def go():
        held = [await websockets.connect(f"wss://127.0.0.1:{PORT}/", ssl=ctx) for _ in range(5)]
        try:
            await asyncio.wait_for(held[4].recv(), 5)
        except websockets.ConnectionClosed as e:
            turned_away = (e.rcvd.code if e.rcvd else None) == 1013
        else:
            turned_away = False
        await asyncio.sleep(16)
        gone = all(w.close_code is not None for w in held[:4])
        return turned_away and gone
    return asyncio.run(go())


class PretendPhone:
    """A second phone, in Python: pairs with the service like the app does, then asks and answers through it.
    It speaks the same messages as the app (PROTOCOL.md), so what the real phone shows of it is real."""

    def __init__(self, conf):
        import asyncio
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self.asked, self.got, self.peers, self.replies, self.n = [], [], [], {}, 0
        self.conf = conf

    def run(self, coro, timeout=30):
        import asyncio
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout)

    def start(self):
        import json as j
        with open(os.path.join(self.conf, "pairing.json"), "w") as f:
            j.dump({"code": "PRTND2", "expires": time.time() + 300, "fails": 0}, f)
        self.run(self._start())

    async def _start(self):
        import asyncio
        import ssl
        import websockets
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE  # (the app pins the certificate; a test needn't)
        url = f"wss://127.0.0.1:{PORT}/"
        async with websockets.connect(url, ssl=ctx) as w:
            await w.send(json.dumps({"t": "pair", "code": "PRTND2", "name": "Pretend phone"}))
            token = json.loads(await w.recv())["token"]
        self.ws = await websockets.connect(url, ssl=ctx, max_size=None)
        await self.ws.send(json.dumps({"t": "hello", "token": token}))
        await self.ws.send(json.dumps({"t": "phone", "battery": 64, "charging": True}))
        asyncio.ensure_future(self._listen())

    async def _listen(self):
        import websockets
        try:
            await self._read()
        except websockets.ConnectionClosed:
            pass  # the service stopped: the test is over

    async def _read(self):
        async for raw in self.ws:
            if isinstance(raw, bytes):
                continue
            m = json.loads(raw)
            if m.get("t") == "peers":
                self.peers = m["phones"]
            elif "id" in m and m["id"] in self.replies:
                self.replies[m["id"]] = m
            elif "rid" in m:  # asked something, like the app would be: say yes
                self.asked.append(m)
                await self.ws.send(json.dumps({"ok": True, "re": m["rid"]}))
            else:
                self.got.append(m)

    def ask(self, **m):
        self.n += 1
        self.replies[self.n] = None
        self.run(self.ws.send(json.dumps({**m, "id": self.n})))
        n = self.n
        return until(lambda: self.replies[n], 30)

    def send(self, **m):
        self.run(self.ws.send(json.dumps(m)))


def until(test, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        if r := test():
            return r
        time.sleep(.3)
    return None


def main():
    sys.path.insert(0, os.path.join(ROOT, "tools/preview"))
    import preview as p
    if "--no-build" not in sys.argv:
        env = dict(os.environ)
        jdk = "/usr/lib/jvm/java-21-openjdk"
        if "JAVA_HOME" not in env and os.path.exists(jdk + "/bin/javac"):
            env["JAVA_HOME"] = jdk
        p.sh(*p.capped("./gradlew", "-q", "--no-daemon", "assembleDebug"), cwd=os.path.join(ROOT, "android"), env=env)
    p.emulator(window=False)
    p.sh(p.ADB, "-s", "emulator-5554", "wait-for-device")
    p.adb("uninstall", p.PKG, check=False)
    p.adb("install", "-g", APK)
    p.adb("shell", "svc", "power", "stayon", "true")  # a phone that falls asleep midway shows only its lock screen
    p.adb("shell", "settings", "put", "system", "screen_off_timeout", "1800000")
    p.adb("shell", "input", "keyevent", "KEYCODE_WAKEUP")
    p.adb("shell", "wm", "dismiss-keyguard")
    p.adb("shell", "settings", "put", "global", "hide_error_dialogs", "1")  # a slow emulator's "isn't responding" boxes
    ctl = f"{p.PKG}/local.orbit.ControlService"
    results = []

    def check(name, ok):
        results.append(bool(ok))
        print("✓" if ok else "✗", name, flush=True)
        return ok

    def control(on):
        p.adb("shell", "settings", "put", "secure", "enabled_accessibility_services", ctl if on else "''")
        p.adb("shell", "settings", "put", "secure", "accessibility_enabled", "1" if on else "0")
        time.sleep(3)

    def no_freeze_box():
        """A slow emulator (GitHub's) shows "… isn't responding" over everything: wait it out."""
        for _ in range(5):
            ui = p.screen_text()
            b = "isn't responding" in ui and p.bounds(ui, 'text="Wait"')
            if not b:
                return
            p.adb("shell", "input", "tap", *map(str, b))
            time.sleep(3)

    def settings_page():
        no_freeze_box()
        p.adb("shell", "am", "force-stop", "com.android.settings")
        p.adb("shell", "am", "start", "-W", "--activity-clear-task", "-a", "android.settings.SETTINGS")
        time.sleep(3)
        no_freeze_box()

    def ring_from_chip(name):
        """Home lists each other phone as a chip (name, battery); its menu has Ring."""
        for _ in range(4):  # a snackbar ("Received …") can lie over the chip row for a few seconds
            ui = p.screen_text()
            b = p.bounds(ui, f'text="{name}')
            if b:
                p.adb("shell", "input", "tap", *map(str, b))
                time.sleep(1.5)
                ui = p.screen_text()
                b = p.bounds(ui, 'text="Ring"')
                if b:
                    p.adb("shell", "input", "tap", *map(str, b))
                    break
            time.sleep(3)
        if not b:
            print(f"    no {name} chip or Ring:", " | ".join(re.findall(r'text="([^"]+)"', ui))[:400])

    def ready(m):
        """Reading the screen (uiautomator) unplugs accessibility services for a moment; the phone says when control is back."""
        time.sleep(2)
        until(lambda: m.states[-1].get("touch"), 30)
        time.sleep(1)

    def allow():
        """Android's own question: its button's words changed between versions."""
        def tap():
            ui = p.screen_text()
            b = p.bounds(ui, 'text="Share screen"') or p.bounds(ui, 'text="Start now"') or p.bounds(ui, 'text="Start"')
            return b and p.adb("shell", "input", "tap", *map(str, b))
        return until(tap, 30)

    def second_computer(d):
        """Another computer's service: pairing with it keeps the first, one tap away in Settings."""
        def phones(where):
            v = Window(where)
            v.close()
            return len(v.first.get("phones", []))
        d2 = d + "/two"
        os.makedirs(d2 + "/run", 0o700)
        env2 = {**os.environ, "HOME": d2, "XDG_RUNTIME_DIR": d2 + "/run", "XDG_CONFIG_HOME": d2 + "/cfg",
                "E2E_PORT": str(PORT + 10), "E2E_CODE": "SECND2"}
        two = subprocess.Popen([sys.executable, __file__, "_service"], env=env2, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, text=True)
        try:
            link = two.stdout.readline().strip()
            sock2 = d2 + "/run/orbit/orbitd.sock"
            p.adb("shell", f"am start -W --activity-single-top -n {p.PKG}/local.orbit.MainActivity --es pair '{link}'")
            moved = until(lambda: os.path.exists(sock2) and phones(sock2) == 1, 60) and until(lambda: phones(sock) == 1, 20)
            if not moved:
                print("    the phone didn't move to the second computer")
                return False
            ui = p.screen_text()
            p.adb("shell", "input", "tap", *map(str, p.bounds(ui, 'content-desc="Settings"') or (0, 0)))
            row = until(lambda: p.bounds(p.screen_text(), 'text="Tap to switch to it"'), 10)
            if not row:
                print("    Settings doesn't list the first computer")
                return False
            p.adb("shell", "input", "tap", *map(str, row))
            back = until(lambda: phones(sock) == 2, 60) and until(lambda: phones(sock2) == 0, 20)
            if not back:
                print("    after the tap:", phones(sock), phones(sock2), " | ".join(re.findall(r'text="([^"]+)"', p.screen_text()))[:300])
            return back
        finally:
            two.terminate()
            two.communicate()

    def far_computer(d):
        """A computer on another network: its QR's LAN address doesn't answer, so the phone joins through the
        core with the QR's core link (the computer's owner says yes) and pairs inside a tunnel."""
        d3 = d + "/far"
        os.makedirs(d3 + "/run", 0o700)
        os.makedirs(d3 + "/cfg/orbit")
        with open(d3 + "/cfg/orbit/settings.json", "w") as f:
            json.dump({"away": True}, f)
        env3 = {**os.environ, "HOME": d3, "XDG_RUNTIME_DIR": d3 + "/run", "XDG_CONFIG_HOME": d3 + "/cfg",
                "E2E_PORT": str(PORT + 20), "E2E_CODE": "FARCO3"}
        far = subprocess.Popen([sys.executable, __file__, "_service"], env=env3, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, text=True)
        try:
            qr = far.stdout.readline().strip().replace("h=10.0.2.2", "h=127.0.0.1")  # the phone itself: nobody there
            sock3 = d3 + "/run/orbit/orbitd.sock"
            until(lambda: os.path.exists(sock3), 30)
            w = Window(sock3)
            join = until(lambda: w.ask(t="core_link").get("link"), 30)
            w.close()
            if not join:
                print("    the far computer has no core link")
                return False
            from urllib.parse import quote
            qr += "&j=" + quote(join, safe="")
            p.adb("shell", f"am start -W --activity-single-top -n {p.PKG}/local.orbit.MainActivity --es pair '{qr}'")

            def phones():
                v = Window(sock3)
                v.close()
                return len(v.first.get("phones", []))
            return until(lambda: phones() == 1, 90)
        finally:
            far.terminate()
            far.communicate()

    def direct(d):
        """Phones paired straight to each other, no computer in between: a pretend phone (core/orbit-node) shows
        its code, the phone scans it; then each asks the other things, and a pretend tablet scans the phone's."""
        if not os.path.exists(NODE):
            print("    build it first: cd core && cargo build --release --bin orbit-node")
            return check("direct: the pretend phone exists", False)
        # off by default: the phone's code names no server, and it only knows its own network
        def code_now():
            p.adb("logcat", "-c")
            p.adb("shell", f"am start -W --activity-single-top -n {p.PKG}/local.orbit.MainActivity --ez core_code true")
            time.sleep(2)
            return (re.findall(r"orbit://join\S+", p.adb("logcat", "-d", "-s", "OrbitCore", text=True).stdout) or [""])[-1]
        home_code = code_now()
        check("away from home: off by default, no outside server in the phone's code", home_code and "https" not in home_code)
        # the emulator sits behind its own router, like a phone on another network: these need it on
        p.adb("shell", f"am start -W --activity-single-top -n {p.PKG}/local.orbit.MainActivity --ez core_away true")
        check("away from home: switched on, the phone gets a relay", until(lambda: "https" in code_now(), 40))
        env = {**os.environ, "ORBIT_NAME": "Test Pixel", "ORBIT_KIND": "phone", "ORBIT_AWAY": "1"}
        home = d + "/pixel"

        def node(*a, who=home, e=env, wait=60):
            return subprocess.run([NODE, who, *a], env=e, capture_output=True, text=True, timeout=wait).stdout

        said = []
        show = subprocess.Popen([NODE, home], env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        threading.Thread(target=lambda: [said.append(ln) for ln in show.stdout], daemon=True).start()
        try:
            until(lambda: any(ln.startswith("orbit://join") for ln in said), 30)
            code = next((ln.strip() for ln in said if ln.startswith("orbit://join")), "")
            p.adb("shell", f"am start -W --activity-single-top -n {p.PKG}/local.orbit.MainActivity --es core_join '{code}'")
            check("direct: the phone pairs with another phone's code, no computer",
                  until(lambda: any("joins: yes" in ln for ln in said), 30)
                  and until(lambda: "Test Pixel" in p.screen_text(), 20))
            ring_from_chip("Test Pixel")
            check("direct: tapping Ring rings the other phone, straight",
                  until(lambda: any('asks {"t":"ring"}' in ln for ln in said), 20))
        finally:
            show.terminate()
            show.wait()
        me = json.load(open(home + "/group.json"))["members"]
        phone = next(k for k, m in me.items() if m.get("kind") == "phone")  # the group holds computers too now
        check("direct: the other phone reads this one's battery", '"battery":' in node("ask", phone, '{"t":"phone_stats"}'))
        p.adb("shell", "rm", "-f", "/sdcard/Download/Orbit/from-pixel.txt")  # shared storage outlives a reinstall
        with open(d + "/from-pixel.txt", "w") as f:
            f.write("straight from the pixel")
        node("send", phone, d + "/from-pixel.txt")
        check("direct: a file arrives", until(lambda: b"straight from the pixel" in p.adb(
            "shell", "cat", "/sdcard/Download/Orbit/from-pixel.txt", check=False).stdout))
        texts = subprocess.Popen([NODE, home, "ask", phone, '{"t":"sms_threads"}'], env=env, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, text=True)
        asked = until(lambda: "Allow Test Pixel?" in p.screen_text(), 30)
        ui = p.screen_text()
        b = asked and (p.bounds(ui, "Don&apos;t allow") or p.bounds(ui, "Don't allow"))  # the dump escapes the apostrophe
        if b:
            p.adb("shell", "input", "tap", *map(str, b))
        out = texts.communicate(timeout=60)[0]
        check("direct: its texts need a yes on this phone first (said no)", asked and "not allowed" in out)
        # notifications, phone to phone: the pretend phone asks for this one's (its owner says yes here), then a new
        # one arrives there; and the other way, this phone shows the pretend phone's once it asked
        me_id = next((ln.split()[1] for ln in said if ln.startswith("id ")), "")
        p.adb("shell", "cmd", "notification", "allow_listener", f"{p.PKG}/local.orbit.NotifListener")
        sub = subprocess.Popen([NODE, home, "ask", phone, '{"t":"notif_subscribe"}'], env=env, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True)
        asked = until(lambda: "Allow Test Pixel?" in p.screen_text(), 30)
        b = asked and p.bounds(p.screen_text(), 'text="Allow"')
        if b:
            p.adb("shell", "input", "tap", *map(str, b))
        out = sub.communicate(timeout=60)[0]
        # the pretend phone runs again (one copy at a time: two with one key confuse the links): on linking it gets
        # this phone's notifications as they are, then a new one
        heard = []
        again = subprocess.Popen([NODE, home], env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        threading.Thread(target=lambda: [heard.append(ln) for ln in again.stdout], daemon=True).start()
        try:
            until(lambda: any('"notifs"' in ln for ln in heard), 40)
            p.adb("shell", "cmd notification post -t 'Orbit e2e' orbite2e 'hello from the phone'")
            check("notifications: this phone's reach another phone that asked (its owner said yes here)",
                  '"ok":true' in out and until(lambda: any("hello from the phone" in ln for ln in heard), 30))
            p.adb("logcat", "-c")  # this phone asks the pretend one for its notifications (it says yes to all)
            p.adb("shell", f"am start -W --activity-single-top -n {p.PKG}/local.orbit.MainActivity --es notif_follow {me_id}")
            followed = until(lambda: "now show here" in p.adb("logcat", "-d", "-s", "OrbitCore", text=True).stdout, 30)
            said = [ln for ln in p.adb("logcat", "-d", "-s", "OrbitCore", text=True).stdout.splitlines() if "follow:" in ln]
        finally:
            again.send_signal(signal.SIGINT)  # stops cleanly: the phone isn't left holding a dead link to it
            again.wait()
        shown = lambda: "see you at six" in p.adb("shell", "dumpsys", "notification", "--noredact", text=True).stdout  # noqa: E731
        for _ in range(3):  # `tell` stops its node right after sending: the one-way message can be lost, so again
            node("tell", phone, json.dumps({"t": "notif", "n": 1, "key": "k1", "app": "Chat", "title": "From Test Pixel",
                                            "text": "see you at six", "reply": True, "time": int(time.time() * 1000)}))
            if until(shown, 8):
                break
        check("notifications: another phone's show here once this one asked", followed and shown())
        if not followed or not shown():
            print("   the app said:", said[-1] if said else "nothing", "| shown:", shown())
        # the other way round: the phone shows its code, a pretend tablet scans it, the owner says yes
        p.adb("logcat", "-c")
        p.adb("shell", f"am start -W --activity-single-top -n {p.PKG}/local.orbit.MainActivity --ez core_code true")
        time.sleep(2)
        code = (re.findall(r"orbit://join\S+", p.adb("logcat", "-d", "-s", "OrbitCore", text=True).stdout) or [""])[-1]
        tab = d + "/tablet"
        joining = subprocess.Popen([NODE, tab, "join", code], env={**env, "ORBIT_NAME": "Galaxy Tab", "ORBIT_KIND": "tablet"},
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        asked = until(lambda: "Add Galaxy Tab?" in p.screen_text(), 30)
        b = asked and p.bounds(p.screen_text(), 'text="Add"')
        if b:
            p.adb("shell", "input", "tap", *map(str, b))
        out = joining.communicate(timeout=60)[0]
        knows = os.path.exists(tab + "/group.json") and {m["name"] for m in json.load(open(tab + "/group.json"))["members"].values()}
        check("direct: a tablet scans this phone's code, the owner says yes, it joins the whole group",
              asked and "paired with" in out and knows and "Test Pixel" in knows)

    with tempfile.TemporaryDirectory(prefix="orbit-e2e-") as d:
        env = {**os.environ, "HOME": d, "XDG_RUNTIME_DIR": d + "/run", "XDG_CONFIG_HOME": d + "/cfg"}
        os.makedirs(d + "/run", 0o700)
        log = open(d + "/service.log", "w+")
        svc = subprocess.Popen([sys.executable, __file__, "_service"], env=env, stdout=subprocess.PIPE, stderr=log, text=True)
        sock = d + "/run/orbit/orbitd.sock"
        try:
            link = svc.stdout.readline().strip()
            p.adb("shell", "input", "keyevent", "KEYCODE_WAKEUP")
            p.adb("shell", "wm", "dismiss-keyguard", check=False)
            p.clear_dialogs()
            p.adb("shell", f"am start -W -n {p.PKG}/local.orbit.MainActivity --es pair '{link}'")
            until(lambda: os.path.exists(sock))

            def online():
                w = Window(sock)
                try:
                    return w.first["online"]
                finally:
                    w.close()
            if not check("pairs and connects", until(online, 90)):
                return 1
            prefs = lambda: p.adb("shell", f"run-as {p.PKG} cat shared_prefs/orbit.xml", text=True, check=False).stdout
            if os.path.exists(os.path.join(ROOT, "desktop/orbit_core.py")):  # built by make core
                check("the phone moves onto the core by itself", until(lambda: "core_id" in prefs(), 30))
                p.adb("shell", "am", "force-stop", p.PKG)  # from now on every check runs through the core's tunnel
                p.adb("shell", f"am start -W -n {p.PKG}/local.orbit.MainActivity")
                log.seek(0)
                check("it comes back through the core's tunnel", until(lambda: "came over the core" in open(log.name).read(), 60)
                      and until(online, 30))
            w = Window(sock)
            check("phone answers (its stats)", until(lambda: w.ask(t="phone_stats").get("ok", True) is not False))
            w.ask(t="note_save", note={"text": "e2e note"})
            check("notes are kept", any(n["text"] == "e2e note" for n in w.ask(t="notes")["notes"]))
            # the cards, full size: every volume, what fills the phone, timer and alarm rung by the phone, backup switch
            st = w.ask(t="phone_stats")
            check("cards: the phone sends all its volumes", {"media", "ring", "alarm"} <= set(st.get("volumes") or {}))
            check("cards: what fills the phone", w.ask(t="storage_detail").get("total", 0) > 0)
            p.adb("shell", "pm", "grant", p.PKG, "android.permission.POST_NOTIFICATIONS", check=False)
            r = w.ask(t="timer", secs=900, label="e2e tea")
            check("timer: set on the phone, which shows it counting down", r.get("ok") and until(
                lambda: b"e2e tea" in p.adb("shell", "dumpsys notification --noredact", check=False).stdout, 10))
            check("alarm: set on the phone", w.ask(t="alarm", hour=6, minute=45).get("msg", "").startswith("Alarm set"))
            check("backup: the computer's switch reads the phone's", "on" in w.ask(t="backup"))
            # battery saver, Wi-Fi and cleanup: each answers (a screen opened on the phone is closed again after)
            check("cards: stats carry battery saver and the Wi-Fi name", {"saver", "ssid"} <= set(st))
            check("saver: switched, or its switch opened on the phone", w.ask(t="saver", on=False).get("ok"))
            r = w.ask(t="wifi_scan")
            check("wi-fi: the networks the phone sees, or why not",
                  isinstance(r.get("nets"), list) if r.get("ok") else "Location" in r.get("msg", ""))
            check("cleanup: what could be cleared", {"backed_up", "videos", "downloads"} <= set(w.ask(t="cleanup")))
            check("cleanup: storage settings open on the phone", w.ask(t="storage_settings").get("ok"))
            time.sleep(1)
            p.adb("shell", "am", "force-stop", "com.android.settings")
            p.adb("shell", "rm", "-f", "/sdcard/Download/Orbit/hello.txt")  # shared storage outlives a reinstall
            with open(d + "/hello.txt", "w") as f:
                f.write("from the laptop")
            w.ask(t="send_file", path=d + "/hello.txt")
            check("a file reaches the phone", until(lambda: b"from the laptop" in p.adb(
                "shell", "cat", "/sdcard/Download/Orbit/hello.txt", check=False).stdout))
            w.close()

            # photo backup: the camera's photos reach the computer's Pictures by themselves, each one once
            cam, shot = "/sdcard/DCIM/Camera", os.path.join(ROOT, "engine/assets/icon.png")

            def take(name):
                p.adb("push", shot, f"{cam}/{name}")
                p.adb("shell", "am", "broadcast", "-a", "android.intent.action.MEDIA_SCANNER_SCAN_FILE", "-d", f"file://{cam}/{name}")

            def backed_up():
                return sorted(n for _, _, ns in os.walk(d + "/Pictures/Orbit backup") for n in ns)
            p.adb("shell", "mkdir", "-p", cam)
            p.adb("shell", f"rm -f {cam}/orbit-e2e-*")  # shared storage outlives a reinstall
            take("orbit-e2e-1.png")
            p.adb("shell", f"am start -W --activity-single-top -n {p.PKG}/local.orbit.MainActivity --ez backup true")
            check("photos: the camera's photos are backed up to the computer by themselves",
                  until(lambda: "orbit-e2e-1.png" in backed_up(), 60))
            take("orbit-e2e-2.png")
            check("photos: a new one follows, and none is sent twice", until(lambda: "orbit-e2e-2.png" in backed_up(), 60)
                  and not [n for n in backed_up() if n.startswith("orbit-e2e-1 ")])
            print("    backed up:", [n for n in backed_up() if "e2e" in n])
            p.adb("shell", f"am start -W --activity-single-top -n {p.PKG}/local.orbit.MainActivity --ez backup false")
            p.adb("shell", f"rm -f {cam}/orbit-e2e-*")

            control(True)
            until(online, 60)  # switching on touch control makes the phone reconnect once
            m = Window(sock)
            m.mirror(max=720)
            if not allow():
                print("    mirror said:", m.states[-3:])
                print("    no question on screen:", " | ".join(re.findall(r'text="([^"]+)"', p.screen_text()))[:300])
            check("screen: starts after Android's question", m.state("on"))
            check("screen: pictures arrive, complete one first", until(lambda: m.pictures) and m.pictures[0][2:7] == b"\0\0\0\1\x67")
            p.adb("shell", "dumpsys battery unplug; settings put global stay_on_while_plugged_in 0")
            was = p.adb("shell", "settings get system screen_off_timeout", text=True).stdout.strip()
            p.adb("shell", "settings put system screen_off_timeout 10000")
            time.sleep(25)
            check("screen: the phone stays awake while it is shown",
                  "mWakefulness=Awake" in p.adb("shell", "dumpsys power", text=True).stdout)
            p.adb("shell", f"settings put system screen_off_timeout {was}; dumpsys battery reset")
            settings_page()
            before = p.screen_text()
            ready(m)
            m.send({"t": "touch", "a": "down", "x": .5, "y": .8})
            for i in range(25):
                m.send({"t": "touch", "a": "move", "x": .5, "y": .8 - i * .02})
                time.sleep(.02)
            m.send({"t": "touch", "a": "up", "x": .5, "y": .32})
            time.sleep(2)
            words = lambda ui: re.findall(r'text="([^"]+)"', ui)  # noqa: E731
            check("control: a drag scrolls", words(before) != words(p.screen_text()))
            settings_page()
            b = p.bounds(p.screen_text(), 'text="Search') or (0, 0)
            w_, h_ = map(int, p.adb("shell", "wm", "size", text=True).stdout.split()[-1].split("x"))
            ready(m)
            for a in ("down", "up"):
                m.send({"t": "touch", "a": a, "x": b[0] / w_, "y": b[1] / h_})
            time.sleep(4)
            for k in "batttery<<<<ery হ্যালো":
                m.send({"t": "type", "k": "backspace"} if k == "<" else {"t": "type", "s": k})
                time.sleep(.3 if os.environ.get("CI") else .08)  # a fast typist; GitHub's slow emulator loses edits at that speed
            time.sleep(2)
            ui = p.screen_text()
            if not check("control: tap, typing and backspace", 'text="battery হ্যালো"' in ui):
                print("    the screen:", " | ".join(re.findall(r'text="([^"]+)"', ui))[:300])
            m.close()
            check("screen: closing the window stops the capture", until(
                lambda: "MirrorService}" not in p.adb("shell", "dumpsys", "activity", "services", p.PKG, text=True).stdout))
            sys.path.insert(0, os.path.join(ROOT, "desktop"))
            import camera
            dial = camera.place.dial
            camera.place.dial, camera.driver = lambda: dial(sock), lambda: None  # the test's service; no virtual camera needed
            p.adb("shell", "pm", "grant", p.PKG, "android.permission.CAMERA")
            p.adb("shell", "am", "start", "-W", "-n", f"{p.PKG}/local.orbit.MainActivity")
            time.sleep(2)
            seen, said = [], []
            cam = camera.Camera(lambda yuv: seen.append(yuv[0].size), said.append)
            cam.start(facing=0, max=1280, zoom=1)
            time.sleep(4)
            cam_ui = " | ".join(words(p.screen_text()))[:300]
            if not check("webcam: the phone's camera arrives upright", until(lambda: len(seen) > 5, 60) and seen[-1][1] > seen[-1][0]):
                print("    pictures:", len(seen), seen[-1:], "it said:", said[-3:], "| screen:", cam_ui)
            cam.stop()
            check("webcam: stopping it here closes it on the phone", until(lambda: "webcam while this page" not in p.screen_text(), 15))
            p.adb("shell", "am", "start", "-W", "-n", f"{p.PKG}/local.orbit.MainActivity")
            time.sleep(2)
            no_freeze_box()
            # Home's panels, with this laptop's own answers (only read, nothing is switched)
            sys.path.insert(0, os.path.join(ROOT, "desktop"))
            import orbitd
            power = orbitd.power_info(time.time())

            def panel(name):
                p.adb("shell", "input", "tap", *map(str, p.bounds(p.screen_text(), f'content-desc="{name}') or (0, 0)))
                time.sleep(3)
                return p.screen_text()
            ui = panel(f'{power["battery"]["pct"]}%' if power["battery"] else "Power")
            check("home: the Battery panel shows this laptop's history and power modes",
                  ("Balanced" in ui or len(power["modes"]) < 2) and ("last 24 hours" in ui or not power["hours"]))
            check("home: the System panel shows its processor", panel("System") and until(lambda: "CPU" in (ui := p.screen_text()) and "RAM" in ui, 15))
            check("home: the Controls panel shows the microphone", "Microphone" in panel("Controls"))
            p.adb("shell", "settings", "put", "secure", "immersive_mode_confirmations", "confirmed")  # Android's own first-time tip
            for word in ("Touchpad", "Pen"):  # the Touchpad tab, then its Pen mode
                p.adb("shell", "input", "tap", *map(str, until(lambda: p.bounds(p.screen_text(), f'text="{word}"'), 15) or (0, 0)))
                time.sleep(2.5)
            box = until(lambda: p.bounds(p.screen_text(), 'content-desc="Drawing area'), 20) or (0, 0)
            p.adb("shell", "input", "stylus", "swipe", str(box[0] - 150), str(box[1]), str(box[0] + 150), str(box[1] + 40), "600")

            def strokes():
                try:
                    lines = [json.loads(x) for x in open(d + "/pen.log")]
                except OSError:
                    return []
                return [x for x in lines if x.get("s") == "down"]
            drawn = until(lambda: len({x["x"] for x in strokes()}) > 5, 15)
            if not check("pen: a stylus line on the phone draws on the laptop, with pressure", drawn and all(
                    0 < x["x"] < 32767 and 0 < x["p"] <= 1 for x in strokes())):
                print("    box", box, "pen:", strokes()[:3])
            # the whiteboard: a line drawn on the phone's Board reaches the laptop's board, and the laptop's reaches it
            p.adb("shell", "input", "tap", *map(str, p.bounds(p.screen_text(), 'text="Board"') or (0, 0)))
            time.sleep(2.5)
            bb = p.bounds(p.screen_text(), 'content-desc="Whiteboard') or (0, 0)
            p.adb("shell", "input", "stylus", "swipe", str(bb[0] - 120), str(bb[1]), str(bb[0] + 120), str(bb[1] + 30), "500")
            wb = Window(sock)
            on_laptop = until(lambda: any(len(x["pts"]) > 3 for x in wb.ask(t="board").get("strokes", [])), 15)
            check("whiteboard: a line drawn on the phone is on the laptop's board", on_laptop)
            for pts in ([[.1, .1, 1], [.2, .2, 1]], [[.3, .3, 1]]):
                wb.ask(t="board_ink", stroke="mouse-1", dev="laptop", c="ink", w=.004, tool="pen", pts=pts, done=len(pts) == 1)
            mine = [s for s in wb.ask(t="board")["strokes"] if s["id"] == "mouse-1"]
            check("whiteboard: a line drawn on the laptop stays one line", len(mine) == 1 and len(mine[0]["pts"]) == 3)
            p.adb("logcat", "-c")
            wb.ask(t="board_clear")
            check("whiteboard: clearing it on the laptop clears the phone's", until(lambda: "board_clear" in p.adb(
                "logcat", "-d", "-s", "OrbitBoard", text=True).stdout, 10))
            wb.close()
            p.adb("shell", "input", "keyevent", "BACK")
            time.sleep(2)  # back on the Touchpad tab: Home again for what follows
            p.adb("shell", "input", "tap", *map(str, p.bounds(p.screen_text(), 'text="Home"') or (0, 0)))
            pp = PretendPhone(d + "/cfg/orbit")
            pp.start()
            real = until(lambda: pp.peers and pp.peers[0])
            check("phones: each learns of the other", real and real["name"] != "Pretend phone")
            w = Window(sock)
            check("phones: the window lists both", len(w.first.get("phones", [])) == 2)
            other = next(x["id"] for x in w.first["phones"] if x["name"] == "Pretend phone")
            def shown():
                v = Window(sock)
                v.close()
                return v.first["name"]
            r = w.ask(t="use_phone", phone=other)
            check("phones: the window switches to the other phone", r.get("ok") and until(lambda: shown() == "Pretend phone"))
            if not r.get("ok"):
                print("   ", r, other, w.first.get("phones"), w.first.get("cur"))
            w.ask(t="use_phone", phone=real["id"])
            w.close()
            p.adb("shell", "am", "start", "-W", "-n", f"{p.PKG}/local.orbit.MainActivity")
            time.sleep(3)
            no_freeze_box()
            if not check("phone to phone: the app shows the other phone", until(lambda: "Pretend phone" in p.screen_text(), 30)):
                print("    the screen:", " | ".join(re.findall(r'text="([^"]+)"', p.screen_text()))[:300])
            r = pp.ask(t="ring", peer=real["id"])
            check("phone to phone: ring it (allowed)", r and r.get("ok") is True)
            pp.ask(t="ring_stop", peer=real["id"])
            r = pp.ask(t="sms_threads", peer=real["id"])
            check("phone to phone: its texts stay private until it shares them", r and r.get("ok") is False
                  and "private" in r.get("msg", ""))
            r = pp.ask(t="touch", peer=real["id"], a="down", x=.5, y=.5)
            check("phone to phone: it can't tap on the other's screen", r and r.get("ok") is False)
            pp.ask(t="share_text", peer=real["id"], text="https://example.org/orbit")
            check("phone to phone: a link arrives as a notification", until(lambda: "Link from Pretend phone" in p.adb(
                "shell", "dumpsys", "notification", "--noredact", text=True).stdout, 15))
            p.adb("shell", "rm", "-f", "/sdcard/Download/Orbit/from-pretend.txt", "/sdcard/Download/Orbit/too-big.txt")
            pp.send(t="file_begin", fid="pretend00001", name="from-pretend.txt", size=11, peer=real["id"])
            pp.send(t="file_chunk", fid="pretend00001", data="aGVsbG8gcGhvbmU=", peer=real["id"])
            pp.send(t="file_end", fid="pretend00001", peer=real["id"])
            check("phone to phone: a file arrives", until(lambda: b"hello phone" in p.adb(
                "shell", "cat", "/sdcard/Download/Orbit/from-pretend.txt", check=False).stdout))
            pp.send(t="file_begin", fid="pretend00002", name="too-big.txt", size=10 ** 11, peer=real["id"])
            pp.send(t="file_chunk", fid="pretend00002", data="aGVsbG8=", peer=real["id"])
            pp.send(t="file_end", fid="pretend00002", peer=real["id"])
            time.sleep(3)
            check("phone to phone: a file over 4 GB is refused",
                  b"too-big" not in p.adb("shell", "ls", "/sdcard/Download/Orbit/", check=False).stdout)
            ring_from_chip("Pretend phone")
            check("phone to phone: tapping Ring in the app rings the other", until(
                lambda: any(a["t"] == "ring" and a.get("from") == real["id"] for a in pp.asked), 15))
            direct(d)
            check("strangers: only a few at once, and dropped when they don't log in", strangers())
            check("computers: the phone pairs with a second one and can switch back", second_computer(d))
            check("computers: one on another network pairs with its QR, through the core", far_computer(d))
            crash = p.adb("logcat", "-d", "-b", "crash", text=True).stdout
            check("the app never crashed", p.PKG not in crash)
        finally:
            svc.terminate()
            rest = svc.communicate()[0]
            if len(results) < 55 or not all(results):
                log.seek(0)
                print("--- service\n" + rest[-3000:] + log.read()[-3000:])
                print("--- phone's screen\n" + " | ".join(re.findall(r'text="([^"]+)"', p.screen_text())))
                print("--- phone's log\n" + p.adb("logcat", "-d", "-t", "60", "*:E", text=True, check=False).stdout[-5000:])
                print("--- the app's own log\n" + p.adb("logcat", "-d", "-s", "OrbitLink:I", "OrbitCore:I", text=True, check=False).stdout[-6000:])
            control(False)
    return 0 if all(results) else 1


if __name__ == "__main__":
    service() if sys.argv[1:] == ["_service"] else sys.exit(main())
