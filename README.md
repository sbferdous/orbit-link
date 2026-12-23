<div align="center">

<img src="assets/io.github.sbferdous.OrbitLink.svg" width="96" alt="Orbit Link logo">

# Orbit Link

**Your Android phone and your Linux computer, as one.**

[![Latest release](https://img.shields.io/github/v/release/sbferdous/orbit-link?style=flat-square&color=ff5a1f&label=release)](https://github.com/sbferdous/orbit-link/releases/latest)
[![License: GPL-3.0-or-later](https://img.shields.io/badge/license-GPL--3.0--or--later-2e3035?style=flat-square)](LICENSE)
[![Linux](https://img.shields.io/badge/Linux-GTK%204-2e3035?style=flat-square&logo=linux&logoColor=white)](#install)
[![Android 10+](https://img.shields.io/badge/Android-10%2B-2e3035?style=flat-square&logo=android&logoColor=white)](#install)

[Install](#install) · [What it does](#what-it-does) · [How it works](#how-it-works) · [Privacy](#privacy-and-security) · [Build](#build-from-source)

</div>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/hero-dark.png">
  <img src="docs/screenshots/hero-light.png" alt="Orbit Link on a laptop next to the Orbit Link phone app">
</picture>

Orbit Link connects an Android phone and a Linux laptop over your own Wi‑Fi. The laptop shows and drives the
phone: notifications, messages, photos, files, apps, and the camera as a webcam. The phone drives the laptop:
touchpad, keyboard, media, commands and keep-awake. Everything goes over an encrypted link that you pair once,
with no account and no cloud. It aims to replace KDE Connect, plus the scrcpy commands people type by hand.

## A quick look

**On the laptop:** Home, Calls & messages, Apps, Files, then the light theme.

![A tour of the laptop app: home, gallery albums, messages, phone apps, files, and the light theme](docs/media/laptop-tour.gif)

<table>
<tr>
<td width="42%" align="center"><img src="docs/media/phone-tour.gif" alt="A tour of the phone app: home, monitor, apps, commands and touchpad" width="300"></td>
<td>

**On the phone:** the laptop at a glance, a live system monitor, the laptop's apps, one-tap commands and a
touchpad with a keyboard.

The phone app is a remote for the laptop. It shows the laptop's wallpaper, battery and CPU, controls what's
playing, and sets volume and brightness. You can lock the laptop or put it to sleep from the sofa.

Caffeine Mode keeps the laptop awake with the lid closed, can join the phone's hotspot, and switches off at
10% battery.

</td>
</tr>
</table>

*All screenshots and recordings use made-up demo data.*

## What it does

### On the laptop

<table>
<tr>
<td width="50%"><img src="docs/screenshots/messages.png" alt="Calls and messages: SMS threads and a conversation"></td>
<td width="50%"><img src="docs/screenshots/apps.png" alt="Apps: every phone app, pinned apps first"></td>
</tr>
<tr>
<td align="center"><b>Calls & messages:</b> read, reply, start new threads, call back</td>
<td align="center"><b>Apps:</b> open any phone app in its own laptop window</td>
</tr>
<tr>
<td><img src="docs/screenshots/files.png" alt="Files: browse the phone and send files both ways"></td>
<td><img src="docs/screenshots/albums.png" alt="Home with the gallery showing phone albums"></td>
</tr>
<tr>
<td align="center"><b>Files:</b> browse the phone, send files both ways</td>
<td align="center"><b>Gallery:</b> click a photo to open it, or drag it into any app</td>
</tr>
</table>

- **Home:** live notifications from the phone (reply and actions work), clipboard history, notes synced with
  the phone, the phone's gallery, battery, sound, storage, network and media controls.
- **Calls & messages:** SMS threads (read, reply, start new), call history with call-back.
- **Apps:** every phone app with its icon. Click to open it in its own laptop window (scrcpy). Pin apps,
  force stop or uninstall, drop an APK to install it.
- **Files:** browse the phone's storage, copy files over, send files and text to the phone.
- **Webcam:** the phone camera as a webcam, with a live preview; with v4l2loopback it also feeds video-call apps.
- **Phone as a second screen** (wlroots compositors: Sway, Hyprland, Mango). Drag the phone to where it sits on
  your desk and the screen layout follows.
- **Caffeine Mode:** keeps the laptop awake with the lid closed.
- **Light and dark**, or follow the system.

### On the phone

<table>
<tr>
<td align="center" width="20%"><picture><source media="(prefers-color-scheme: light)" srcset="docs/screenshots/phone/light-home.png"><img src="docs/screenshots/phone/dark-home.png" alt="Phone: Home"></picture><br><b>Home</b></td>
<td align="center" width="20%"><picture><source media="(prefers-color-scheme: light)" srcset="docs/screenshots/phone/light-touchpad.png"><img src="docs/screenshots/phone/dark-touchpad.png" alt="Phone: Touchpad"></picture><br><b>Touchpad</b></td>
<td align="center" width="20%"><picture><source media="(prefers-color-scheme: light)" srcset="docs/screenshots/phone/light-monitor.png"><img src="docs/screenshots/phone/dark-monitor.png" alt="Phone: Monitor"></picture><br><b>Monitor</b></td>
<td align="center" width="20%"><picture><source media="(prefers-color-scheme: light)" srcset="docs/screenshots/phone/light-apps.png"><img src="docs/screenshots/phone/dark-apps.png" alt="Phone: Apps"></picture><br><b>Apps</b></td>
<td align="center" width="20%"><picture><source media="(prefers-color-scheme: light)" srcset="docs/screenshots/phone/light-commands.png"><img src="docs/screenshots/phone/dark-commands.png" alt="Phone: Commands"></picture><br><b>Commands</b></td>
</tr>
</table>

- **Home:** the laptop with its wallpaper and one panel you switch: battery (last 24 hours, power modes), system, music with
  the song's words, controls (brightness, microphone, where sound comes out) and notes. A volume bar while something plays, and
  a drawer of shortcuts you arrange yourself. Its background takes the music's or the wallpaper's colours, or stays plain.
- **Touchpad and keyboard** for the laptop: tap to click, two fingers to scroll, Enter/Esc/Tab and arrow keys.
- **Files:** send files, photos or whole folders to any folder on the laptop; browse the laptop's home folder and
  get files or folders onto the phone. Live progress and speed.
- **Apps:** search the laptop's apps and open them **on the phone**, like a phone app (Mango): the app gets a screen
  of its own at the phone's size, and goes back to the laptop's screen when you close it. Or open them on the laptop.
- **Monitor** (tap the System panel on Home): a btop-style view of the laptop's CPU cores, memory, network, disks and processes.
- **Commands:** your own buttons for the laptop (lock, sleep, screenshot, any shell command), with "ask before
  running" for the risky ones.
- **Notes** shared with the laptop, and **Share → Orbit Link** sends files and text to the laptop.

## Install

> [!NOTE]
> Orbit Link is new. It is used every day on Fedora, and the packages are tested in clean Fedora 43,
> Ubuntu 24.04, Arch and openSUSE Tumbleweed containers.

**Any Linux:** the install script picks the right package for your system.

```sh
curl -fsSL https://raw.githubusercontent.com/sbferdous/orbit-link/main/install.sh | sh
```

| System | Command |
|---|---|
| Fedora | `sudo dnf copr enable sbferdous/orbit-link && sudo dnf install orbit-link` |
| Ubuntu 24.04+ | `sudo add-apt-repository ppa:sbferdous/orbit-link && sudo apt install orbit-link` |
| Debian | the `.deb` from the [latest release](https://github.com/sbferdous/orbit-link/releases/latest) (or the script above) |
| Arch | the `.pkg.tar.zst` from the [latest release](https://github.com/sbferdous/orbit-link/releases/latest): `sudo pacman -U orbit-link-*.pkg.tar.zst` (AUR package planned) |

**Android:** [download the APK](https://github.com/sbferdous/orbit-link/releases/latest/download/orbit-link.apk)
(Android 10 or newer). IzzyOnDroid and Obtainium are planned.

### Getting started

1. Open **Orbit Link** on the laptop. Its setup guide checks what is missing on your system and tells you
   how to fix it.
2. Scan the guide's first QR code with the phone to download the phone app.
3. Open the phone app and scan the pairing code. That's it: the phone finds the laptop on its own from now on.

<details>
<summary><b>Laptop requirements</b></summary>

- Python 3.11+, GTK 4 with libadwaita 1.5+, python-evdev
- Access to `/dev/uinput` for the touchpad and keyboard (the packages add a udev rule)
- Used when present: `adb` and `scrcpy` 3.0+ (mirroring, apps in windows, webcam), `wayvnc` and `wlr-randr`
  (second screen), NetworkManager (hotspot), PipeWire, GStreamer's GTK 4 sink

</details>

## From the terminal

```sh
orbit-link status              # is the phone connected, its battery, Caffeine Mode
orbit-link send photo.jpg      # files land in the phone's Downloads
echo hello | orbit-link clip   # text onto the phone's clipboard
orbit-link ring                # find my phone (orbit-link ring stop)
orbit-link caffeine on         # stay awake with the lid closed
```

It exits non-zero when the phone isn't connected, so scripts can tell.

## How it works

```mermaid
flowchart LR
    phone["📱 Orbit Link app<br/>(Kotlin, Jetpack Compose)"]
    subgraph laptop["Linux laptop"]
        service["orbit-link service<br/>(Python asyncio)"]
        window["Orbit Link window<br/>(GTK 4 + libadwaita)"]
        desktop["Desktop<br/>uinput · MPRIS · clipboard"]
    end
    phone <-- "TLS WebSocket :47391<br/>pinned certificate" --> service
    phone -. "UDP :47392<br/>find the laptop" .-> service
    window <-- "unix socket" --> service
    service --> desktop
    window -- "adb + scrcpy<br/>mirroring, apps, webcam" --> phone
    phone -- "VNC :47393<br/>second screen" --> desktop
```

The phone connects to the laptop's `orbit-link` service over a TLS WebSocket (port 47391) whose self-signed
certificate is pinned at pairing. It finds the laptop with a UDP broadcast (port 47392). The laptop window
talks to the service over a local unix socket. Mirroring, apps in windows and the webcam use `adb` and
`scrcpy` over Wi‑Fi; the second screen is a virtual output streamed with `wayvnc` (port 47393).

| Part | Tech | Code |
|---|---|---|
| Laptop window | Python, GTK 4 + libadwaita | [`desktop/orbit.py`](desktop/orbit.py) |
| Laptop service | Python asyncio, websockets | [`desktop/orbitd.py`](desktop/orbitd.py) |
| Second screen | wlroots virtual output + wayvnc | [`desktop/screen.py`](desktop/screen.py) |
| Android app | Kotlin, Jetpack Compose | [`android/`](android/) |

## Privacy and security

- **No account, no cloud, no telemetry.** Phone and laptop talk directly on your own network.
- **Encrypted and pinned.** All traffic is TLS. The phone pins the laptop's certificate when you pair, so
  another machine on the Wi‑Fi can't pretend to be your laptop.
- **One-time pairing codes.** A code expires after five minutes and stops working after five wrong tries.
  Pairing gives the phone a long-lived token; the laptop stores only its hash.
- **You decide what runs.** Commands can ask on the phone before they run, and unpairing from either side
  cuts the phone off.
- **Song words only if you ask.** The music player can show a song's words. It asks lrclib.net for them only
  after you turn that on, and sends just the song's name, artist, album and length. Answers are kept on your
  device, so each song is asked once.

## Build from source

Laptop side (nothing to compile):

```sh
make check          # self-tests for the service and the system checks
make install-user   # install for this user into ~/.local and start the service
```

Android app:

```sh
cd android && ./gradlew assembleDebug
```

## Roadmap

- AUR package, IzzyOnDroid and F-Droid listings
- Flatpak
- Windows support for the laptop side
- Away mode over Tailscale, so the phone keeps working when it isn't on the same Wi‑Fi (being discussed)

Bug reports and ideas are welcome in [Issues](https://github.com/sbferdous/orbit-link/issues).

## License

GPL-3.0-or-later. Icons: Phosphor (MIT); fonts: Manrope and JetBrains Mono (OFL). See
[`THIRD-PARTY.md`](THIRD-PARTY.md).
