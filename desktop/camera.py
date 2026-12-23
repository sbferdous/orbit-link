"""The phone's camera on this computer, over Orbit Link's own link: a picture for the Webcam page, and a camera that
video calls can pick (Linux: v4l2loopback; Windows: Orbit Link Camera, our own small driver in engine/camera).
It works on a thread of its own, so the window never waits for a picture."""
import json
import os
import struct
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))  # python -I leaves this folder out
import h264  # noqa: E402
import place  # noqa: E402

OUT = (1280, 720)  # what video calls get, whatever shape the phone sends


def planes(pic, turn=0, flip=False):
    """A decoded picture (h264.Decoder) -> its Y, U and V as Pillow images, turned clockwise and mirrored if asked."""
    from PIL import Image
    w, h, (sy, suv), (y, u, v) = pic
    cw, ch = (w + 1) // 2, (h + 1) // 2
    out = [Image.frombuffer("L", size, data, "raw", "L", stride, 1) for size, data, stride in (((w, h), y, sy), ((cw, ch), u, suv), ((cw, ch), v, suv))]
    if turn % 360:
        way = {90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_90}[turn % 360]  # Pillow counts the other way
        out = [p.transpose(way) for p in out]
    return [p.transpose(Image.Transpose.FLIP_LEFT_RIGHT) for p in out] if flip else out


def fitted(yuv, size=OUT):
    """The same three, inside `size` with black beside or above a picture of another shape."""
    from PIL import Image
    w, h = yuv[0].size
    if (w, h) == size:
        return yuv
    k = min(size[0] / w, size[1] / h)
    nw, nh = int(w * k) // 2 * 2, int(h * k) // 2 * 2
    x, y = (size[0] - nw) // 4 * 2, (size[1] - nh) // 4 * 2
    out = []
    for p, d, black in zip(yuv, (1, 2, 2), (16, 128, 128)):
        full = Image.new("L", (size[0] // d, size[1] // d), black)
        full.paste(p.resize((nw // d, nh // d), Image.Resampling.BILINEAR), (x // d, y // d))
        out.append(full)
    return out


class Loopback:
    """Linux: a /dev/video made by v4l2loopback."""

    def __init__(self, path):
        import fcntl
        self.fd = os.open(path, os.O_RDWR)
        w, h = OUT
        # struct v4l2_format: type VIDEO_OUTPUT, then width, height, YU12, no interlacing, bytes a line, size, sRGB
        fmt = bytearray(struct.pack("<I4xIIIIIII", 2, w, h, 0x32315559, 1, w, w * h * 3 // 2, 8).ljust(208, b"\0"))
        fcntl.ioctl(self.fd, 0xc0d05605, fmt)  # VIDIOC_S_FMT

    def write(self, yuv):
        os.write(self.fd, b"".join(p.tobytes() for p in yuv))

    def close(self):
        os.close(self.fd)


class Shared:
    """Windows: a piece of memory our camera driver reads inside the video-call app. 16 bytes (a counter, the size),
    then the picture as NV12."""
    NAME = "OrbitLinkCamera"

    def __init__(self):
        import mmap
        self.n, self.m = 0, mmap.mmap(-1, 32 + OUT[0] * OUT[1] * 3 // 2, tagname=self.NAME)
        self.m[4:16] = struct.pack("<III", *OUT, 1)

    def write(self, yuv):
        from PIL import Image
        y, u, v = yuv
        data = y.tobytes() + Image.merge("LA", (u, v)).tobytes()
        self.n += 1
        self.m[0:4] = struct.pack("<I", self.n * 2 - 1)  # odd: being written
        self.m[32:32 + len(data)] = data
        self.m[0:4] = struct.pack("<I", self.n * 2)

    def close(self):
        self.m[12:16] = struct.pack("<I", 0)  # the driver shows its "waiting" picture again
        self.m.close()


def driver():
    """Is there a camera video calls can pick? Linux: the loopback device. Windows: our driver, registered by the installer."""
    if not place.WIN:
        import glob
        return next(("/dev/" + os.path.basename(d) for d in sorted(glob.glob("/sys/devices/virtual/video4linux/video*"))), None)
    import winreg
    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Classes\CLSID\{6B0E4C1D-2F4A-4C58-9A1E-0B7D31C5A9F2}\InprocServer32"))
        return "Orbit Link Camera"
    except OSError:
        return None


class Camera:
    """start() asks the phone; picture(yuv) and state(dict) are called on the camera's thread."""

    def __init__(self, picture, state):
        self.picture, self.state, self.sock, self.turn, self.flip, self.fixed = picture, state, None, 0, False, 0

    def start(self, **want):
        self.want = want
        threading.Thread(target=self.run, daemon=True).start()

    def set(self, turn=0, flip=False, **want):
        """turn, flip: done here; the rest is the phone's (facing, max, zoom)."""
        self.fixed, self.flip = turn, flip
        if want and want != self.want and self.sock:
            self.want = want
            self.sock.sendall((json.dumps({"t": "camera", **want}) + "\n").encode())

    def stop(self):
        s, self.sock = self.sock, None
        if s:
            try:
                s.shutdown(2)
            except OSError:
                pass

    def run(self):
        out = dec = None
        why = ""
        try:
            s = self.sock = place.dial()
            f = s.makefile("rb")
            f.readline()  # the service greets with its state
            s.sendall((json.dumps({"t": "camera", **self.want}) + "\n").encode())
            dec = h264.decoder()
            dev = driver()
            out = (Shared() if place.WIN else Loopback(dev)) if dev else None
            while self.sock and len(head := f.read(5)) == 5:
                data = f.read(int.from_bytes(head[1:], "big"))
                if head[:1] != b"V":
                    e = json.loads(data)
                    if e.get("state") == "off":
                        why = e.get("why") or "The camera stopped"
                        break
                    self.turn = e.get("turn", self.turn)
                    self.state(e)
                    continue
                pic = dec.decode(data[2:])
                if pic:
                    yuv = planes(pic, self.turn + self.fixed, self.flip)
                    if out:
                        out.write(fitted(yuv))
                    self.picture(yuv)
        except (OSError, ValueError, TypeError) as e:
            why = why or (str(e) if self.sock else "")
        finally:
            for x in (out, dec):
                if x:
                    x.close()
            if self.sock:
                self.sock.close()
                self.sock = None
            self.state({"state": "off", "why": why})


def texture(yuv):
    """For the window: the three planes as one GTK picture."""
    w, h = yuv[0].size
    return h264.texture((w, h, (w, yuv[1].size[0]), tuple(p.tobytes() for p in yuv)))


def selftest():
    y = bytes(range(8)) * 4  # 8×4, counting to the right
    pic = (8, 4, (8, 4), (y, bytes([100]) * 8, bytes([200]) * 8))
    up = planes(pic)
    assert up[0].size == (8, 4) and up[0].getpixel((7, 0)) == 7 and up[2].getpixel((0, 0)) == 200
    right = planes(pic, 90)
    assert right[0].size == (4, 8) and right[0].getpixel((0, 7)) == 7  # a quarter clockwise: the right side is now below
    assert planes(pic, 0, True)[0].getpixel((0, 0)) == 7
    tall = fitted(right, (32, 16))
    assert tall[0].size == (32, 16) and tall[0].getpixel((0, 0)) == 16 and tall[1].size == (16, 8) and tall[1].getpixel((8, 4)) == 100
    print("camera selftest ok")


if __name__ == "__main__" and sys.argv[1:] == ["--selftest"]:
    selftest()
