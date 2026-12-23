"""H.264 pictures straight into GTK textures with Cisco's openh264, for systems without GStreamer's GTK sink (Windows)."""
import ctypes
import ctypes.util
import glob
import os
import sys


class Param(ctypes.Structure):
    _fields_ = [("name", ctypes.c_char_p), ("cpu", ctypes.c_uint), ("layer", ctypes.c_ubyte), ("conceal", ctypes.c_int),
                ("parse_only", ctypes.c_bool), ("vsize", ctypes.c_uint), ("vtype", ctypes.c_int)]


class Info(ctypes.Structure):
    _fields_ = [("ready", ctypes.c_int), ("t_in", ctypes.c_ulonglong), ("t_out", ctypes.c_ulonglong), ("w", ctypes.c_int), ("h", ctypes.c_int),
                ("format", ctypes.c_int), ("stride", ctypes.c_int * 2), ("dst", ctypes.POINTER(ctypes.c_ubyte) * 3)]


def find():
    if sys.platform == "win32":
        here = glob.glob(os.path.join(os.path.dirname(sys.executable), "libopenh264-*.dll")) + glob.glob(os.path.join(os.path.dirname(sys.executable), "openh264-*.dll"))
        return here[0] if here else None
    return ctypes.util.find_library("openh264")


class Decoder:
    """decode(bytes of one picture) -> (width, height, strides, planes Y U V as bytes) or None while it has nothing to show."""

    def __init__(self):
        lib = ctypes.CDLL(find())
        self.d = ctypes.c_void_p()
        if lib.WelsCreateDecoder(ctypes.byref(self.d)):
            raise OSError("openh264 didn't start")
        vt = ctypes.cast(ctypes.cast(self.d, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        fn = lambda i, *a: ctypes.CFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *a)(vt[i])  # noqa: E731 -- the C++ object's table of functions
        # vsize, vtype: AVC; conceal 2: show the last good part of a damaged picture
        self.p = Param(None, 0, 255, 2, False, 8, 0)
        if fn(0, ctypes.POINTER(Param))(self.d, ctypes.byref(self.p)):
            raise OSError("openh264 didn't start")
        self.run = fn(3, ctypes.c_char_p, ctypes.c_int, ctypes.POINTER(ctypes.POINTER(ctypes.c_ubyte) * 3), ctypes.POINTER(Info))
        self.end, self.free, self.lib = fn(1), lib.WelsDestroyDecoder, lib
        self.free.argtypes = [ctypes.c_void_p]

    def decode(self, data):
        i, planes = Info(), (ctypes.POINTER(ctypes.c_ubyte) * 3)()
        self.run(self.d, data, len(data), ctypes.byref(planes), ctypes.byref(i))
        if i.ready != 1 or not planes[0]:
            return None
        sy, suv, half = i.stride[0], i.stride[1], (i.h + 1) // 2
        return i.w, i.h, (sy, suv), (ctypes.string_at(planes[0], sy * i.h), ctypes.string_at(planes[1], suv * half), ctypes.string_at(planes[2], suv * half))

    def close(self):
        if self.d:
            self.end(self.d)
            self.free(self.d)
            self.d = None


def texture(pic):
    """That picture as a Gdk.Texture; the graphics card turns YUV into colours."""
    from gi.repository import Gdk, GLib
    w, h, (sy, suv), (y, u, v) = pic
    b = Gdk.MemoryTextureBuilder()
    b.set_format(Gdk.MemoryFormat.G8_B8_R8_420)
    b.set_width(w)
    b.set_height(h)
    b.set_bytes(GLib.Bytes.new(y + u + v))
    for plane, (at, stride) in enumerate(((0, sy), (len(y), suv), (len(y) + len(u), suv))):
        b.set_offset(plane, at)
        b.set_stride_for_plane(plane, stride)
    c = Gdk.CicpParams()
    c.set_color_primaries(1)
    c.set_transfer_function(13)  # sRGB: what the phone's screen is
    c.set_matrix_coefficients(6 if max(w, h) < 1280 else 1)
    c.set_range(Gdk.CicpRange.NARROW)
    b.set_color_state(c.build_color_state())
    return b.build()
