# Orbit Link

**Your Android phone and your Linux computer, as one.**

Orbit Link connects an Android phone and a Linux laptop over your own Wi‑Fi. The laptop shows and drives the
phone (notifications, messages, photos, files, apps, the camera as a webcam), and the phone drives the laptop
(touchpad, keyboard, media, commands, keep-awake). Everything goes over an encrypted link that you pair once.
It aims to replace KDE Connect, plus the scrcpy commands people type by hand.

![Orbit Link on the laptop: notifications, clipboard, notes, gallery and phone status](docs/screenshots/home-dark.png)

<table>
<tr>
<td><img src="docs/screenshots/home-light.png" alt="Home page, light theme"></td>
<td><img src="docs/screenshots/files.png" alt="Files: browse the phone and send files both ways"></td>
</tr>
<tr>
<td align="center">Light theme</td>
<td align="center">Files, both ways</td>
</tr>
</table>

*Screenshots use made-up demo data.*

## What it does

**On the laptop**
- **Home:** live notifications from the phone (reply and actions work), clipboard history, notes synced with
  the phone, the phone's gallery (click a photo to open it, or drag it into any app), battery, sound,
  storage, network and media controls.
- **Calls & messages:** SMS threads (read, reply, start new), call history with call-back.
- **Apps:** every phone app with its icon. Click to open it in its own laptop window (scrcpy). Pin apps,
  force stop or uninstall, drop an APK to install it.
- **Files:** browse the phone's storage, copy files over, send files and text to the phone.
- **Webcam:** the phone camera as a webcam, with a live preview; with v4l2loopback it also feeds video-call apps.
- **Phone as a second screen** (wlroots compositors: Sway, Hyprland, Mango).
- **Caffeine Mode:** keeps the laptop awake with the lid closed, can join the phone's hotspot, and switches
  off at 10% battery.

**On the phone**
- Touchpad and keyboard for the laptop, laptop media controls, volume and brightness.
- A btop-style monitor of the laptop's CPU, RAM and processes.
- Launch laptop apps, and your own command buttons (with "ask before running").
- Share → Orbit Link sends files and text to the laptop.

## Install

> The packages and release appear with the first release (v0.1.0).

```sh
curl -fsSL https://raw.githubusercontent.com/sbferdous/orbit-link/main/install.sh | sh   # any Linux
sudo dnf copr enable sbferdous/orbit-link && sudo dnf install orbit-link                  # Fedora
sudo add-apt-repository ppa:sbferdous/orbit-link && sudo apt install orbit-link           # Ubuntu 24.04+
yay -S orbit-link                                                                          # Arch
```

**Android:** [download the APK](https://github.com/sbferdous/orbit-link/releases/latest/download/orbit-link.apk) from the [latest release](https://github.com/sbferdous/orbit-link/releases/latest)
(Android 10 or newer). IzzyOnDroid and Obtainium are planned. Windows is planned too.

Then open Orbit Link on the laptop; its setup guide checks what is missing on your system and pairs the phone
with a QR code.

**Laptop requirements:** Python 3.11+, GTK 4 with libadwaita 1.5+, python-evdev, access to `/dev/uinput`
(the packages add a udev rule). Used when present: `adb` and `scrcpy` 3.0+ (mirroring, apps in windows,
webcam), `wayvnc` and `wlr-randr` (second screen), NetworkManager (hotspot), PipeWire, GStreamer's GTK 4 sink.

## How it works

The phone connects to the laptop's `orbit-link` service over a TLS WebSocket (port 47391) whose self-signed
certificate is pinned at pairing; it finds the laptop with a UDP broadcast (port 47392). Pairing gives the phone
a long-lived token, and the laptop stores only its hash. The laptop window talks to the service over a local
unix socket.

| Part | Tech |
|---|---|
| Laptop window | Python, GTK 4 + libadwaita (`desktop/orbit.py`) |
| Laptop service | Python asyncio (`desktop/orbitd.py`) |
| Android app | Kotlin, Jetpack Compose (`android/`) |

Self-tests: `python3 -I desktop/orbit.py --selftest` and `python3 -I desktop/orbitd.py --selftest`.

## Status

Early (0.1.0). Used every day on the author's Fedora laptop and Android phone; packages were tested in clean
Fedora 43, Ubuntu 24.04, Arch and openSUSE Tumbleweed containers. Bug reports are welcome.

## License

GPL-3.0-or-later. Icons: Phosphor (MIT); fonts: Manrope and JetBrains Mono (OFL). See `THIRD-PARTY.md`.
