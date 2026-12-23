#!/usr/bin/env python3
"""What this computer is and what Orbit Link needs on it: detection, checks and one-click fixes.

Used by the setup guide and Settings in the window, and on the command line:
    orbit-link --check        print the checks (exit 1 if a required one fails)
Fixes that need root go through pkexec, so the desktop's own password prompt appears.
"""
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request

WIN = sys.platform == "win32"
PORTS = (("47391", "tcp"), ("47392", "udp"), ("47393", "tcp"))  # the phone link, discovery, the second screen
SERVICE = "orbit-link"
CONF_DIR = os.path.join(os.environ.get("APPDATA", ""), "Orbit Link") if WIN else os.path.join(
    os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "orbit")
DATA_DIR = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Orbit Link") if WIN else os.path.join(
    os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "orbit-link")
QUIET = {"creationflags": 0x08000000} if WIN else {}  # Windows: no console window flashes up
TOOLS_DIR = os.path.join(DATA_DIR, "scrcpy")  # official scrcpy (+ adb) when the distro has none or an old one
UDEV_RULE = 'KERNEL=="uinput", TAG+="uaccess", OPTIONS+="static_node=uinput"\n'
SCRCPY_MIN = (3, 0)

# package names per distro family, for everything Orbit Link may need
PKGS = {
    "evdev":      {"fedora": "python3-evdev", "debian": "python3-evdev", "arch": "python-evdev", "suse": "python3-evdev"},
    "websockets": {"fedora": "python3-websockets", "debian": "python3-websockets", "arch": "python-websockets",
                   "suse": "python3-websockets"},
    "qrcode":     {"fedora": "python3-qrcode", "debian": "python3-qrcode", "arch": "python-qrcode", "suse": "python3-qrcode"},
    "pillow":     {"fedora": "python3-pillow", "debian": "python3-pil", "arch": "python-pillow", "suse": "python3-Pillow"},
    "cryptography": {f: "python-cryptography" if f == "arch" else "python3-cryptography" for f in ("fedora", "debian", "arch", "suse")},
    "cairo":      {"fedora": "python3-cairo", "debian": "python3-gi-cairo", "arch": "python-cairo", "suse": "python3-gobject-cairo"},
    "adb":        {"fedora": "android-tools", "debian": "adb", "arch": "android-tools", "suse": "android-tools"},
    "scrcpy":     {"arch": "scrcpy"},  # the only big distro that keeps it current; others get the official build
    "gst-gtk4":   {"fedora": "gstreamer1-plugin-gtk4", "debian": "gstreamer1.0-gtk4", "arch": "gst-plugin-gtk4",
                   "suse": "gstreamer-plugins-rs"},
    "gst-good":   {"fedora": "gstreamer1-plugins-good", "debian": "gstreamer1.0-plugins-good", "arch": "gst-plugins-good",
                   "suse": "gstreamer-plugins-good"},
    "gst-h264":   {"fedora": "gstreamer1-plugin-openh264", "debian": "gstreamer1.0-libav", "arch": "gst-libav",
                   "suse": "gstreamer-plugins-libav"},
    "wayvnc":     {"fedora": "wayvnc", "debian": "wayvnc", "arch": "wayvnc", "suse": "wayvnc"},
    "wlr-randr":  {"fedora": "wlr-randr", "debian": "wlr-randr", "arch": "wlr-randr", "suse": "wlr-randr"},
    "nmcli":      {"fedora": "NetworkManager", "debian": "network-manager", "arch": "networkmanager", "suse": "NetworkManager"},
}
INSTALL = {"fedora": ["dnf", "install", "-y"], "debian": ["apt-get", "install", "-y"],
           "arch": ["pacman", "-S", "--needed", "--noconfirm"], "suse": ["zypper", "--non-interactive", "install"]}


# ---------------- what is this computer ----------------
def os_release(text=None):
    if text is None:
        try:
            with open("/etc/os-release") as f:
                text = f.read()
        except OSError:
            text = ""
    out = {}
    for line in text.splitlines():
        k, _, v = line.partition("=")
        if k and v:
            out[k.strip()] = v.strip().strip('"')
    return out


