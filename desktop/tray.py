#!/usr/bin/env python3
"""Orbit Link's coffee cup in the system tray (a StatusNotifierItem with a small menu).

orbitd starts it with the service. Orange cup: Caffeine Mode is on; grey outline: off.
Left click turns Caffeine Mode on or off; right click: that, and Open Orbit Link.
It follows the service over its local socket, like the window does, and quits when orbitd goes away.
`--selftest` checks the icons and the menu.
"""
import json
import os
import socket
import sys
import threading
import time

import gi

gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, Gio, GLib  # noqa: E402

APP_ID = "io.github.sbferdous.OrbitLink"
PATH, MENU = "/StatusNotifierItem", "/MenuBar"
SOCK = os.path.join(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"), "orbit", "orbitd.sock")
ON, OFF = "#ff5a1f", "#8d9096"  # Graphite's orange / muted grey: both readable on dark and light bars
ICONS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets", "icons", "hicolor", "scalable", "actions")
XML = """<node><interface name="org.kde.StatusNotifierItem">
  <property name="Category" type="s" access="read"/><property name="Id" type="s" access="read"/>
  <property name="Title" type="s" access="read"/><property name="Status" type="s" access="read"/>
  <property name="IconName" type="s" access="read"/><property name="IconPixmap" type="a(iiay)" access="read"/>
  <property name="ToolTip" type="(sa(iiay)ss)" access="read"/><property name="ItemIsMenu" type="b" access="read"/>
  <property name="Menu" type="o" access="read"/>
  <method name="Activate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="SecondaryActivate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="ContextMenu"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="Scroll"><arg type="i" direction="in"/><arg type="s" direction="in"/></method>
  <signal name="NewIcon"/><signal name="NewToolTip"/><signal name="NewTitle"/>
</interface>
<interface name="com.canonical.dbusmenu">
  <property name="Version" type="u" access="read"/><property name="TextDirection" type="s" access="read"/>
  <property name="Status" type="s" access="read"/><property name="IconThemePath" type="as" access="read"/>
  <method name="GetLayout"><arg type="i" direction="in"/><arg type="i" direction="in"/><arg type="as" direction="in"/>
    <arg type="u" direction="out"/><arg type="(ia{sv}av)" direction="out"/></method>
  <method name="GetGroupProperties"><arg type="ai" direction="in"/><arg type="as" direction="in"/>
    <arg type="a(ia{sv})" direction="out"/></method>
  <method name="GetProperty"><arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="out"/></method>
  <method name="Event"><arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="in"/>
    <arg type="u" direction="in"/></method>
  <method name="EventGroup"><arg type="a(isvu)" direction="in"/><arg type="ai" direction="out"/></method>
  <method name="AboutToShow"><arg type="i" direction="in"/><arg type="b" direction="out"/></method>
  <method name="AboutToShowGroup"><arg type="ai" direction="in"/><arg type="ai" direction="out"/>
    <arg type="ai" direction="out"/></method>
  <signal name="LayoutUpdated"><arg type="u"/><arg type="i"/></signal>
</interface></node>"""
CAFFEINE, OPEN = 1, 3  # menu item ids


def pixmaps(svg_path, colour, sizes=(16, 22, 24, 32, 48, 64)):
    """An icon in one colour, as SNI wants it: [(w, h, ARGB32 big-endian bytes)]."""
    with open(svg_path) as f:
        svg = f.read().replace('fill="#000000"', f'fill="{colour}"')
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


def menu_layout(awake):
    """The dbusmenu tree: (id, props, children)."""
    item = lambda i, props: GLib.Variant("(ia{sv}av)", (i, props, []))
    return (0, {"children-display": GLib.Variant("s", "submenu")}, [
        item(CAFFEINE, {"label": GLib.Variant("s", "Caffeine Mode"),
                        "toggle-type": GLib.Variant("s", "checkmark"),
                        "toggle-state": GLib.Variant("i", 1 if awake else 0)}),
        item(2, {"type": GLib.Variant("s", "separator")}),
        item(OPEN, {"label": GLib.Variant("s", "Open Orbit Link")}),
    ])


class Service:
    """orbitd's local socket: follows Caffeine Mode, and asks to change it."""

    def __init__(self, changed):
        self.changed, self.f, self.n = changed, None, 0
        threading.Thread(target=self.follow, daemon=True).start()

    def follow(self):
        while True:
            try:
                s = socket.socket(socket.AF_UNIX)
                s.connect(SOCK)
                self.f = s.makefile("rw")
                for line in self.f:
                    m = json.loads(line)
                    if m.get("t") == "snapshot" and "awake" in m:
                        GLib.idle_add(self.changed, bool(m["awake"]))
                    elif m.get("t") == "awake":
                        GLib.idle_add(self.changed, bool(m.get("on")))
            except (OSError, ValueError):
                pass
            self.f = None
            time.sleep(3)  # the service is restarting: try again

    def set_awake(self, on):
        if self.f:
            self.n += 1
            try:
                self.f.write(json.dumps({"t": "awake", "on": on, "id": self.n}) + "\n")
                self.f.flush()
            except OSError:
                pass


def open_app():
    app = Gio.DesktopAppInfo.new(APP_ID + ".desktop")
    if app:
        app.launch([], None)


def main():
    cups = {True: pixmaps(os.path.join(ICONS, "ph-coffee-fill-symbolic.svg"), ON),
            False: pixmaps(os.path.join(ICONS, "ph-coffee-symbolic.svg"), OFF)}
    st = {"awake": False, "rev": 1}
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    node = Gio.DBusNodeInfo.new_for_xml(XML)

    def sni_props():
        on = st["awake"]
        tip = ("", cups[on], "Caffeine Mode " + ("on" if on else "off"),
               "The laptop stays awake with the lid closed. Click to turn it off." if on
               else "Click to keep the laptop awake with the lid closed.")
        return {"Category": GLib.Variant("s", "ApplicationStatus"), "Id": GLib.Variant("s", "orbit-link"),
                "Title": GLib.Variant("s", "Orbit Link"), "Status": GLib.Variant("s", "Active"),
                "IconName": GLib.Variant("s", ""), "IconPixmap": GLib.Variant("a(iiay)", cups[on]),
                "ToolTip": GLib.Variant("(sa(iiay)ss)", tip), "ItemIsMenu": GLib.Variant("b", False),
                "Menu": GLib.Variant("o", MENU)}

    def changed(on):
        if on != st["awake"]:
            st["awake"], st["rev"] = on, st["rev"] + 1
            for sig in ("NewIcon", "NewToolTip"):
                bus.emit_signal(None, PATH, "org.kde.StatusNotifierItem", sig, None)
            bus.emit_signal(None, MENU, "com.canonical.dbusmenu", "LayoutUpdated", GLib.Variant("(ui)", (st["rev"], 0)))
        return False

    service = Service(changed)
    toggle = lambda: service.set_awake(not st["awake"])

    def sni_call(_c, _s, _p, _i, method, _args, inv):
        if method == "Activate":
            toggle()
        elif method == "SecondaryActivate":
            open_app()
        inv.return_value(None)

    def menu_call(_c, _s, _p, _i, method, args, inv):
        if method == "GetLayout":
            inv.return_value(GLib.Variant("(u(ia{sv}av))", (st["rev"], menu_layout(st["awake"]))))
        elif method == "GetGroupProperties":
            items = {i: p for i, p, _ in [v.unpack() for v in menu_layout(st["awake"])[2]]}
            ids = args.unpack()[0] or list(items)
            inv.return_value(GLib.Variant("(a(ia{sv}))", ([(i, {k: GLib.Variant(
                "s" if isinstance(v, str) else "i", v) for k, v in items[i].items()}) for i in ids if i in items],)))
        elif method == "GetProperty":
            inv.return_value(GLib.Variant("(v)", (GLib.Variant("s", ""),)))
        elif method in ("Event", "EventGroup"):
            events = [args.unpack()[:2]] if method == "Event" else [e[:2] for e in args.unpack()[0]]
            for i, kind in events:
                if kind == "clicked":
                    GLib.idle_add(lambda i=i: (toggle() if i == CAFFEINE else open_app() if i == OPEN else None) and False)
            inv.return_value(None if method == "Event" else GLib.Variant("(ai)", ([],)))
        elif method == "AboutToShow":
            inv.return_value(GLib.Variant("(b)", (False,)))
        else:  # AboutToShowGroup
            inv.return_value(GLib.Variant("(aiai)", ([], [])))

    menu_props = {"Version": GLib.Variant("u", 3), "TextDirection": GLib.Variant("s", "ltr"),
                  "Status": GLib.Variant("s", "normal"), "IconThemePath": GLib.Variant("as", [])}
    bus.register_object(PATH, node.interfaces[0], sni_call, lambda *a: sni_props().get(a[4]), None)
    bus.register_object(MENU, node.interfaces[1], menu_call, lambda *a: menu_props.get(a[4]), None)
    name = f"org.kde.StatusNotifierItem-{os.getpid()}-1"

    def register(*_):
        try:
            bus.call_sync("org.kde.StatusNotifierWatcher", "/StatusNotifierWatcher", "org.kde.StatusNotifierWatcher",
                          "RegisterStatusNotifierItem", GLib.Variant("(s)", (name,)), None,
                          Gio.DBusCallFlags.NONE, 2000, None)
        except GLib.Error:
            pass  # no tray on this desktop right now; we register again if one appears

    loop = GLib.MainLoop()
    Gio.bus_own_name_on_connection(bus, name, Gio.BusNameOwnerFlags.NONE, register, None)
    Gio.bus_watch_name_on_connection(bus, "org.kde.StatusNotifierWatcher", Gio.BusNameWatcherFlags.NONE,
                                     lambda *a: register(), None)
    parent = os.getppid()
    GLib.timeout_add_seconds(5, lambda: os.getppid() == parent or loop.quit())  # orbitd gone: so is the cup
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, 15, lambda: loop.quit() or False)
    loop.run()


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        for svg, colour in (("ph-coffee-fill-symbolic.svg", ON), ("ph-coffee-symbolic.svg", OFF)):
            w, h, data = pixmaps(os.path.join(ICONS, svg), colour, sizes=(22,))[0]
            assert (w, h, len(data)) == (22, 22, 22 * 22 * 4)
            opaque = [data[i:i + 4] for i in range(0, len(data), 4) if data[i] == 255]
            assert opaque and all(p[1:] == bytes.fromhex(colour[1:]) for p in opaque), svg
        root = GLib.Variant("(ia{sv}av)", menu_layout(True))
        assert root.unpack()[2][0][1]["toggle-state"] == 1 and menu_layout(False)[2][0].unpack()[1]["toggle-state"] == 0
        print("tray selftest ok")
    else:
        main()
