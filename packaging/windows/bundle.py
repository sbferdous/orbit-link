#!/usr/bin/env python3
"""Builds the Windows app folder: Orbit Link, its engine and core, and the Python and GTK it needs. Runs on Linux or on
Windows; the installer (orbit-link.iss) packs the result.
  bundle.py ROOT ENGINE_DIR CORE_DLL OUT
ROOT: an MSYS2 "ucrt64" folder with python, gtk4, libadwaita, python-gobject, -cairo, -cryptography, -psutil, -pillow,
-websockets and openh264 in it. Only files something really uses are copied: libraries are followed import by import."""
import glob
import os
import shutil
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
TOP = os.path.realpath(os.path.join(HERE, "..", ".."))
NO_LIB = {"test", "tests", "idlelib", "tkinter", "turtledemo", "ensurepip", "venv", "lib2to3", "pydoc_data", "__pycache__", "unittest", "distutils", "pydoc.py",
          "turtle.py", "config-3.14", "sqlite3", "curses", "dbm", "wsgiref", "xmlrpc"}
TYPELIBS = ("Adw-1", "Gtk-4.0", "Gdk-4.0", "GdkWin32-4.0", "Gsk-4.0", "Graphene-1.0", "Pango-1.0", "PangoCairo-1.0", "PangoWin32-1.0", "PangoFT2-1.0", "PangoFc-1.0",
            "GdkPixbuf-2.0", "GLib-2.0", "GLibWin32-2.0", "GObject-2.0", "Gio-2.0", "GioWin32-2.0", "GModule-2.0", "cairo-1.0", "HarfBuzz-0.0", "freetype2-2.0",
            "fontconfig-2.0", "win32-1.0", "Vulkan-1.0")
SITE = ("cairo", "cffi", "cryptography", "gi", "PIL", "psutil", "websockets", "pycparser", "_cffi_backend*.pyd")


def imports(path):
    """The DLLs a Windows program or library names (its import and delay-import tables)."""
    with open(path, "rb") as f:
        d = f.read()
    if d[:2] != b"MZ":
        return []
    pe = struct.unpack_from("<I", d, 0x3c)[0]
    n, opt = struct.unpack_from("<H", d, pe + 6)[0], struct.unpack_from("<H", d, pe + 20)[0]
    o = pe + 24
    dirs = o + (112 if struct.unpack_from("<H", d, o)[0] == 0x20b else 96)
    secs = [struct.unpack_from("<8sIIII", d, o + opt + 40 * i)[1:] for i in range(n)]

    def at(rva):
        return next((rva - va + raw for vs, va, rs, raw in secs if va <= rva < va + max(vs, rs)), None)
    out = []
    for slot, size, name in ((1, 20, 12), (13, 32, 4)):
        rva = struct.unpack_from("<I", d, dirs + 8 * slot)[0]
        p = at(rva) if rva else None
        while p and (r := struct.unpack_from("<I", d, p + name)[0]):
            q = at(r)
            out.append(d[q:d.index(b"\0", q)].decode("ascii", "replace"))
            p += size
    return out