def family(rel):
    """fedora / debian / arch / suse, from ID and ID_LIKE (Ubuntu, Mint, Pop → debian; Manjaro, EndeavourOS → arch)."""
    ids = [rel.get("ID", "")] + rel.get("ID_LIKE", "").split()
    for fam, names in (("fedora", ("fedora", "rhel", "centos")), ("debian", ("debian", "ubuntu")),
                       ("arch", ("arch",)), ("suse", ("suse", "opensuse", "sles"))):
        if any(i in names or i.startswith(names) for i in ids):
            return fam
    return None


def immutable():
    """Silverblue, Kinoite, Bazzite…: packages need rpm-ostree and a reboot."""
    return os.path.exists("/run/ostree-booted")


def compositor():
    if shutil.which("mmsg") and subprocess.run(["mmsg", "get", "version"], capture_output=True).returncode == 0:
        return "Mango"
    if os.environ.get("SWAYSOCK"):
        return "Sway"
    if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        return "Hyprland"
    return None


def describe():
    """'Fedora Linux 43 · GNOME · Wayland', for the setup guide's header."""
    if WIN:
        build = sys.getwindowsversion().build
        return f"Windows {11 if build >= 22000 else 10} · {platform.machine()}"
    rel = os_release()
    name = rel.get("PRETTY_NAME") or rel.get("NAME") or platform.system()
    desk = compositor() or (os.environ.get("XDG_CURRENT_DESKTOP", "").split(":")[0] or "unknown desktop")
    session = "Wayland" if os.environ.get("WAYLAND_DISPLAY") else "X11" if os.environ.get("DISPLAY") else "no display"
    return f"{name} · {desk} · {session}"


# ---------------- small probes ----------------
def ok_run(*argv, timeout=8):
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, **QUIET).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def out_run(*argv, timeout=8):
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, **QUIET).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def has_module(name):
    import importlib.util
    return importlib.util.find_spec(name) is not None


def version_tuple(text):
    m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", text or "")
    return tuple(int(x or 0) for x in m.groups()) if m else ()


def apt_has(pkg):
    """Does this Debian/Ubuntu release offer pkg at all?"""
    pol = out_run("apt-cache", "policy", pkg)
    return "Candidate:" in pol and "Candidate: (none)" not in pol


def use_local_tools():
    """Put a downloaded scrcpy/adb ahead of the system ones; call once at startup."""
    if os.path.isfile(os.path.join(TOOLS_DIR, "scrcpy.exe" if WIN else "scrcpy")) and TOOLS_DIR not in os.environ.get("PATH", ""):
        os.environ["PATH"] = TOOLS_DIR + os.pathsep + os.environ.get("PATH", "")


def scrcpy_version():
    return version_tuple(out_run("scrcpy", "--version")) if shutil.which("scrcpy") else ()


def gst_has(*elements):
    try:
        import gi
        gi.require_version("Gst", "1.0")
        from gi.repository import Gst
        Gst.init(None)
        return all(Gst.ElementFactory.find(e) for e in elements)
    except (ImportError, ValueError):
        return False


def h264_decoder():
    return gst_has("avdec_h264") or gst_has("openh264dec") or gst_has("vah264dec") or gst_has("vaapih264dec")


def ports_in(spec_list, port, proto):
    """'1025-65535/tcp 47391/tcp' style list from firewall-cmd -> does it include port/proto?"""
    for item in spec_list.split():
        rng, _, p = item.partition("/")
        lo, _, hi = rng.partition("-")
        if p == proto and lo.isdigit() and int(lo) <= int(port) <= int(hi or lo):
            return True
    return False


