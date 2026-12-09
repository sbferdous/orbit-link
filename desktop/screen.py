#!/usr/bin/env python3
"""Phone as a second screen: a virtual (headless) output on the compositor, streamed by wayvnc.

    screen.py on [WIDTHxHEIGHT]   create the output at the phone's size and start streaming
    screen.py view                stream the laptop's own screen to the phone instead (works with the lid closed)
    screen.py app WxH SCALE ID    open laptop app ID (a .desktop id) on a screen of its own, the phone's exact size
    screen.py off                 stop streaming and remove the output
    screen.py status              print {"on", "port", "user", "password", "output", "size", "layout"} as JSON
    screen.py layout SIDE ORIENT TEXT   where the phone sits (left/right/top/bottom), portrait/landscape, S/M/L;
                                  saved, and applied at once while the screen is on

The stream runs as the transient user unit orbit-screen, so there is only ever one, and only while it's on.
It needs a password (VeNCrypt over TLS with Orbit's own certificate)."""
import glob
import json
import os
import secrets
import shutil
import subprocess
import sys

CONF_DIR = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")), "orbit")
STATE = os.path.join(CONF_DIR, "screen.json")
VNC_CONF = os.path.join(CONF_DIR, "wayvnc.conf")
TLS_DIR = os.path.join(CONF_DIR, "tls")
LAYOUT = os.path.join(CONF_DIR, "screen-layout.json")
UNIT = "orbit-screen"
PORT = 47393
USER = "orbit"


def sh(*argv):
    p = subprocess.run(argv, capture_output=True, text=True, timeout=15)
    return p.returncode == 0, (p.stdout + p.stderr).strip()


def parse_size(s, default=(2400, 1080)):
    """'2400x1080' -> (2400, 1080). Portrait stays portrait: tall screens suit logs."""
    try:
        w, h = (int(v) for v in s.lower().split("x"))
    except (AttributeError, ValueError):
        return default
    if not (320 <= min(w, h) and max(w, h) <= 7680):
        return default
    return w, h


SIDES = ("left", "right", "top", "bottom")
SCALES = {"S": 1.5, "M": 2, "L": 2.5}  # bigger text = higher scale = fewer, larger pixels
DEFAULT_LAYOUT = {"side": "right", "portrait": False, "text": "M"}


def clean_layout(d):
    d = d if isinstance(d, dict) else {}
    return {"side": d.get("side") if d.get("side") in SIDES else "right", "portrait": bool(d.get("portrait")),
            "text": d.get("text") if d.get("text") in SCALES else "M"}


def load_layout():
    try:
        with open(LAYOUT) as f:
            return clean_layout(json.load(f))
    except (OSError, ValueError):
        return dict(DEFAULT_LAYOUT)


def oriented(size, portrait):
    w, h = size
    return (min(w, h), max(w, h)) if portrait else (max(w, h), min(w, h))


def place(main, phone, side):
    """main=(w,h) and phone=(w,h) in logical px -> (main_xy, phone_xy), centred on the shared edge, all >= 0."""
    mw, mh = main
    pw, ph = phone
    if side in ("left", "right"):
        top = max(mh, ph)
        my, py = (top - mh) // 2, (top - ph) // 2
        return ((pw, my), (0, py)) if side == "left" else ((0, my), (mw, py))
    left = max(mw, pw)
    mx, px = (left - mw) // 2, (left - pw) // 2
    return ((mx, ph), (px, 0)) if side == "top" else ((mx, 0), (px, mh))


def outputs():
    ok, out = sh("wlr-randr", "--json")
    return {o["name"] for o in json.loads(out)} if ok else set()


def logical(o):
    """wlr-randr JSON output -> its logical (w, h): current mode / scale, swapped when rotated."""
    m = next((m for m in o.get("modes", []) if m.get("current")), None)
    if not m:
        return None
    w, h = m["width"] / (o.get("scale") or 1), m["height"] / (o.get("scale") or 1)
    if o.get("transform") in ("90", "270", "flipped-90", "flipped-270"):
        w, h = h, w
    return round(w), round(h)


