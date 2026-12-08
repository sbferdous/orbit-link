#!/usr/bin/env python3
"""The coffee cup in the system tray while Caffeine Mode is on (a StatusNotifierItem).

orbitd starts this when Caffeine Mode turns on and stops it when it turns off; it also quits on
its own if orbitd goes away. Clicking the cup opens Orbit Link. `--selftest` checks the icon.
"""
import os
import sys

import gi

gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, Gio, GLib  # noqa: E402

APP_ID = "io.github.sbferdous.OrbitLink"
PATH = "/StatusNotifierItem"
ACCENT = "#ff5a1f"  # Graphite's orange: readable on dark and light bars alike
CUP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets", "icons", "hicolor", "scalable",
                   "actions", "ph-coffee-fill-symbolic.svg")
XML = """<node><interface name="org.kde.StatusNotifierItem">
  <property name="Category" type="s" access="read"/><property name="Id" type="s" access="read"/>
  <property name="Title" type="s" access="read"/><property name="Status" type="s" access="read"/>
  <property name="IconName" type="s" access="read"/><property name="IconPixmap" type="a(iiay)" access="read"/>
  <property name="ToolTip" type="(sa(iiay)ss)" access="read"/><property name="ItemIsMenu" type="b" access="read"/>
  <method name="Activate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="SecondaryActivate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="ContextMenu"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="Scroll"><arg type="i" direction="in"/><arg type="s" direction="in"/></method>
</interface></node>"""


def pixmaps(svg_path=CUP, sizes=(16, 22, 24, 32, 48, 64)):
    """The cup in the accent colour, as SNI wants it: [(w, h, ARGB32 big-endian bytes)]."""
    with open(svg_path) as f:
        svg = f.read().replace('fill="#000000"', f'fill="{ACCENT}"')
    out = []
    for n in sizes:
        loader = GdkPixbuf.PixbufLoader.new_with_type("svg")
        loader.set_size(n, n)
        loader.write(svg.encode())
        loader.close()
        pb = loader.get_pixbuf()
        if not pb.get_has_alpha():
            pb = pb.add_alpha(False, 0, 0, 0)
        px, stride, argb = pb.get_pixels(), pb.get_rowstride(), bytearray()
        for y in range(n):
            row = px[y * stride:y * stride + n * 4]
            for x in range(0, n * 4, 4):
                argb += bytes((row[x + 3], row[x], row[x + 1], row[x + 2]))
        out.append((n, n, bytes(argb)))
    return out


def open_app():
    app = Gio.DesktopAppInfo.new(APP_ID + ".desktop")
    if app:
        app.launch([], None)


def main():
    icons = pixmaps()
    tip = ("", icons, "Caffeine Mode is on", "The laptop stays awake with the lid closed. Click to open Orbit Link.")
    props = {"Category": GLib.Variant("s", "ApplicationStatus"), "Id": GLib.Variant("s", "orbit-link-caffeine"),
             "Title": GLib.Variant("s", "Caffeine Mode"), "Status": GLib.Variant("s", "Active"),
             "IconName": GLib.Variant("s", ""), "IconPixmap": GLib.Variant("a(iiay)", icons),
             "ToolTip": GLib.Variant("(sa(iiay)ss)", tip), "ItemIsMenu": GLib.Variant("b", False)}
    loop = GLib.MainLoop()

    def call(_conn, _sender, _path, _iface, method, _args, inv):
        if method in ("Activate", "SecondaryActivate", "ContextMenu"):
            open_app()
        inv.return_value(None)

    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    bus.register_object(PATH, Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0], call,
                        lambda *a: props.get(a[4]), None)
    name = f"org.kde.StatusNotifierItem-{os.getpid()}-1"

    def register(*_):
        try:
            bus.call_sync("org.kde.StatusNotifierWatcher", "/StatusNotifierWatcher", "org.kde.StatusNotifierWatcher",
                          "RegisterStatusNotifierItem", GLib.Variant("(s)", (name,)), None,
                          Gio.DBusCallFlags.NONE, 2000, None)
        except GLib.Error:
            pass  # no tray on this desktop right now; we register again if one appears

    Gio.bus_own_name_on_connection(bus, name, Gio.BusNameOwnerFlags.NONE, register, None)
    Gio.bus_watch_name_on_connection(bus, "org.kde.StatusNotifierWatcher", Gio.BusNameWatcherFlags.NONE,
                                     lambda *a: register(), None)
    parent = os.getppid()
    GLib.timeout_add_seconds(5, lambda: os.getppid() == parent or loop.quit())  # orbitd gone: so is the cup
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, 15, lambda: loop.quit() or False)
    loop.run()


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        w, h, data = pixmaps(sizes=(22,))[0]
        assert (w, h, len(data)) == (22, 22, 22 * 22 * 4)
        opaque = [data[i:i + 4] for i in range(0, len(data), 4) if data[i] == 255]
        assert opaque and all(p[1:] == bytes.fromhex(ACCENT[1:]) for p in opaque), "cup not in the accent colour"
        print("tray selftest ok")
    else:
        main()