def firewall():
    """(kind, open?) for the running firewall. open is None when it can't be read without root (ufw)."""
    if ok_run("systemctl", "is-active", "--quiet", "firewalld"):
        zones = [ln.split()[0] for ln in out_run("firewall-cmd", "--get-active-zones").splitlines()  # "Name (default)"
                 if ln.strip() and not ln.startswith((" ", "\t"))] or \
                [out_run("firewall-cmd", "--get-default-zone").strip()]
        for z in filter(None, zones):
            services = out_run("firewall-cmd", f"--zone={z}", "--list-services").split()
            ports = out_run("firewall-cmd", f"--zone={z}", "--list-ports")
            if SERVICE in services or all(ports_in(ports, p, proto) for p, proto in PORTS):
                return "firewalld", True
        return "firewalld", False
    try:
        with open("/etc/ufw/ufw.conf") as f:
            if re.search(r"^ENABLED=yes", f.read(), re.M):
                return "ufw", None
    except OSError:
        pass
    return None, True


# ---------------- the checks ----------------
def check(key, title, ok, detail, fix=None, need="required"):
    """need: required (Orbit Link doesn't work without it) / feature (one feature needs it) / info."""
    return {"key": key, "title": title, "ok": ok, "detail": detail, "fix": None if ok else fix, "need": need}


def pkg_fix(fam, *needs):
    names = [PKGS[n].get(fam) for n in needs]
    if not needs or not fam or None in names or immutable():
        return None
    return {"kind": "packages", "packages": names}


RULE = "Orbit Link"  # the Windows firewall rule's name (packaging/windows/orbit-link.iss makes it)


def windows_checks():
    import place
    use_local_tools()
    running = place.service_running()
    out = [check("service", "Background service", running, "Running" if running else "Off. It keeps the phone connected while the window is closed",
                 {"kind": "service"})]
    rule = ok_run("netsh", "advfirewall", "firewall", "show", "rule", f"name={RULE}")
    out.append(check("firewall", "Windows firewall", rule, "Lets your phone in on private networks" if rule else "May keep the phone out", {"kind": "firewall"}))
    said = [ln.strip() for ln in out_run("powershell", "-NoProfile", "-Command", "Get-NetConnectionProfile | ? NetworkCategory -eq Public | % Name; 'looked'",
                                         timeout=30).splitlines() if ln.strip()]
    public, looked = [x for x in said if x != "looked"], "looked" in said
    out.append(check("network", "Your network", not public if looked else None, "Couldn't look. If the phone can't connect, make your home network private in Windows' settings"
                     if not looked else "Private: your phone can reach this PC" if not public else
                     f"Windows treats “{public[0]}” as a public place, so it keeps your phone out. At home, make it private", {"kind": "network"}))
    v = scrcpy_version()
    out.append(check("scrcpy", "Phone apps in windows", v >= SCRCPY_MIN,
                     f"scrcpy {'.'.join(map(str, v))}" if v else "One small download (scrcpy)", {"kind": "scrcpy"}, "feature"))
    try:
        with open(os.path.join(CONF_DIR, "devices.json")) as f:
            paired = bool(json.load(f))
    except (OSError, ValueError):
        paired = False
    out.append(check("paired", "Phone paired", paired, "Done" if paired else "Install the phone app, then pair", {"kind": "pair"}))
    return out


