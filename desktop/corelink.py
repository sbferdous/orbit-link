"""This computer on the Rust core (core/): one of the user's devices, found by its key from anywhere (same Wi-Fi,
across the internet, or through a relay), with no port, address or certificate to set up.

Phones reach the service through a core tunnel that speaks exactly what the WebSocket spoke, so Server.handler
answers it unchanged (and still checks the phone's token). An already-paired phone moves over by itself: its
hello says its core id, and the answer carries a private one-time code (trusted_link) to join with.

Optional: without the built core (make core) the service runs as before."""
import asyncio
import json
import os
import shutil
import subprocess
import sys

try:
    import orbit_core as oc  # built next to this file by `make core`
except (ImportError, OSError):
    oc = None

LINKED = "core-phones.json"  # core id → the token hash of the phone that proved (in a tunnel) it holds that token
# what a device in my group that isn't a paired phone may ask this computer (a tablet that joined via a phone)
HARMLESS = {"ping", "stats", "media"}

# what this computer offers other devices (core/CAPABILITIES.md)
CAPS = ["computer.use", "stats.read", "media.control", "volume.set", "brightness.set", "awake.keep", "apps.list",
        "apps.launch", "files.browse", "commands.run", "process.manage", "notes.sync", "look"]


def ask_owner(title, text, yes, no="Don't allow", seconds=55):
    """A notification with two buttons; True only for a clear yes."""
    if sys.platform == "win32":
        import winhost
        return winhost.ask_owner(title, text, yes, no, seconds)
    if not shutil.which("notify-send"):
        return None
    try:
        r = subprocess.run(["notify-send", "-a", "Orbit Link", "-u", "critical", "-w", "-A", f"yes={yes}", "-A", f"no={no}",
                            "-i", "io.github.sbferdous.OrbitLink", title, text], capture_output=True, text=True, timeout=seconds)
        return {"yes": True, "no": False}.get(r.stdout.strip())
    except (OSError, subprocess.TimeoutExpired):
        return None


class TunnelSocket(oc.TunnelListener if oc else object):
    """A core tunnel dressed as the websockets connection Server.handler expects."""

    def __init__(self, loop, closed_error):
        self.loop, self.q, self.tunnel, self.err = loop, asyncio.Queue(64), None, closed_error
        self.remote_address = ("", 0)
        self.done = False
        self.frm = None  # the core device it came from

    # from the core, on the tunnel's own reader thread: waiting here holds back the phone (a full queue)
    def _put(self, m):
        if self.done:
            return
        try:
            fut = asyncio.run_coroutine_threadsafe(self.q.put(m), self.loop)
        except RuntimeError:  # the service is stopping
            return
        while True:
            try:
                return fut.result(1)
            except TimeoutError:
                if self.done:  # nobody reads any more: don't hold the tunnel's thread
                    return fut.cancel()

    def text(self, text):
        self._put(text)

    def bytes(self, data):
        self._put(bytes(data))

    def closed(self, failed):
        self._put(None)

    # what the service uses
    def __aiter__(self):
        return self

    async def __anext__(self):
        m = await self.q.get()
        if m is None:
            self.done = True
            raise StopAsyncIteration
        return m

    async def send(self, m):
        ok = self.tunnel.send_text(m) if isinstance(m, str) else self.tunnel.send_bytes(m)
        if not ok:  # it ended: whoever reads it stops too, so the phone isn't listed on a dead link
            await self.close()
            raise self.err(None, None)
        while self.tunnel.queued() > 4 << 20:  # like a WebSocket's write buffer: a big sender waits
            await asyncio.sleep(0.01)

    async def close(self, code=1000, reason=""):
        self.done = True
        while not self.q.empty():  # a reader waiting to add one more gets in, and then stops
            self.q.get_nowait()
        self.q.put_nowait(None)  # and the service's reader of it ends (closed() won't add this once done)
        self.tunnel.end()