def arrange(name, size, layout):
    """Set the phone output's mode/scale and put it beside the laptop's main screen."""
    w, h = size
    sh("wlr-randr", "--output", name, "--custom-mode", f"{w}x{h}", "--scale", str(SCALES[layout["text"]]))
    ok, out = sh("wlr-randr", "--json")
    if not ok:
        return
    outs = json.loads(out)
    phone = next((o for o in outs if o["name"] == name), None)
    mains = [o for o in outs if o["name"] != name and o.get("enabled") and not o["name"].startswith("HEADLESS")]
    main = next((o for o in mains if o["name"].startswith(("eDP", "LVDS", "DSI"))), mains[0] if mains else None)
    if not phone or not main or not logical(phone) or not logical(main):
        return
    (mx, my), (px, py) = place(logical(main), logical(phone), layout["side"])
    sh("wlr-randr", "--output", main["name"], "--pos", f"{mx},{my}")
    sh("wlr-randr", "--output", name, "--pos", f"{px},{py}")


def compositor():
    if shutil.which("mmsg") and sh("mmsg", "get", "version")[0]:
        return "mango"
    if os.environ.get("SWAYSOCK"):
        return "sway"
    if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        return "hyprland"
    return None


def active():
    return sh("systemctl", "--user", "is-active", "--quiet", UNIT)[0]


def status():
    st = {}
    try:
        with open(STATE) as f:
            st = json.load(f)
    except (OSError, ValueError):
        pass
    live = active()
    viewing = live and st.get("mode") == "view"
    app = live and st.get("mode") == "app"
    return {"on": live and not viewing and not app, "viewing": viewing, "app": app, "port": PORT, "user": USER,
            "password": st.get("password", "") if live else "", "output": st.get("output", ""),
            "size": st.get("size", ""), "layout": load_layout()}


def session_env():
    """The unit must reach the live compositor: pass the wayland socket that actually exists."""
    rt = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    socks = sorted(p for p in glob.glob(os.path.join(rt, "wayland-*")) if not p.endswith(".lock"))
    wl = os.environ.get("WAYLAND_DISPLAY", "")
    if socks and not os.path.exists(os.path.join(rt, wl or "-")):
        wl = os.path.basename(socks[-1])
    return wl, rt


def start(size):
    if active():
        if status()["viewing"] or status()["app"]:
            raise RuntimeError("The phone is showing the laptop right now; close that first")
        return status()
    if not shutil.which("wayvnc"):
        raise RuntimeError("wayvnc isn't installed (sudo dnf install wayvnc)")
    comp = compositor()
    if not comp:
        raise RuntimeError("This compositor can't make a virtual screen (works on Mango, Sway and Hyprland)")
    layout = load_layout()
    w, h = size = oriented(size, layout["portrait"])
    before = outputs()
    ok, out = {"mango": lambda: sh("mmsg", "dispatch", "create_virtual_output"),
               "sway": lambda: sh("swaymsg", "create_output"),
               "hyprland": lambda: sh("hyprctl", "output", "create", "headless")}[comp]()
    new = sorted(outputs() - before)
    if not ok or not new:
        raise RuntimeError(f"Couldn't create a virtual screen: {out}")
    name = new[0]
    arrange(name, size, layout)
    return serve(name, {"size": f"{w}x{h}", "compositor": comp})


def main_output(outs):
    """The laptop's own screen in wlr-randr JSON: the built-in panel if it's on, else any real enabled output."""
    real = [o for o in outs if o.get("enabled") and not o["name"].startswith(("HEADLESS", "VIRTUAL"))]
    return next((o for o in real if o["name"].startswith(("eDP", "LVDS", "DSI"))), real[0] if real else None)


def view():
    """The laptop's screen on the phone. Mango and most setups keep the panel running with the lid closed
    (Caffeine Mode); where the lid turns it off, a virtual screen stands in so the windows have somewhere to be."""
    st = status()
    if st["viewing"]:
        return st
    if st["on"] or st["app"]:
        raise RuntimeError("The phone is a second screen right now; turn that off first")
    if not shutil.which("wayvnc"):
        raise RuntimeError("wayvnc isn't installed (sudo dnf install wayvnc)")
    ok, out = sh("wlr-randr", "--json")
    main = main_output(json.loads(out)) if ok else None
    if main:
        return serve(main["name"], {"mode": "view", "size": "x".join(map(str, logical(main) or ()))})
    comp = compositor()
    if not comp:
        raise RuntimeError("The laptop's screen is off and this compositor can't make a virtual one")
    before = outputs()
    {"mango": lambda: sh("mmsg", "dispatch", "create_virtual_output"), "sway": lambda: sh("swaymsg", "create_output"),
     "hyprland": lambda: sh("hyprctl", "output", "create", "headless")}[comp]()
    new = sorted(outputs() - before)
    if not new:
        raise RuntimeError("The laptop's screen is off and a virtual one couldn't be made")
    sh("wlr-randr", "--output", new[0], "--custom-mode", "1920x1080", "--scale", "1.25")
    return serve(new[0], {"mode": "view", "size": "1920x1080", "compositor": comp})


