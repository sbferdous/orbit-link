#!/usr/bin/env python3
"""orbit-link from the terminal: talks to the running service (orbitd) like the window does.

  orbit-link status              is the phone connected, its battery, Caffeine Mode
  orbit-link send FILE...        send files to the phone (they land in its Downloads)
  orbit-link clip [TEXT]         put text on the phone's clipboard (no TEXT: read it from stdin)
  orbit-link ring                find my phone: ring it for up to 45 s
  orbit-link ring stop           stop ringing
  orbit-link caffeine on|off     keep the laptop awake with the lid closed, or not

Exit status: 0 done, 1 the phone or the service said no, 2 wrong usage.
"""
import json
import os
import socket
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))  # python -I leaves the script's folder out
import place  # noqa: E402
SOCK = place.SOCK


class Link:
    def __init__(self, path=SOCK):
        self.s = place.dial(path)
        self.f = self.s.makefile("rw")
        self.snapshot = json.loads(self.f.readline())  # the service greets with its current state
        self.n = 0

    def ask(self, m):
        """Send one request; wait for its reply (the service also pushes live updates on the same line)."""
        self.n += 1
        self.f.write(json.dumps({**m, "id": self.n}) + "\n")
        self.f.flush()
        while line := self.f.readline():
            r = json.loads(line)
            if r.get("id") == self.n:
                return r
        return {"ok": False, "msg": "The Orbit Link service closed the connection"}


def run(args, link, out=print):
    """One command; returns the exit status."""
    cmd, rest = (args[0], args[1:]) if args else ("", [])
    say = lambda r, done: (out(done) or 0) if r.get("ok") else (out(r.get("msg") or "The phone couldn't do that") or 1)
    if cmd == "status":
        s, info = link.snapshot, link.snapshot.get("info") or {}
        if not s.get("online"):
            out("Phone: not connected")
        else:
            bat = info.get("battery", -1)
            out(f"Phone: {s.get('name') or 'connected'}" + (f", {bat}%" + (" charging" if info.get("charging") else "")
                                                             if bat >= 0 else "") + (f" ({s['ip']})" if s.get("ip") else ""))
        out("Caffeine Mode: " + ("on" if s.get("awake") else "off"))
        return 0
    if cmd == "send" and rest:
        bad = 0
        for p in rest:
            if not os.path.isfile(p):
                out(f"{p}: no such file")
                bad = 1
                continue
            bad |= say(link.ask({"t": "send_file", "path": os.path.abspath(p)}), f"Sent {os.path.basename(p)}")
        return bad
    if cmd == "clip":
        text = " ".join(rest) if rest else sys.stdin.read()
        if not text.strip():
            out("Nothing to put on the clipboard")
            return 2
        return say(link.ask({"t": "clip_set", "text": text}), "On the phone's clipboard")
    if cmd == "ring" and rest in ([], ["stop"]):
        if rest:
            return say(link.ask({"t": "ring_stop"}), "Stopped ringing")
        return say(link.ask({"t": "ring"}), "Ringing the phone for up to 45 s (orbit-link ring stop)")
    if cmd == "caffeine" and rest in (["on"], ["off"]):
        on = rest == ["on"]
        return say(link.ask({"t": "awake", "on": on}), "Caffeine Mode " + ("on" if on else "off"))
    out(__doc__.split("\n\n")[1])
    return 2


def main(args):
    if not args or args[0] in ("-h", "--help", "help"):
        print(__doc__.strip())
        return 0 if args else 2
    try:
        link = Link()
    except OSError:
        print("The Orbit Link service isn't running. Start it with: systemctl --user start orbit-link", file=sys.stderr)
        return 1
    return run(args, link)


def selftest():
    import tempfile
    import threading
    path = os.path.join(tempfile.mkdtemp(), "s")
    if place.WIN:
        srv = socket.create_server(("127.0.0.1", 0))
        with open(path, "w") as f:
            f.write(f"{srv.getsockname()[1]} hush")
    else:
        srv = socket.socket(socket.AF_UNIX)
        srv.bind(path)
        srv.listen(1)
    seen = []

    def service():
        c, _ = srv.accept()
        f = c.makefile("rw")
        assert not place.WIN or f.readline() == "hush\n"  # the secret comes first there
        f.write(json.dumps({"t": "snapshot", "online": True, "name": "Pixel", "ip": "", "info": {"battery": 50},
                            "awake": False}) + "\n")
        f.flush()
        while line := f.readline():
            m = json.loads(line)
            seen.append(m)
            f.write(json.dumps({"t": "phone", "info": {}}) + "\n")  # a live update in between must be skipped
            f.write(json.dumps({"id": m["id"], "ok": m["t"] != "ring_stop", "msg": "not ringing"}) + "\n")
            f.flush()

    threading.Thread(target=service, daemon=True).start()
    link, lines = Link(path), []
    assert run(["status"], link, lines.append) == 0 and lines[0] == "Phone: Pixel, 50%", lines
    assert run(["send", __file__], link, lines.append) == 0 and seen[-1]["path"] == os.path.abspath(__file__)
    assert run(["send", "/no/such"], link, lines.append) == 1
    assert run(["ring", "stop"], link, lines.append) == 1 and lines[-1] == "not ringing"
    assert run(["caffeine", "on"], link, lines.append) == 0 and seen[-1]["t"] == "awake" and seen[-1]["on"] is True
    assert run(["clip", "hi"], link, lines.append) == 0 and seen[-1]["text"] == "hi"
    assert run(["ring", "loud"], link, lines.append) == 2
    print("cli selftest ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--selftest"]:
        selftest()
    else:
        sys.exit(main(sys.argv[1:]))
