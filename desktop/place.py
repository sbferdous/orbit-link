"""Where Orbit Link keeps things, and how its windows reach the background service: the same questions, answered for
Linux and for Windows. Nothing here needs GTK, so the command line can use it too."""
import glob
import json
import os
import subprocess
import sys

WIN = sys.platform == "win32"
SERVICE = "orbit-link"  # Linux: the systemd user unit
HERE = os.path.dirname(os.path.realpath(__file__))
if WIN:
    CONF_DIR = os.environ.get("ORBIT_CONFIG") or os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "Orbit Link")
    RUN_DIR = os.path.join(CONF_DIR, "run")
else:
    CONF_DIR = os.environ.get("ORBIT_CONFIG") or os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "orbit")
    RUN_DIR = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}", "orbit")
SOCK = os.path.join(RUN_DIR, "orbitd.sock")  # Windows: a file with the port and the secret (winhost.listen_local)
OFF = ("Orbit Link's background service isn't running. Close this window and open Orbit Link again" if WIN else
       "Orbit Link's background service isn't running: systemctl --user start orbit-link")
QUIET = {"creationflags": 0x08000000} if WIN else {}  # no console window flashes up


def door(path=SOCK):
    """Windows: (port, secret) of the service's door on this PC."""
    with open(path) as f:
        port, secret = f.read().split()
    return int(port), secret


def connect(done, path=SOCK):
    """The service's line for a GTK window: done(connection), or done(None) when it isn't running."""
    from gi.repository import Gio, GLib

    def finish(client, res):
        try:
            c = (client.connect_to_host_finish if WIN else client.connect_finish)(res)
            if WIN:
                c.get_output_stream().write_all((secret + "\n").encode(), None)
        except GLib.Error:
            c = None
        done(c)
    try:
        if WIN:
            port, secret = door(path)
            Gio.SocketClient().connect_to_host_async("127.0.0.1", port, None, finish)
        else:
            Gio.SocketClient().connect_async(Gio.UnixSocketAddress.new(path), None, finish)
    except (OSError, ValueError):  # no file yet: the service is still starting
        GLib.idle_add(lambda: done(None) and False)


def dial(path=SOCK):
    """The same line as a plain socket, for the command line."""
    import socket
    if not WIN:
        s = socket.socket(socket.AF_UNIX)
        s.connect(path)
        return s
    port, secret = door(path)
    s = socket.create_connection(("127.0.0.1", port))
    s.sendall((secret + "\n").encode())
    return s


def service_running():
    if not WIN:
        return subprocess.run(["systemctl", "--user", "is-active", "--quiet", SERVICE]).returncode == 0
    try:
        dial().close()
        return True
    except (OSError, ValueError):
        return False


def start_service():
    if WIN:
        subprocess.Popen([sys.executable, "--service"], creationflags=0x08000008)
    else:
        subprocess.Popen(["systemctl", "--user", "start", SERVICE])


def battery():
    """(percent, "Charging"…) of this computer, or (None, None)."""
    if WIN:
        import psutil
        b = psutil.sensors_battery()
        return (round(b.percent), "Charging" if b.power_plugged else "Discharging") if b else (None, None)
    for b in sorted(glob.glob("/sys/class/power_supply/BAT*")):
        try:
            return int(open(f"{b}/capacity").read()), open(f"{b}/status").read().strip()
        except OSError:
            pass
    return None, None


def is_laptop():
    if WIN:
        return battery()[0] is not None
    try:
        return int(open("/sys/class/dmi/id/chassis_type").read()) in (8, 9, 10, 14, 30, 31, 32)
    except (OSError, ValueError):
        return True


def saved_wifi():
    """Names of the Wi-Fi networks this computer has joined before (the phone's hotspot is one of them)."""
    try:
        if WIN:
            out = subprocess.run(["netsh", "wlan", "show", "profiles"], capture_output=True, timeout=5, **QUIET).stdout.decode(errors="replace")
            return wlan_names(out)
        out = subprocess.run(["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    return [line.rsplit(":", 1)[0].replace("\\:", ":") for line in out.splitlines() if line.endswith(":802-11-wireless")]


def wlan_names(netsh):
    """`netsh wlan show profiles`: the indented "…: name" lines (the words before the colon are translated)."""
    return [ln.split(" : ", 1)[1].strip() for ln in netsh.splitlines() if ln.startswith("    ") and " : " in ln]


def pair_info(orbitd=os.path.join(HERE, "orbitd.py")):
    """What the pairing code needs: this computer's address, port, certificate and name."""
    return json.loads(subprocess.run([sys.executable, "-I", orbitd, "--info"], capture_output=True, text=True, timeout=20, **QUIET).stdout)


if __name__ == "__main__" and sys.argv[1:] == ["--selftest"]:
    assert wlan_names("Profiles on interface Wi-Fi:\n\nGroup policy profiles (read only)\n---\n    <None>\n\nUser profiles\n-----\n"
                      "    All User Profile     : Home-5G\n    All User Profile     : Pixel 8\n") == ["Home-5G", "Pixel 8"]
    print("place selftest ok")