def checks():
    if WIN:
        return windows_checks()
    rel = os_release()
    fam = family(rel)
    use_local_tools()
    out = []

    # the background service
    running = ok_run("systemctl", "--user", "is-active", "--quiet", SERVICE) or \
        ok_run("systemctl", "--user", "is-active", "--quiet", "orbitd")  # a hand-made install from before packaging
    out.append(check("service", "Background service", running,
                     "Running" if running else "Off. It keeps the phone connected while the window is closed",
                     None if running else {"kind": "service"}))

    missing = [n for n, mod in (("evdev", "evdev"), ("websockets", "websockets"), ("qrcode", "qrcode"), ("pillow", "PIL"),
                                 ("cryptography", "cryptography"), ("cairo", "cairo"))
               if not has_module(mod)]
    out.append(check("python", "Python libraries", not missing,
                     "All there" if not missing else "Missing: " + ", ".join(missing), pkg_fix(fam, *missing)))

    uinput = os.access("/dev/uinput", os.W_OK)
    out.append(check("uinput", "Touchpad and keyboard from the phone", uinput,
                     "Allowed" if uinput else "This user can't create a virtual mouse and keyboard yet",
                     None if uinput else {"kind": "uinput"}))

    kind, open_ = firewall()
    if kind:
        out.append(check("firewall", f"Firewall ({kind})", open_,
                         "Orbit Link's ports are open" if open_ else
                         "Can't tell without the admin password; open the ports to be sure" if open_ is None else
                         "Blocks the phone. Open ports 47391/tcp and 47392/udp",
                         None if open_ else {"kind": "firewall", "firewall": kind}))

    adb = bool(shutil.which("adb"))
    out.append(check("adb", "adb (Android tools)", adb, "Installed" if adb else "Needed for mirroring, apps and the webcam",
                     None if adb else pkg_fix(fam, "adb") or {"kind": "scrcpy"}, "feature"))

    v = scrcpy_version()
    good = v >= SCRCPY_MIN
    arch_ok = platform.machine() in ("x86_64", "AMD64")
    out.append(check("scrcpy", "scrcpy (mirroring, apps, webcam)", good,
                     f"Version {'.'.join(map(str, v))}" if good else
                     f"Version {'.'.join(map(str, v))} is too old (3.0 or newer)" if v else "Not installed",
                     None if good else pkg_fix(fam, "scrcpy") or ({"kind": "scrcpy"} if arch_ok else None), "feature"))

    cam = gst_has("gtk4paintablesink", "matroskademux") and h264_decoder()
    if not cam and not gst_has("gtk4paintablesink") and fam == "debian" and not apt_has(PKGS["gst-gtk4"]["debian"]):
        out.append(check("webcam", "Webcam preview", None, "Opens in its own window (this release has no GTK 4 video "
                         "plugin; newer ones do)", None, "info"))
    else:
        out.append(check("webcam", "Webcam preview", cam, "Ready" if cam else "Needs GStreamer's GTK 4 and video plugins",
                         None if cam else pkg_fix(fam, "gst-gtk4", "gst-good", "gst-h264"), "feature"))

    comp = compositor()
    if comp:
        two = bool(shutil.which("wayvnc") and shutil.which("wlr-randr"))
        out.append(check("screen", "Phone as a second screen", two, f"Ready on {comp}" if two else "Needs wayvnc and wlr-randr",
                         None if two else pkg_fix(fam, "wayvnc", "wlr-randr"), "feature"))
    else:
        desk = os.environ.get("XDG_CURRENT_DESKTOP", "this desktop").split(":")[0] or "this desktop"
        out.append(check("screen", "Phone as a second screen", None,
                         f"Not available on {desk} yet (works on Sway, Hyprland and Mango)", None, "info"))

    nm = bool(shutil.which("nmcli"))
    out.append(check("hotspot", "Join the phone's hotspot", nm, "Ready" if nm else "Needs NetworkManager",
                     None if nm else pkg_fix(fam, "nmcli"), "feature"))

    try:
        with open(os.path.join(CONF_DIR, "devices.json")) as f:
            paired = bool(json.load(f))
    except (OSError, ValueError):
        paired = False
    out.append(check("paired", "Phone paired", paired, "Done" if paired else "Install the phone app, then pair",
                     None if paired else {"kind": "pair"}))
    return out


# ---------------- fixing ----------------
def as_admin(script):
    """Runs PowerShell with Windows' own "Do you want to allow…" question. Encoded: no quoting to get wrong."""
    import base64
    code = base64.b64encode(script.encode("utf-16-le")).decode()
    return ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command",
            f"Start-Process powershell -Verb RunAs -WindowStyle Hidden -Wait -ArgumentList '-NoProfile','-EncodedCommand','{code}'"]