def app(size, scale, app_id):
    """A laptop app on the phone, like a phone app: its own virtual screen at the phone's pixel size and density,
    one window filling it (monocle), out of reach of the laptop's own pointer. Open again to add another app."""
    st = status()
    if st["on"] or st["viewing"]:
        raise RuntimeError("The phone is already showing the laptop; close that first")
    if compositor() != "mango":
        raise RuntimeError("Opening laptop apps on the phone works on Mango for now")
    if not st["app"]:
        if not shutil.which("wayvnc"):
            raise RuntimeError("wayvnc isn't installed (sudo dnf install wayvnc)")
        before = outputs()
        ok, out = sh("mmsg", "dispatch", "create_virtual_output")
        new = sorted(outputs() - before)
        if not ok or not new:
            raise RuntimeError(f"Couldn't create a screen for the app: {out}")
        name = new[0]
        w, h = size
        sh("wlr-randr", "--output", name, "--custom-mode", f"{w}x{h}", "--scale", str(scale))
        ok, out = sh("wlr-randr", "--json")
        far = sum((logical(o) or (0, 0))[0] for o in json.loads(out) if o.get("enabled")) + 4000 if ok else 10000
        sh("wlr-randr", "--output", name, "--pos", f"{far},0")  # a gap: the laptop's mouse can't wander in
    else:
        name = st["output"]
    sh("mmsg", "dispatch", f"focusmon,{name}")  # new windows open on the focused screen
    sh("mmsg", "dispatch", "setlayout,monocle")
    # its own scope, no pipes: the app must not hold this script's output open
    ok = subprocess.run(["systemd-run", "--user", "--scope", "--collect", "--quiet", "gtk-launch", app_id],
                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        timeout=15).returncode == 0
    out = "gtk-launch failed"
    if not ok:
        if not st["app"]:
            stop()
        raise RuntimeError(f"Couldn't open the app: {out}")
    if st["app"]:
        return st
    return serve(name, {"mode": "app", "size": f"{size[0]}x{size[1]}", "compositor": "mango"})


def clean_scale(s):
    try:
        v = float(s)
    except (TypeError, ValueError):
        return 2.0
    return min(4.0, max(1.0, round(v * 4) / 4))


def serve(name, state):
    """Stream output `name` with wayvnc (one-time password, TLS) as the orbit-screen unit."""
    password = secrets.token_urlsafe(12)
    os.makedirs(CONF_DIR, exist_ok=True)
    fd = os.open(VNC_CONF, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(f"address=0.0.0.0\nport={PORT}\nenable_auth=true\nusername={USER}\npassword={password}\n"
                f"certificate_file={TLS_DIR}/cert.pem\nprivate_key_file={TLS_DIR}/key.pem\n")
    fd = os.open(STATE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"output": name, "password": password, **state}, f)
    wl, rt = session_env()
    ok, out = sh("systemd-run", "--user", f"--unit={UNIT}", "--collect", "-p", "MemoryMax=300M",
                 "-p", "Nice=5", f"--setenv=WAYLAND_DISPLAY={wl}", f"--setenv=XDG_RUNTIME_DIR={rt}",
                 shutil.which("wayvnc"), "-r", "-C", VNC_CONF, "-o", name)  # -r: cursor drawn into the picture
    if not ok:
        stop()
        raise RuntimeError(f"wayvnc didn't start: {out}")
    listening(PORT)  # answer only once the phone can connect: it dials in straight away
    return status()


def listening(port, seconds=8):
    """Wait until something accepts connections on `port` here; True if it did in time."""
    import socket
    import time
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            socket.create_connection(("127.0.0.1", port), 0.5).close()
            return True
        except OSError:
            time.sleep(0.15)
    return False