def main(root, engine, core, out):
    shutil.rmtree(out, ignore_errors=True)
    b = os.path.join(out, "bin")
    os.makedirs(b)
    cp = lambda src, dst: (os.makedirs(os.path.dirname(dst), exist_ok=True), shutil.copy2(src, dst))  # noqa: E731
    # Python
    ver = os.path.basename(glob.glob(os.path.join(root, "lib", "python3.*"))[0])
    lib, new = os.path.join(root, "lib", ver), os.path.join(out, "lib", ver)
    skip = lambda _d, names: [x for x in names if x in NO_LIB or x.startswith("config-") or x.endswith((".pyc", ".a", ".exe"))]  # noqa: E731
    shutil.copytree(lib, new, ignore=lambda d, names: skip(d, names) + (["site-packages"] if d == lib else []))
    for pat in SITE:
        for p in glob.glob(os.path.join(lib, "site-packages", pat)):
            to = os.path.join(new, "site-packages", os.path.basename(p))
            shutil.copytree(p, to, ignore=lambda _d, n: [x for x in n if x in ("tests", "__pycache__", "test") or x.endswith(".a")]) if os.path.isdir(p) else cp(p, to)
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--no-deps", "--target", os.path.join(new, "site-packages"), "--platform", "any",
                    "--only-binary=:all:", "--no-compile", "qrcode", "certifi"], check=True)
    # the web's root certificates: Windows only has the ones it met before, and Python can't make it fetch more
    cp(os.path.join(new, "site-packages", "certifi", "cacert.pem"), os.path.join(out, "etc", "ssl", "cert.pem"))
    for p in glob.glob(os.path.join(new, "site-packages", "certifi*")):
        shutil.rmtree(p)
    # GTK's data
    for t in TYPELIBS:
        p = os.path.join(root, "lib", "girepository-1.0", t + ".typelib")
        if os.path.exists(p):
            cp(p, os.path.join(out, "lib", "girepository-1.0", t + ".typelib"))
    loaders = [p for p in glob.glob(os.path.join(root, "lib", "gdk-pixbuf-2.0", "2.10.0", "loaders", "*.dll")) if any(x in p for x in ("jpeg", "png", "svg", "webp", "gif", "bmp"))]
    for p in loaders:
        cp(p, p.replace(root, out))
    cache = os.path.join(root, "lib", "gdk-pixbuf-2.0", "2.10.0", "loaders.cache")
    if os.path.exists(cache):
        cp(cache, cache.replace(root, out))
    sch = "share/glib-2.0/schemas"
    for p in glob.glob(os.path.join(root, sch, "org.gtk.gtk4*.xml")) + glob.glob(os.path.join(root, sch, "*.enums.xml")):
        cp(p, p.replace(root, out))
    subprocess.run(["glib-compile-schemas", os.path.join(out, sch)], check=True)
    ad = os.path.join(root, "share", "icons", "Adwaita")
    shutil.copytree(os.path.join(ad, "symbolic"), os.path.join(out, "share", "icons", "Adwaita", "symbolic"))
    cp(os.path.join(ad, "index.theme"), os.path.join(out, "share", "icons", "Adwaita", "index.theme"))
    cp(os.path.join(root, "share", "icons", "hicolor", "index.theme"), os.path.join(out, "share", "icons", "hicolor", "index.theme"))
    # Orbit Link itself
    for e in ("OrbitLink.exe", "orbit-engine.exe"):
        cp(os.path.join(engine, e), os.path.join(b, e))
    cp(os.path.join(TOP, "engine", "camera", "target", *(("x86_64-pc-windows-gnullvm",) if os.name != "nt" else ()), "release", "orbit_camera.dll"), os.path.join(out, "camera", "orbit_camera.dll"))
    shutil.copytree(os.path.join(TOP, "desktop"), os.path.join(out, "desktop"), ignore=lambda _d, n: [x for x in n if x == "__pycache__" or x.endswith(".so")])
    cp(core, os.path.join(out, "desktop", "orbit_core.dll"))
    shutil.copytree(os.path.join(TOP, "assets"), os.path.join(out, "assets"))
    # Windows shows a variable font in its lightest weight only: give it one file per weight
    from fontTools.ttLib import TTFont
    from fontTools.varLib import instancer
    fonts = os.path.join(out, "assets", "fonts")
    for f in glob.glob(os.path.join(fonts, "*.ttf")):
        for w, name in ((300, "Light"), (400, "Regular"), (500, "Medium"), (600, "SemiBold"), (700, "Bold"), (800, "ExtraBold")):
            t = instancer.instantiateVariableFont(TTFont(f), {"wght": w})
            fam = t["name"].getDebugName(16) or t["name"].getDebugName(1).removesuffix(" ExtraLight").removesuffix(" Thin")
            for i, v in {1: fam if w in (400, 700) else f"{fam} {name}", 2: name if w in (400, 700) else "Regular", 4: f"{fam} {name}",
                         3: f"{fam} {name} OrbitLink", 6: f"{fam}-{name}".replace(" ", ""), 16: fam, 17: name}.items():
                t["name"].setName(v, i, 3, 1, 0x409)
            t["OS/2"].usWeightClass = w
            t["OS/2"].fsSelection = t["OS/2"].fsSelection & ~0x61 | (0x20 if w == 700 else 0x40 if w == 400 else 0)
            t["head"].macStyle = int(w == 700)
            if "STAT" in t:
                del t["STAT"]
            t.save(f"{f[:-4]}-{w}.ttf")
        os.remove(f)
    cp(os.path.join(TOP, "LICENSE"), os.path.join(out, "LICENSE.txt"))
    # every library those need, wherever they name it
    have = {f.lower(): f for f in os.listdir(os.path.join(root, "bin")) if f.lower().endswith(".dll")}
    todo = [p for e in ("*.dll", "*.pyd", "*.exe") for p in glob.glob(os.path.join(out, "**", e), recursive=True)]
    for n in (ver.replace("python", "libpython") + ".dll", "libgtk-4-1.dll", "libadwaita-1-0.dll", "libopenh264-8.dll", "libgirepository-2.0-0.dll", "librsvg-2-2.dll"):
        if n.lower() in have:
            cp(os.path.join(root, "bin", have[n.lower()]), os.path.join(b, have[n.lower()]))
            todo.append(os.path.join(b, have[n.lower()]))
    # typelibs open their library by name at run time
    for t in TYPELIBS:
        p = os.path.join(out, "lib", "girepository-1.0", t + ".typelib")
        if os.path.exists(p):
            with open(p, "rb") as f:
                d = f.read()
            for n in have:
                if n.encode() in d.lower() and not os.path.exists(os.path.join(b, have[n])):
                    cp(os.path.join(root, "bin", have[n]), os.path.join(b, have[n]))
                    todo.append(os.path.join(b, have[n]))
    done = set()
    while todo:
        for n in imports(todo.pop()):
            k = n.lower()
            if k in have and k not in done:
                done.add(k)
                to = os.path.join(b, have[k])
                if not os.path.exists(to):
                    shutil.copy2(os.path.join(root, "bin", have[k]), to)
                todo.append(to)
    # GLib starts other programs through these two
    for h in ("gspawn-win64-helper.exe", "gspawn-win64-helper-console.exe"):
        if os.path.exists(os.path.join(root, "bin", h)):
            cp(os.path.join(root, "bin", h), os.path.join(b, h))
    # Program Files is read-only, so Python could never keep its translated files: ship them, or every start does it again
    if sys.version_info[:2] != tuple(map(int, ver.removeprefix("python").split("."))):
        sys.exit(f"run this with {ver}, the version in the bundle")
    subprocess.run([sys.executable, "-m", "compileall", "-q", "-j0", "--invalidation-mode", "unchecked-hash", os.path.join(out, "lib"), os.path.join(out, "desktop")])
    size = sum(os.path.getsize(os.path.join(d, f)) for d, _s, fs in os.walk(out) for f in fs)
    print(f"{out}: {size // 2 ** 20} MB, {len(os.listdir(b))} files in bin")


if __name__ == "__main__":
    main(*map(os.path.realpath, sys.argv[1:5]))