def fix_argv(fix, rel=None):
    """The command that applies a fix; root ones go through pkexec. None for fixes the window handles itself."""
    if WIN:
        folder = os.path.dirname(sys.executable)
        rules = "; ".join([f"netsh advfirewall firewall delete rule name='{RULE}'"] + [
            f"netsh advfirewall firewall add rule name='{RULE}' dir=in action={do} program='{os.path.join(folder, exe)}' profile={where} enable=yes"
            for exe in ("OrbitLink.exe", "orbit-engine.exe") for do, where in (("allow", "private,domain"), ("block", "public"))])
        return {"service": [sys.executable, "--service"], "firewall": as_admin(rules),
                "network": as_admin("Get-NetConnectionProfile | Set-NetConnectionProfile -NetworkCategory Private")}.get(fix["kind"])
    fam = family(rel or os_release())
    kind = fix["kind"]
    if kind == "packages":
        cmd = INSTALL[fam] + fix["packages"]
        if fam == "debian":
            return ["pkexec", "sh", "-c", "apt-get update -q && " + " ".join(cmd)]
        return ["pkexec"] + cmd
    if kind == "service":
        return ["systemctl", "--user", "enable", "--now", SERVICE]
    if kind == "uinput":
        rule = "/etc/udev/rules.d/60-orbit-link-uinput.rules"
        script = (f"modprobe uinput; [ -e /usr/lib/udev/rules.d/60-orbit-link-uinput.rules ] || "
                  f"printf '%s' '{UDEV_RULE}' > {rule}; udevadm control --reload; udevadm trigger --name-match=uinput "
                  f"|| udevadm trigger /dev/uinput")
        return ["pkexec", "sh", "-c", script]
    if kind == "firewall" and fix.get("firewall") == "firewalld":
        has_svc = os.path.exists(f"/usr/lib/firewalld/services/{SERVICE}.xml")
        add = [f"--add-service={SERVICE}"] if has_svc else [f"--add-port={p}/{proto}" for p, proto in PORTS]
        return ["pkexec", "sh", "-c", f"firewall-cmd --permanent {' '.join(add)} && firewall-cmd --reload"]
    if kind == "firewall":
        return ["pkexec", "sh", "-c", " && ".join(f"ufw allow {p}/{proto}" for p, proto in PORTS)]
    return None


def fix_all_argv(fixes, rel=None):
    """All root fixes as ONE pkexec call (one password prompt): packages first, then the rest."""
    if WIN:  # shortcut: one question from Windows for each; the firewall is the installer's job, so there's rarely more than one
        return next((fix_argv(f) for f in fixes if f["kind"] in ("network", "firewall")), None)
    fam = family(rel or os_release())
    pkgs = [p for f in fixes if f["kind"] == "packages" for p in f["packages"]]
    parts = []
    if pkgs:
        inner = fix_argv({"kind": "packages", "packages": list(dict.fromkeys(pkgs))}, rel)
        parts.append(inner[3] if fam == "debian" else " ".join(inner[1:]))
    for f in fixes:
        if f["kind"] in ("uinput", "firewall"):
            parts.append(fix_argv(f, rel)[3])
    return ["pkexec", "sh", "-c", " ; ".join(parts)] if parts else None