class Bridge(oc.Platform if oc else object):
    """What the core asks of this computer. Called on the core's threads: work hops onto the service's loop."""

    def __init__(self, server, loop, conf_dir, closed_error):
        self.server, self.loop, self.err = server, loop, closed_error
        self.linked_path = os.path.join(conf_dir, LINKED)
        self.node = None
        self.socks = set()  # open tunnels, ended when their phone is removed in the window
        self.given = {}  # token hash → when it last got a private code (one per 5 minutes)

    def run(self, coro, timeout=55):
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout)

    def name_of(self, frm):
        return next((d.name for d in self.node.devices() if d.id == frm), "A device") if self.node else "A device"

    def linked(self):
        try:
            with open(self.linked_path) as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def proved(self, core_id, token_hash):
        """A tunnel from `core_id` said hello with a valid token: that device is the paired phone."""
        m = self.linked()
        m[core_id] = token_hash
        tmp = self.linked_path + ".tmp"
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            json.dump(m, f)
        os.replace(tmp, self.linked_path)

    def still_paired(self, frm):
        """A phone that moved over keeps its rights while its pairing lasts; removed in the window, it's removed
        from the core too (so it can't even ask for the battery)."""
        h = self.linked().get(frm)
        if h is None:
            return None
        if h in self.server.paired_hashes():
            return True
        if self.node:
            self.node.remove(frm)
        return False

    # ---- the core's questions ----
    def handle(self, frm, request):
        m = json.loads(request)
        paired = self.still_paired(frm)
        if paired is False:
            return json.dumps({"ok": False, "error": "not paired any more"})
        if paired is None and m.get("t") not in HARMLESS:  # shortcut: per-device choices come in step 4
            return json.dumps({"ok": False, "error": "only a phone paired with this computer may do that"})
        if m.get("t") in ("lpull", "subscribe", "unsubscribe"):  # these answer over the tunnel only
            return json.dumps({"ok": False, "error": "use the computer link for that"})
        try:
            r = self.run(self.server.dispatch(m.get("t"), m, None))
        except Exception as e:  # noqa: BLE001 -- one bad request must not hurt the core's thread
            return json.dumps({"ok": False, "error": str(e)})
        return json.dumps(r if r is not None else {"ok": False, "error": "not on this computer"})

    def event(self, frm, event):
        pass  # shortcut: phones' events (notifications, what's playing) still come over the tunnel; step 4 moves them

    def ask(self, frm, capability):
        known = self.still_paired(frm)
        if known is not None:
            return known  # paired the old way: it had everything already
        words = {"computer.use": "use this computer (mouse, keyboard, files and commands)"}.get(capability, capability)
        name = self.name_of(frm)
        return ask_owner(f"Allow {name}?", f"{name} wants to {words}.", "Allow")

    def confirm(self, name, kind):
        return bool(ask_owner(f"Add {name}?", f"{name} ({kind}) scanned this computer's code. Only say yes if it's yours.", "Add",
                              "Cancel"))

    def file(self, frm, name, path):
        if self.still_paired(frm) is False:
            return os.remove(path)
        try:
            self.run(self.server.received(self.name_of(frm), name, path))
        except Exception as e:  # noqa: BLE001
            print(f"orbitd: core file: {e!r}", flush=True)

    def progress(self, transfer, done, total):
        pass

    def changed(self):
        pass

    def tunnel(self, frm, tunnel):
        if self.still_paired(frm) is False:
            return tunnel.end()
        print(f"orbitd: {self.name_of(frm)} came over the core", file=sys.stderr, flush=True)
        sock = TunnelSocket(self.loop, self.err)
        sock.tunnel, sock.frm = tunnel, frm
        tunnel.listen(sock)

        async def serve():
            self.socks.add(sock)
            try:
                await self.server.handler(sock)
            finally:
                self.socks.discard(sock)
                await sock.close()  # a WebSocket closes when its handler returns; a tunnel has to be told
        self.loop.call_soon_threadsafe(lambda: asyncio.ensure_future(serve()))


async def start(server, conf_dir, info, closed_error, away=False):
    """The core for this computer, or None when it isn't built. Its key and group live in conf_dir/core."""
    if oc is None:
        return None
    bridge = Bridge(server, asyncio.get_running_loop(), conf_dir, closed_error)
    home = os.path.join(conf_dir, "core")
    os.makedirs(home, mode=0o700, exist_ok=True)
    # away: reachable from other networks, through iroh's public servers. Off unless the user turns it on (Settings)
    node = await oc.start_node(home, os.path.join(home, "inbox"), oc.Info(**info), CAPS, away, bridge)
    bridge.node = node
    node.connect_all()
    bridge.sweeper = asyncio.create_task(sweep(bridge, os.path.join(conf_dir, "devices.json")))
    return node, bridge


async def stop(core):
    node, bridge = core
    bridge.sweeper.cancel()
    for s in list(bridge.socks):
        await s.close()
    await node.stop()


async def sweep(bridge, devices):
    """Phones removed in the window: out of the core group too, and their open tunnels end."""
    seen = None
    while True:
        await asyncio.sleep(5)
        try:
            now = os.path.getmtime(devices)
        except OSError:
            now = 0
        if now == seen:
            continue
        seen = now
        for cid in list(bridge.linked()):
            if bridge.still_paired(cid) is False:
                for s in [s for s in bridge.socks if s.frm == cid]:
                    await s.close()
