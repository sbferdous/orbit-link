#!/usr/bin/env python3
"""The Linux service on the Rust core, no emulator: a pretend phone pairs the old way (WebSocket and code), is moved
onto the core by itself, then reaches the service through a core tunnel and uses it the same way.

  make core && python3 tools/core_desktop.py
  python3 tools/core_desktop.py --rust service/target/release/orbit-link-service    the Windows service instead

The service runs in a folder of its own, on side ports: nothing touches this desktop or a running Orbit Link."""
import asyncio
import json
import os
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "desktop"))
PORT = 57471


def main():
    sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles default to cp1252, which has no ✓
    import orbit_core as oc
    import websockets
    results = []

    def check(name, ok):
        results.append(bool(ok))
        print("✓" if ok else "✗", name, flush=True)
        return ok

    with tempfile.TemporaryDirectory(prefix="orbit-core-desktop-", ignore_cleanup_errors=True) as d:  # Windows: files in use
        os.makedirs(d + "/run", 0o700)
        env = {**os.environ, "HOME": d, "XDG_RUNTIME_DIR": d + "/run", "XDG_CONFIG_HOME": d + "/cfg", "E2E_PORT": str(PORT),
               "E2E_CODE": "CORE42"}
        log = open(d + "/service.log", "w+")
        rust = sys.argv[2] if sys.argv[1:2] == ["--rust"] else None
        devices = d + "/cfg/orbit/devices.json"
        if rust:  # the Windows service (it builds and runs on Linux too)
            env.update(ORBIT_CONFIG=d + "/cfg/orbit", ORBIT_PORT=str(PORT), USERPROFILE=d)
            link = subprocess.run([rust, "--pair"], env=env, capture_output=True, text=True).stdout
            code = link.split("&c=")[1].split("&")[0]
            svc = subprocess.Popen([rust, "--headless"], env=env, stdout=log, stderr=subprocess.STDOUT, text=True)
        else:
            code = "CORE42"
            svc = subprocess.Popen([sys.executable, os.path.join(ROOT, "tools/e2e.py"), "_service"], env=env,
                                   stdout=subprocess.PIPE, stderr=log, text=True)
            svc.stdout.readline()  # its pairing link
        end = time.time() + 60  # up once it answers (a run just before may still hold the port)
        while time.time() < end:
            try:
                socket.create_connection(("127.0.0.1", PORT), 1).close()
                break
            except OSError:
                time.sleep(0.3)
        try:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE

            class Phone(oc.Platform):
                def handle(self, frm, request): return json.dumps({"ok": True})
                def event(self, frm, event): pass
                def ask(self, frm, cap): return True
                def confirm(self, name, kind): return True
                def file(self, frm, name, path): pass
                def progress(self, t, done, total): pass
                def changed(self): pass
                def tunnel(self, frm, tunnel): tunnel.end()

            class Heard(oc.TunnelListener):
                def __init__(self): self.got, self.done = [], threading.Event()
                def text(self, text): self.got.append(json.loads(text))
                def bytes(self, data): pass
                def closed(self, failed): self.done.set()

            async def run():
                phone = await oc.start_node(d + "/phone", d + "/phone/inbox", oc.Info(name="Pretend phone", kind="phone",
                                                                                    os="android"), [], False, Phone())
                url = f"wss://127.0.0.1:{PORT}/"
                async with websockets.connect(url, ssl=ctx) as w:
                    await w.send(json.dumps({"t": "pair", "code": code, "name": "Pretend phone"}))
                    token = json.loads(await w.recv())["token"]
                async with websockets.connect(url, ssl=ctx) as w:
                    await w.send(json.dumps({"t": "hello", "token": token, "core": phone.id()}))
                    hello = json.loads(await w.recv())
                check("an old pairing is offered the core (a private code)", hello.get("ok") and hello.get("core", "").startswith("orbit://join"))
                laptop = await phone.join(hello["core"])
                check("the phone joins the computer's devices with it, no question asked", laptop == hello.get("core_id"))
                # a stranger who somehow got the code can't reuse it
                other = await oc.start_node(d + "/other", d + "/other/inbox", oc.Info(name="x", kind="phone", os="android"), [], False, Phone())
                try:
                    await other.join(hello["core"])
                    check("the private code works once", False)
                except oc.OrbitError:
                    check("the private code works once", True)
                await other.stop()

                heard = Heard()
                t = await phone.open_tunnel(laptop, heard)
                t.send_text(json.dumps({"t": "hello", "token": token, "bin": True, "core": phone.id()}))
                t.send_text(json.dumps({"t": "stats", "id": 1}))
                t.send_text(json.dumps({"t": "notes", "id": 2}))
                end = time.time() + 20
                while time.time() < end and not any(m.get("id") == 2 for m in heard.got):
                    await asyncio.sleep(0.2)
                answered = {m.get("id") for m in heard.got}
                check("the tunnel says hello like the WebSocket did", any(m.get("ok") and "host" in m and "id" not in m for m in heard.got))
                check("the computer answers through it (its stats, the notes)", {1, 2} <= answered
                      or print("    heard:", [str(m)[:120] for m in heard.got]))
                r = json.loads(await phone.request(laptop, json.dumps({"t": "stats"})))
                check("plain requests over the core reach the same service", r.get("t") == "stats")
                t.end()
                await asyncio.sleep(1)

                # a tablet that joined through the phone is one of my devices, but not the computer's paired phone
                tablet = await oc.start_node(d + "/tablet", d + "/tablet/inbox", oc.Info(name="Tablet", kind="tablet",
                                                                                       os="android"), [], False, Phone())
                await tablet.join(phone.pair_link())
                end = time.time() + 20
                while time.time() < end and not any(x.id == laptop for x in tablet.devices()):
                    await asyncio.sleep(0.5)
                st = json.loads(await tablet.request(laptop, json.dumps({"t": "stats"})))
                top = json.loads(await tablet.request(laptop, json.dumps({"t": "top"})))
                check("another of my devices gets the harmless things, not the rest", st.get("t") == "stats"
                      and top.get("ok") is False)
                # the paired phone claims to be the tablet: it must not hand the tablet its rights
                async with websockets.connect(url, ssl=ctx) as w:
                    await w.send(json.dumps({"t": "hello", "token": token, "core": tablet.id()}))
                    await w.recv()
                top = json.loads(await tablet.request(laptop, json.dumps({"t": "top"})))
                check("a phone can't lend its rights by claiming another device's id", top.get("ok") is False)
                await tablet.stop()

                if not rust:  # a phone on another network: the QR's core link, then the QR's code inside a tunnel
                    s = socket.socket(socket.AF_UNIX)
                    s.connect(d + "/run/orbit/orbitd.sock")
                    f = s.makefile()
                    f.readline()  # the window's first snapshot

                    def ask(i, **m):
                        s.sendall((json.dumps({**m, "id": i}) + "\n").encode())
                        while (r := json.loads(f.readline())).get("id") != i:
                            pass
                        return r
                    check("at home the computer's code names no server", ask(1, t="core_link").get("link") == "")
                    check("Away from home can be switched on while it runs", ask(2, t="away", on=True).get("on") is True)
                    link = ask(3, t="core_link").get("link", "")
                    s.close()
                    with open(d + "/cfg/orbit/pairing.json", "w") as pf:
                        json.dump({"code": "FARPH2", "expires": time.time() + 300, "fails": 0}, pf)
                    far = await oc.start_node(d + "/far", d + "/far/inbox", oc.Info(name="Far phone", kind="phone",
                                                                                 os="android"), [], True, Phone())
                    lap = await far.join(link)  # the computer's owner says yes (the test answers for them)
                    got = Heard()
                    t3 = await far.open_tunnel(lap, got)
                    t3.send_text(json.dumps({"t": "pair", "code": "FARPH2", "name": "Far phone"}))
                    await asyncio.to_thread(got.done.wait, 15)
                    tok = next((m.get("token") for m in got.got if m.get("t") == "paired"), None)
                    again = Heard()
                    t4 = await far.open_tunnel(lap, again)
                    t4.send_text(json.dumps({"t": "hello", "token": tok, "core": far.id()}))
                    t4.send_text(json.dumps({"t": "stats", "id": 7}))
                    end = time.time() + 15
                    while time.time() < end and not any(m.get("id") == 7 for m in again.got):
                        await asyncio.sleep(0.2)
                    check("a phone on another network pairs with the QR (core link, then the code in a tunnel)",
                          tok and any(m.get("id") == 7 for m in again.got))
                    t4.end()
                    await far.stop()

                # removed in the computer's window: the tunnel's hello is refused, and the core forgets the phone
                with open(devices, "w") as f:
                    json.dump({}, f)
                heard2 = Heard()
                try:
                    t2 = await phone.open_tunnel(laptop, heard2)
                    t2.send_text(json.dumps({"t": "hello", "token": token}))
                    refused = await asyncio.to_thread(heard2.done.wait, 15)
                except oc.OrbitError:
                    refused = True
                check("a phone removed on the computer can't come back through the core", refused)
                await phone.stop()

            asyncio.run(run())
        finally:
            svc.terminate()
            svc.communicate()
            if not all(results):
                log.seek(0)
                print("--- service\n" + log.read()[-4000:])
    return 0 if results and all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