def download_scrcpy(progress=lambda text: None):
    """Fetch the latest official scrcpy for Linux (it includes adb) into TOOLS_DIR. Returns (ok, message)."""
    if platform.machine() not in ("x86_64", "AMD64"):
        return False, "scrcpy has no ready-made build for this kind of processor"
    try:
        progress("Finding the latest scrcpy…")
        req = urllib.request.Request("https://api.github.com/repos/Genymobile/scrcpy/releases/latest",
                                     headers={"Accept": "application/vnd.github+json", "User-Agent": "orbit-link"})
        with urllib.request.urlopen(req, timeout=20) as r:
            rel = json.load(r)
        asset = next(a for a in rel["assets"] if re.fullmatch(r"scrcpy-win64-v[\d.]+\.zip" if WIN else r"scrcpy-linux-x86_64-v[\d.]+\.tar\.gz", a["name"]))
        os.makedirs(DATA_DIR, exist_ok=True)
        tmp = os.path.join(DATA_DIR, asset["name"])
        progress(f"Downloading {asset['name']} ({asset['size'] // 1_000_000} MB)…")
        urllib.request.urlretrieve(asset["browser_download_url"], tmp)
        import hashlib
        with open(tmp, "rb") as f:
            digest = hashlib.sha256(f.read()).hexdigest()
        # scrcpy lists each file's SHA-256 in the release notes (and GitHub gives a digest per asset)
        expected = (asset.get("digest") or "").removeprefix("sha256:")
        if not expected:
            m = re.search(r"([0-9a-f]{64})\s+" + re.escape(asset["name"]), rel.get("body") or "")
            expected = m.group(1) if m else ""
        if not expected or expected != digest:
            os.remove(tmp)
            return False, "The download didn't match scrcpy's published checksum; nothing was installed"
        progress("Unpacking…")
        shutil.rmtree(TOOLS_DIR, ignore_errors=True)
        if WIN:
            import zipfile
            os.makedirs(TOOLS_DIR, exist_ok=True)
            with zipfile.ZipFile(tmp) as z:
                for m in z.infolist():
                    name = os.path.basename(m.filename)  # flatten; also refuses any path tricks
                    if name and not m.is_dir():
                        with z.open(m) as src, open(os.path.join(TOOLS_DIR, name), "wb") as dst:
                            shutil.copyfileobj(src, dst)
            os.remove(tmp)
            use_local_tools()
            return True, f"scrcpy {rel.get('tag_name', '')} installed for Orbit Link"
        with tarfile.open(tmp) as t:
            members = [m for m in t.getmembers() if m.isfile() and os.path.basename(m.name) in ("scrcpy", "scrcpy-server", "adb")]
            for m in members:
                m.name = os.path.basename(m.name)  # flatten; also refuses any path tricks
                t.extract(m, TOOLS_DIR, filter="data")
        os.remove(tmp)
        for name in ("scrcpy", "adb"):
            p = os.path.join(TOOLS_DIR, name)
            if os.path.exists(p):
                os.chmod(p, 0o755)
        use_local_tools()
        return True, f"scrcpy {rel.get('tag_name', '')} installed for Orbit Link"
    except (OSError, ValueError, KeyError, StopIteration, tarfile.TarError) as e:
        return False, f"Couldn't get scrcpy: {e}"


SECOND = {  # the pretend screen Windows needs before a phone can be one: open source, signed, 190 KB
    "url": "https://github.com/VirtualDrivers/Virtual-Display-Driver/releases/download/25.7.23/VirtualDisplayDriver-x86.Driver.Only.zip",
    "sha256": "e24210692b442b39af763536330ce78b423f19342b7a7792c26de3944e418b3a"}  # (the "x86" one is for ordinary 64-bit PCs. The
#          December 2026 version gives no screen on a PC with a plain graphics card)
SIZES = ((2400, 1080), (2340, 1080), (2220, 1080), (3120, 1440), (2560, 1440), (1920, 1080), (1600, 720), (2560, 1600), (2000, 1200), (1920, 1200), (1280, 800), (2048, 1536))


def second_there():
    """Windows: is the pretend screen set up?"""
    out = out_run("powershell", "-NoProfile", "-Command", "@(Get-PnpDevice -Class Display -PresentOnly | ? FriendlyName -like 'Virtual Display Driver*').Count", timeout=30)
    return out.strip() not in ("", "0")


def second_settings():
    """The driver's own settings file: one screen, in the shapes phones and tablets have, both ways up."""
    each = "".join(f"<resolution><width>{w}</width><height>{h}</height><refresh_rate>60</refresh_rate></resolution>"
                   for a, b in SIZES for w, h in ((a, b), (b, a)))
    return ("<?xml version='1.0' encoding='utf-8'?><vdd_settings><monitors><count>1</count></monitors><gpu><friendlyname>default</friendlyname></gpu>"
            f"<global><g_refresh_rate>60</g_refresh_rate></global><resolutions>{each}</resolutions>"
            "<logging><SendLogsThroughPipe>false</SendLogsThroughPipe><logging>false</logging><debuglogging>false</debuglogging></logging></vdd_settings>")


