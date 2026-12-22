#!/usr/bin/env python3
"""Two real phones (the app in two emulators) paired straight to each other: no computer, no pretend device.

  python3 tools/two_phones.py    needs emulator-5554 running and the debug app built; starts emulator-5556
                                 from the same AVD for the test and stops it after

Run by GitHub's check: this laptop hasn't the memory for two emulators."""
import os
import re
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
APK = os.path.join(ROOT, "android/app/build/outputs/apk/debug/app-debug.apk")
PKG = "io.github.sbferdous.orbitlink"
SDK = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT") or os.path.expanduser("~/Android/Sdk")
ADB = os.path.join(SDK, "platform-tools/adb")
A, B = "emulator-5554", "emulator-5556"


def adb(serial, *a):
    return subprocess.run([ADB, "-s", serial, *a], capture_output=True, text=True, timeout=180).stdout


def until(f, seconds=30):
    end = time.time() + seconds
    while time.time() < end:
        r = f()
        if r:
            return r
        time.sleep(1)
    return None


def start(serial, **extra):
    args = []
    for k, v in extra.items():
        args += ["--ez", k, "true" if v else "false"] if isinstance(v, bool) else ["--es", k, v]
    quoted = " ".join(f"'{a}'" if " " in a or "{" in a else a for a in args)
    adb(serial, "shell", f"am start -W --activity-single-top -n {PKG}/local.orbit.MainActivity {quoted}")


def said(serial, pattern):
    """The last match of `pattern` in the app's core log lines, or None."""
    found = re.findall(pattern, adb(serial, "logcat", "-d", "-s", "OrbitCore"))
    return found[-1] if found else None


def tap(serial, text):
    adb(serial, "shell", "uiautomator", "dump", "/sdcard/ui.xml")
    ui = adb(serial, "exec-out", "cat", "/sdcard/ui.xml")
    for node in re.findall(r"<node [^>]*>", ui):
        if text in node:
            x0, y0, x1, y1 = map(int, re.search(r'bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', node).groups())
            adb(serial, "shell", "input", "tap", str((x0 + x1) // 2), str((y0 + y1) // 2))
            return True
    return False


def main():
    results = []

    def check(name, ok):
        results.append(bool(ok))
        print("✓" if ok else "✗", name, flush=True)
        return ok

    second = None
    if B not in subprocess.run([ADB, "devices"], capture_output=True, text=True).stdout:
        avd = (adb(A, "emu", "avd", "name").split() or ["test"])[0]
        second = subprocess.Popen([os.path.join(SDK, "emulator/emulator"), "-avd", avd, "-port", "5556", "-read-only",
                                   "-no-window", "-no-audio", "-no-boot-anim", "-no-snapshot", "-gpu", "swiftshader_indirect"],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run([ADB, "-s", B, "wait-for-device"], timeout=600)
        if not until(lambda: adb(B, "shell", "getprop", "sys.boot_completed").strip() == "1", 600):
            return print("✗ the second emulator didn't start") or 1
    try:
        for s in (A, B):
            adb(s, "uninstall", PKG)
            adb(s, "install", "-g", APK)
            adb(s, "shell", "settings", "put", "global", "hide_error_dialogs", "1")
            adb(s, "shell", "input", "keyevent", "KEYCODE_WAKEUP")
            adb(s, "shell", "wm", "dismiss-keyguard")
            adb(s, "logcat", "-c")
            start(s, core_yes=True)
        ida = until(lambda: (start(A, core_id=True), said(A, r"me ([0-9a-f]{64})"))[1], 60)
        idb = until(lambda: (start(B, core_id=True), said(B, r"me ([0-9a-f]{64})"))[1], 60)
        if not check("both phones start the core", ida and idb):
            return 1

        # B shows its code, A scans it (B's owner says yes: core_yes)
        start(B, core_code=True)
        code = until(lambda: said(B, r"code (orbit://join\S+)"), 20)
        start(A, core_join=code or "none")
        check("two phones pair straight to each other", until(lambda: said(A, r"join: (Paired with .*)"), 60))
        check("each lists the other", until(lambda: "sdk_gphone" in adb(A, "shell", "uiautomator", "dump", "/dev/tty"), 30))

        start(A, core_ask=idb + ' {"t":"phone_stats"}')
        check("one reads the other's battery", until(lambda: said(A, r'answer: (\{.*"battery".*)'), 30))
        adb(A, "logcat", "-c")
        start(A, core_ask=idb + ' {"t":"ring"}')
        check("one rings the other", until(lambda: said(A, r'answer: (\{"ok":true.*)'), 30))
        start(A, core_ask=idb + ' {"t":"ring_stop"}')

        adb(B, "shell", f"run-as {PKG} sh -c \"echo 'from the other phone' > files/hello.txt\"")
        start(B, core_send=f"{ida} /data/user/0/{PKG}/files/hello.txt")
        check("a file goes from one to the other", until(
            lambda: "from the other phone" in adb(A, "shell", "cat", "/sdcard/Download/Orbit/hello.txt"), 60))

        # private things: B's owner is asked, says no; A is told
        start(B, core_yes=False)
        adb(A, "logcat", "-c")
        start(A, core_ask=idb + ' {"t":"sms_threads"}')
        asked = until(lambda: tap(B, "Don&apos;t allow") or tap(B, "Don't allow"), 40)
        check("texts need a yes on the phone that has them (said no)",
              asked and until(lambda: said(A, r'answer: (\{.*not allow.*)'), 30))

        for s in (A, B):
            crash = adb(s, "logcat", "-d", "-b", "crash")
            check(f"no crash on {s}", PKG not in crash)
    finally:
        if second:
            adb(B, "emu", "kill")
            second.wait(timeout=60)
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
