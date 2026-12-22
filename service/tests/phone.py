#!/usr/bin/env python3
"""A fake phone against the Rust service, on side ports with its own config and home:
pairing, hello, notes, stats, files both ways (binary), browsing, and that nothing escapes home.
    python3 service/tests/phone.py path/to/orbit-link-service"""
import asyncio, base64, hashlib, json, os, socket, ssl, subprocess, sys, tempfile, time

import websockets

BIN = os.path.abspath(sys.argv[1])
PORT = 48391


async def main():
    d = tempfile.mkdtemp(prefix="orbit-svc-")
    env = {**os.environ, "ORBIT_CONFIG": d + "/cfg", "ORBIT_PORT": str(PORT), "HOME": d, "USERPROFILE": d}
    pair = subprocess.run([BIN, "--pair"], env=env, capture_output=True, text=True).stdout.strip()
    q = dict(kv.split("=", 1) for kv in pair.split("?", 1)[1].split("&"))
    svc = subprocess.Popen([BIN, "--headless"], env=env)
    try:
        await asyncio.sleep(0.6)
        ctx = ssl.create_default_context()
        ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
        url = f"wss://127.0.0.1:{PORT}/"
        async with websockets.connect(url, ssl=ctx) as ws:  # pin check: the cert's hash is the QR's fingerprint
            der = ws.transport.get_extra_info("ssl_object").getpeercert(binary_form=True)
            assert hashlib.sha256(der).hexdigest() == q["f"], "fingerprint differs from the QR"
            await ws.send(json.dumps({"t": "pair", "code": "WRONG1", "name": "Test"}))
            assert json.loads(await ws.recv())["ok"] is False
        async with websockets.connect(url, ssl=ctx) as ws:
            await ws.send(json.dumps({"t": "pair", "code": q["c"], "name": "Test"}))
            r = json.loads(await ws.recv())
            assert r["ok"] and r["token"], r
            token = r["token"]
        async with websockets.connect(url, ssl=ctx) as ws:
            await ws.send(json.dumps({"t": "hello", "token": "nope"}))
            assert json.loads(await ws.recv())["ok"] is False
        async with websockets.connect(url, ssl=ctx, max_size=None) as ws:
            await ws.send(json.dumps({"t": "hello", "token": token, "bin": True}))
            r = json.loads(await ws.recv())
            assert r["ok"] and r["bin"], r

            async def ask(m, want=None):
                await ws.send(json.dumps(m))
                while True:
                    x = await ws.recv()
                    if isinstance(x, str) and (want is None or json.loads(x).get("id") == want):
                        return json.loads(x)

            assert (await ask({"t": "ping"}))["t"] == "pong"
            s = await ask({"t": "stats", "id": 1}, 1)
            assert s["t"] == "stats" and "cpu" in s and s["mem"]["total_gb"] > 0, s
            assert (await ask({"t": "top", "id": 2}, 2))["procs"]
            n = await ask({"t": "note_save", "note": {"text": "milk"}, "id": 3}, 3)
            assert n["notes"][0]["text"] == "milk"
            # a checklist note, then an older phone ticking it (id, text, done only): the list must survive
            n = await ask({"t": "note_save", "id": 30, "note": {"title": "Shop", "items": [{"text": "eggs"}],
                                                                  "remind": 1900000000}}, 30)
            nid = n["notes"][0]["id"]
            n = await ask({"t": "note_save", "id": 31, "note": {"id": nid, "text": "", "done": True}}, 31)
            got = next(x for x in n["notes"] if x["id"] == nid)
            assert got["done"] and got["title"] == "Shop" and got["items"] == [{"text": "eggs", "done": False}], got
            assert got["remind"] == 1900000000 and not got["reminded"], got
            assert (await ask({"t": "volume", "id": 4}, 4))["ok"] is False  # unknown here: answered, not ignored
            # phone -> laptop: a folder file, binary chunks
            os.makedirs(d + "/Docs")
            await ws.send(json.dumps({"t": "file_begin", "fid": "aaaaaaaaaaaa", "name": "p.jpg", "size": 10,
                                      "dir": "Trip/../day1", "to": d + "/Docs"}))
            await ws.send(b"aaaaaaaaaaaa01234")
            await ws.send(b"aaaaaaaaaaaa56789")
            await ws.send(json.dumps({"t": "file_end", "fid": "aaaaaaaaaaaa"}))
            await ask({"t": "ping"})
            assert open(d + "/Docs/Trip/day1/p.jpg").read() == "0123456789"
            # base64 chunks still work (old phones)
            await ws.send(json.dumps({"t": "file_begin", "fid": "b1", "name": "../../evil.txt", "size": 3}))
            await ws.send(json.dumps({"t": "file_chunk", "fid": "b1", "data": base64.b64encode(b"abc").decode()}))
            await ws.send(json.dumps({"t": "file_end", "fid": "b1"}))
            await ask({"t": "ping"})
            assert open(d + "/Downloads/Orbit/evil.txt").read() == "abc"
            # the phone's photo backup: into Pictures, whatever "to" says
            await ws.send(json.dumps({"t": "file_begin", "fid": "cccccccccccc", "name": "IMG_1.jpg", "size": 3,
                                      "backup": True, "dir": "Orbit backup/Pixel 8/2026-12", "to": d + "/Docs"}))
            await ws.send(b"ccccccccccccxyz")
            await ws.send(json.dumps({"t": "file_end", "fid": "cccccccccccc"}))
            assert (await ask({"t": "file_saved", "fid": "cccccccccccc", "id": 11}, 11))["ok"] is True
            assert open(d + "/Pictures/Orbit backup/Pixel 8/2026-12/IMG_1.jpg").read() == "xyz"
            # sent again (favourited on the phone): it replaces itself, no "IMG_1 (1).jpg"
            await ws.send(json.dumps({"t": "file_begin", "fid": "dddddddddddd", "name": "IMG_1.jpg", "size": 3,
                                      "backup": True, "dir": "Orbit backup/Pixel 8/2026-12"}))
            await ws.send(b"ddddddddddddxyz")
            await ws.send(json.dumps({"t": "file_end", "fid": "dddddddddddd"}))
            assert (await ask({"t": "file_saved", "fid": "dddddddddddd", "id": 12}, 12))["ok"] is True
            assert os.listdir(d + "/Pictures/Orbit backup/Pixel 8/2026-12") == ["IMG_1.jpg"]
            # thrown away (bigger than it said): the phone hears "not saved" and doesn't count it as done
            await ws.send(json.dumps({"t": "file_begin", "fid": "eeeeeeeeeeee", "name": "IMG_2.jpg", "size": 2,
                                      "backup": True, "dir": "Orbit backup/Pixel 8/2026-12"}))
            await ws.send(b"eeeeeeeeeeeexyz")
            await ws.send(json.dumps({"t": "file_end", "fid": "eeeeeeeeeeee"}))
            assert (await ask({"t": "file_saved", "fid": "eeeeeeeeeeee", "id": 13}, 13))["ok"] is False
            # browse + pull, and nothing outside home
            r = await ask({"t": "lfiles", "path": d + "/Docs", "id": 5}, 5)
            assert [i["name"] for i in r["items"]] == ["Trip"], r
            assert (await ask({"t": "lfiles", "path": "/etc", "id": 6}, 6))["path"] == os.path.realpath(d).replace("\\", "/")
            r = await ask({"t": "lpull", "paths": [d + "/Docs/Trip", "/etc/passwd"], "id": 7}, 7)
            assert r["ok"] and r["n"] == 1, r
            got = []
            while not got or not (isinstance(got[-1], str) and json.loads(got[-1])["t"] == "file_end"):
                got.append(await ws.recv())
            begin = json.loads(got[0])
            assert begin["name"] == "p.jpg" and begin["dir"] == "Trip/day1" and begin["quiet"], begin
            assert got[1] == begin["fid"].encode() + b"0123456789"
        print("service fake-phone test ok")
    finally:
        svc.terminate()
        svc.wait()


asyncio.run(main())