def add_second_screen(progress=lambda text: None):
    """Windows: fetches the driver, checks it, and adds it (Windows asks once). Returns (ok, message)."""
    import hashlib
    import zipfile
    folder = os.path.join(DATA_DIR, "second-screen")
    try:
        progress("Downloading the screen driver…")
        with urllib.request.urlopen(urllib.request.Request(SECOND["url"], headers={"User-Agent": "orbit-link"}), timeout=60) as r:
            data = r.read(5_000_000)
        if hashlib.sha256(data).hexdigest() != SECOND["sha256"]:
            return False, "The download isn't the driver it should be; nothing was installed"
        shutil.rmtree(folder, ignore_errors=True)
        os.makedirs(folder)
        zipped = os.path.join(folder, "driver.zip")
        with open(zipped, "wb") as f:
            f.write(data)
        with zipfile.ZipFile(zipped) as z:
            for n in ("MttVDD.inf", "MttVDD.dll", "mttvdd.cat"):
                with open(os.path.join(folder, n), "wb") as f:
                    f.write(z.read("VirtualDisplayDriver/" + n))
        with open(os.path.join(folder, "vdd_settings.xml"), "w", encoding="utf-8") as f:
            f.write(second_settings())
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as e:
        return False, f"Couldn't get the driver: {e}"
    progress("Adding it. Windows asks for your permission…")
    engine, home = os.path.join(os.path.dirname(sys.executable), "orbit-engine.exe"), r"C:\VirtualDisplayDriver"  # where the driver looks
    ok_run(*as_admin(f"New-Item -Force -ItemType Directory '{home}' | Out-Null; Copy-Item '{folder}\\vdd_settings.xml' '{home}\\vdd_settings.xml' -Force; "
                     f"& '{engine}' --second-screen '{folder}\\MttVDD.inf'"), timeout=180)
    return (True, "Ready: the phone can be a second screen") if second_there() else (False, "Windows didn't add the screen driver")


# ---------------- command line ----------------
def selftest():
    fedora = os_release('NAME="Fedora Linux"\nID=fedora\nVERSION_ID=43\n')
    assert family(fedora) == "fedora"
    assert family(os_release('ID=linuxmint\nID_LIKE="ubuntu debian"\n')) == "debian"
    assert family(os_release('ID=pop\nID_LIKE="ubuntu debian"\n')) == "debian"
    assert family(os_release("ID=endeavouros\nID_LIKE=arch\n")) == "arch"
    assert family(os_release('ID=opensuse-tumbleweed\nID_LIKE="opensuse suse"\n')) == "suse"
    assert family(os_release("ID=bazzite\nID_LIKE=fedora\n")) == "fedora"
    assert family(os_release("ID=nixos\n")) is None
    assert version_tuple("scrcpy 3.3.1 <https://…>") == (3, 3, 1) and version_tuple("scrcpy 1.25") == (1, 25, 0)
    assert ports_in("1025-65535/tcp 1025-65535/udp", "47391", "tcp") and ports_in("47392/udp", "47392", "udp")
    assert not ports_in("47391/udp", "47391", "tcp") and not ports_in("", "47391", "tcp")
    if not WIN:
        assert fix_argv({"kind": "packages", "packages": ["adb"]}, fedora) == ["pkexec", "dnf", "install", "-y", "adb"]
        assert fix_argv({"kind": "packages", "packages": ["adb"]}, os_release("ID=ubuntu\nID_LIKE=debian\n"))[3].endswith(
            "apt-get install -y adb")
        both = fix_all_argv([{"kind": "packages", "packages": ["adb"]}, {"kind": "uinput"},
                             {"kind": "packages", "packages": ["wayvnc", "adb"]}], fedora)
        assert both[:3] == ["pkexec", "sh", "-c"] and both[3].startswith("dnf install -y adb wayvnc ;") and "udevadm" in both[3]
        assert fix_all_argv([{"kind": "service"}], fedora) is None
    for need, names in PKGS.items():
        assert need == "scrcpy" or set(names) == {"fedora", "debian", "arch", "suse"}, need
    print("selftest ok")


def main():
    if "--selftest" in sys.argv:
        return selftest()
    print(describe())
    worst = 0
    for c in checks():
        mark = {True: "ok ", False: "NO ", None: " - "}[c["ok"]]
        print(f"  [{mark}] {c['title']}: {c['detail']}")
        if c["ok"] is False and c["need"] == "required" and c["key"] not in ("paired", "service"):
            worst = 1
    sys.exit(worst)


if __name__ == "__main__":
    main()