def set_layout(side, orient, text):
    layout = clean_layout({"side": side, "portrait": orient == "portrait", "text": text})
    os.makedirs(CONF_DIR, exist_ok=True)
    with open(LAYOUT, "w") as f:
        json.dump(layout, f)
    st = status()
    if st["on"] and st["output"]:
        size = oriented(parse_size(st["size"]), layout["portrait"])
        arrange(st["output"], size, layout)
        with open(STATE) as f:
            saved = json.load(f)
        saved["size"] = f"{size[0]}x{size[1]}"
        fd = os.open(STATE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(saved, f)
    return status()


def terminal():
    """Open a terminal on the phone's screen (Mango: focus that output, then spawn)."""
    st = status()
    if not st["on"]:
        raise RuntimeError("Turn the second screen on first")
    term = os.environ.get("TERMINAL") or next((t for t in ("foot", "kitty", "alacritty", "ghostty", "wezterm",
                                                            "gnome-terminal") if shutil.which(t)), None)
    if not term or compositor() != "mango":
        raise RuntimeError("Opening a terminal there needs Mango and a terminal app")
    sh("mmsg", "dispatch", f"focusmon,{st['output']}")
    ok, out = sh("mmsg", "dispatch", f"spawn,{term}")
    if not ok:
        raise RuntimeError(out)
    return st


def move_here():
    """Move the focused window onto the phone's screen."""
    st = status()
    if not st["on"] or compositor() != "mango":
        raise RuntimeError("Turn the second screen on first (Mango only)")
    ok, out = sh("mmsg", "dispatch", f"tagmon,{st['output']}")
    if not ok:
        raise RuntimeError(out)
    return st


def stop():
    sh("systemctl", "--user", "stop", UNIT)
    try:
        with open(STATE) as f:
            st = json.load(f)
    except (OSError, ValueError):
        st = {}
    name, comp = st.get("output", ""), st.get("compositor", "")
    if comp == "mango":
        sh("mmsg", "dispatch", "destroy_all_virtual_output")
    elif comp == "sway" and name:
        sh("swaymsg", "output", name, "unplug")
    elif comp == "hyprland" and name:
        sh("hyprctl", "output", "remove", name)
    ok, out = sh("wlr-randr", "--json")
    left = [o for o in json.loads(out) if o.get("enabled")] if ok else []
    if len(left) == 1:  # the laptop was pushed aside to make room; bring it back to the origin
        sh("wlr-randr", "--output", left[0]["name"], "--pos", "0,0")
    for p in (STATE, VNC_CONF):
        try:
            os.remove(p)
        except FileNotFoundError:
            pass
    return status()


if __name__ == "__main__":
    if sys.argv[1:] == ["--selftest"]:
        assert parse_size("1080x2400") == (1080, 2400)
        assert parse_size("2400x1080") == (2400, 1080)
        assert parse_size("junk") == (2400, 1080) and parse_size("10x10") == (2400, 1080)
        assert oriented((2400, 1080), True) == (1080, 2400) and oriented((1080, 2400), False) == (2400, 1080)
        # laptop 1920x1080 logical, portrait phone 540x1200 on the left: phone at x=0, laptop pushed right
        assert place((1920, 1080), (540, 1200), "left") == ((540, 60), (0, 0))
        assert place((1920, 1080), (540, 1200), "right") == ((0, 60), (1920, 0))
        assert place((1920, 1080), (1200, 540), "top") == ((0, 540), (360, 0))
        assert place((1920, 1080), (1200, 540), "bottom") == ((0, 0), (360, 1080))
        assert clean_layout({"side": "up", "text": "XL"}) == DEFAULT_LAYOUT
        assert logical({"modes": [{"width": 2400, "height": 1080, "current": True}], "scale": 2,
                        "transform": "90"}) == (540, 1200)
        assert main_output([{"name": "HEADLESS-1", "enabled": True}, {"name": "HDMI-A-1", "enabled": True},
                            {"name": "eDP-1", "enabled": True}])["name"] == "eDP-1"
        assert main_output([{"name": "eDP-1", "enabled": False}, {"name": "DP-2", "enabled": True}])["name"] == "DP-2"
        assert main_output([{"name": "eDP-1", "enabled": False}]) is None
        assert clean_scale("2.625") == 2.5 and clean_scale("9") == 4 and clean_scale("x") == 2
        assert not listening(1, 0.3)  # nothing listens on port 1
        print("screen selftest ok")
        sys.exit(0)
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    try:
        res = start(parse_size(sys.argv[2] if len(sys.argv) > 2 else "")) if cmd == "on" else \
            view() if cmd == "view" else app(parse_size(sys.argv[2]), clean_scale(sys.argv[3]), sys.argv[4]) \
            if cmd == "app" and len(sys.argv) == 5 else stop() if cmd == "off" else set_layout(*(sys.argv[2:5] + ["", "", ""])[:3]) if cmd == "layout" else \
            terminal() if cmd == "terminal" else move_here() if cmd == "move" else status()
    except RuntimeError as e:
        print(json.dumps({"on": False, "error": str(e)}))
        sys.exit(1)
    print(json.dumps(res))
