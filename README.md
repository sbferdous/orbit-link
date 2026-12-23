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
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/hero-dark.webp">
  <img src="docs/screenshots/hero-light.webp" alt="Orbit Link on a computer next to the Orbit Link phone app">
</picture>

Orbit Link connects an Android phone and a Linux computer over your own Wi‑Fi. The computer shows and drives the
phone: notifications, messages, photos, files, apps, and the camera as a webcam. The phone drives the computer:
touchpad, keyboard, drawing tablet, music, commands and keep-awake, and it makes a good desk clock when you're done.
Everything goes over an encrypted link that you pair once, with no account and nothing kept in a cloud. It aims to
replace KDE Connect, plus the scrcpy commands people type by hand.

## A quick look

**On the computer:** the gallery, a photo full size, then the music player with the song's words.

![A tour of the computer app: the gallery, one photo full size, and the music player](docs/media/laptop-tour.gif)

<table>
<tr>
<td width="42%" align="center"><img src="docs/media/phone-tour.gif" alt="A tour of the phone app: the volume bar, battery, system and notes" width="300"></td>
<td>

**On the phone:** one screen, no scrolling. The computer on top, and one panel you switch: battery, system, music,
controls or notes.

Drag the volume, change the power mode, tick off the shopping list, or lock the computer from the sofa. The drawer at
the bottom holds up to 16 shortcuts in the order you like.

Caffeine Mode keeps a laptop awake with the lid closed, can join the phone's hotspot, and switches off at
10% battery.

</td>
</tr>
</table>

*All screenshots and recordings use made-up demo data.*

## What it does

### On the computer

<table>
<tr>
<td width="50%"><img src="docs/screenshots/messages.webp" alt="Calls and messages: SMS threads and a conversation"></td>
<td width="50%"><img src="docs/screenshots/albums.webp" alt="The phone's gallery, full size"></td>
</tr>
<tr>
<td align="center"><b>Calls & messages:</b> read, reply, start new threads, call back</td>
<td align="center"><b>Gallery:</b> open, edit, or drag a photo into any app</td>
</tr>
<tr>
<td><img src="docs/screenshots/player.webp" alt="The music player with the song's words"></td>
<td><img src="docs/screenshots/notes.webp" alt="Notes with a checklist and a reminder"></td>
</tr>
<tr>
<td align="center"><b>Music:</b> what the phone plays, with the song's words</td>
<td align="center"><b>Notes:</b> checklists, reminders, timers, on both screens</td>
</tr>
<tr>
<td><img src="docs/screenshots/whiteboard.webp" alt="The shared whiteboard"></td>
<td><img src="docs/screenshots/files.webp" alt="Files: browse the phone and send files both ways"></td>
</tr>
<tr>
<td align="center"><b>Whiteboard:</b> draw on the phone, show it on the computer</td>
<td align="center"><b>Files:</b> browse the phone, send files both ways</td>
</tr>
</table>

- **Home:** live notifications from the phone (reply and actions work), clipboard history, notes, gallery, battery, sound,
  storage and network. Rest the pointer on a card and it opens up; click it for the full page. The window takes its colours
  from the music or the wallpaper, or stays plain.
- **Pick up here:** the page, video or route open on the phone, one click away on the computer.
- **Calls & messages:** SMS threads (read, reply, start new), call history with call-back.
- **Gallery:** all photos and albums, simple edits (crop, turn, mirror), and backup of new photos to this computer.
- **Storage:** what fills the phone, and what can go. The phone asks before anything is deleted.
- **Apps:** every phone app with its icon. Click to open it in its own window (scrcpy). Pin apps, force stop or uninstall,
  drop an APK to install it.
- **Files:** browse the phone's storage, copy files over, send files and text to the phone.
- **Screens:** the phone's screen in a window, or the phone as a second monitor (wlroots compositors: Sway, Hyprland, Mango).
- **Webcam:** the phone's camera with a live preview; with v4l2loopback it also feeds video-call apps.
- **Caffeine Mode:** keeps a laptop awake with the lid closed.
- **Light and dark**, or follow the system.

### On the phone

<table>
<tr>
<td align="center" width="20%"><picture><source media="(prefers-color-scheme: light)" srcset="docs/screenshots/phone/light-home.webp"><img src="docs/screenshots/phone/dark-home.webp" alt="Phone: Home with the song and its words"></picture><br><b>Home</b></td>
<td align="center" width="20%"><picture><source media="(prefers-color-scheme: light)" srcset="docs/screenshots/phone/light-battery.webp"><img src="docs/screenshots/phone/dark-battery.webp" alt="Phone: battery history and power modes"></picture><br><b>Battery</b></td>
<td align="center" width="20%"><picture><source media="(prefers-color-scheme: light)" srcset="docs/screenshots/phone/light-system.webp"><img src="docs/screenshots/phone/dark-system.webp" alt="Phone: processor and memory"></picture><br><b>System</b></td>
<td align="center" width="20%"><picture><source media="(prefers-color-scheme: light)" srcset="docs/screenshots/phone/light-notes.webp"><img src="docs/screenshots/phone/dark-notes.webp" alt="Phone: notes shared with the computer"></picture><br><b>Notes</b></td>
<td align="center" width="20%"><picture><source media="(prefers-color-scheme: light)" srcset="docs/screenshots/phone/light-touchpad.webp"><img src="docs/screenshots/phone/dark-touchpad.webp" alt="Phone: touchpad and keyboard"></picture><br><b>Touchpad</b></td>
</tr>
</table>

- **Home:** the computer with its wallpaper and one panel you switch: battery (last 24 hours, power modes), system, music with
  the song's words, controls (brightness, microphone, where sound comes out) and notes. A PC without a battery gets its own
  panel: time on, free space, how busy it was, and a sleep timer.
- **Touchpad and keyboard:** tap to click, two fingers to scroll, Enter/Esc/Tab and arrow keys.
- **Drawing tablet:** a stylus with pressure (or your finger) draws in the computer's own apps.
- **Whiteboard:** draw together, on both screens at once.
- **Files:** send files, photos or whole folders to any folder on the computer; browse its home folder and get files or
  folders onto the phone. Live progress and speed.
- **Apps:** search the computer's apps and open them there, or **on the phone** like a phone app (Mango).
- **Monitor** (tap the System panel on Home): processor cores, memory, network, disks and processes, live.
- **Commands:** your own buttons for the computer (lock, sleep, screenshot, any shell command), with "ask before
  running" for the risky ones.
- **Other phones and tablets:** pair them too and send files, links and notifications straight between them, without a computer.
- **Share → Orbit Link** sends files and text to the computer.

### Desk mode

<table>
<tr>
<td width="33%"><img src="docs/screenshots/phone/desk-clock.webp" alt="Desk mode: the Orbit clock"></td>
<td width="33%"><img src="docs/screenshots/phone/desk-buttons.webp" alt="Desk mode: buttons and two knobs"></td>
<td width="33%"><img src="docs/screenshots/phone/board.webp" alt="The whiteboard on the phone"></td>
</tr>
<tr>
<td align="center">Ten clocks, six colour sets</td>
<td align="center">Tap for buttons and two knobs</td>
<td align="center">Or draw on the whiteboard</td>
</tr>
</table>

Stand the phone next to the computer and it becomes a clock. Tap it for cards, a deck of buttons with volume and
brightness knobs, or a shelf. In the dark it turns dim red.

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

1. Open **Orbit Link** on the computer. Its setup guide checks what is missing on your system and tells you
   how to fix it.
2. Scan the guide's first QR code with the phone to download the phone app.
3. Open the phone app and scan the pairing code. That's it: the phone finds the computer on its own from now on.

<details>
<summary><b>Laptop requirements</b></summary>

- Python 3.11+, GTK 4 with libadwaita 1.5+, python-evdev
- Access to `/dev/uinput` for the touchpad and keyboard (the packages add a udev rule)
- Used when present: `adb` and `scrcpy` 3.0+ (apps in windows, mirroring over wireless debugging), `wayvnc` and `wlr-randr`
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
    subgraph computer["Linux computer"]
        service["orbit-link service<br/>(Python asyncio)"]
        window["Orbit Link window<br/>(GTK 4 + libadwaita)"]
        desktop["Desktop<br/>uinput · MPRIS · clipboard"]
    end
    phone <-- "TLS WebSocket :47391<br/>pinned certificate" --> service
    phone -. "UDP :47392<br/>find the computer" .-> service
    window <-- "unix socket" --> service
    service --> desktop
    window -- "adb + scrcpy<br/>apps in windows" --> phone
    phone -- "VNC :47393<br/>second screen" --> desktop
```

The phone connects to the computer's `orbit-link` service over a TLS WebSocket (port 47391) whose self-signed
certificate is pinned at pairing. It finds the computer with a UDP broadcast (port 47392). The computer window
talks to the service over a local unix socket. The phone's screen and camera come over the same link; apps in
windows use `adb` and `scrcpy` over Wi‑Fi; the second screen is a virtual output streamed with `wayvnc` (port 47393).

| Part | Tech | Code |
|---|---|---|
| Computer window | Python, GTK 4 + libadwaita | [`desktop/orbit.py`](desktop/orbit.py) |
| Computer service | Python asyncio, websockets | [`desktop/orbitd.py`](desktop/orbitd.py) |
| Second screen | wlroots virtual output + wayvnc | [`desktop/screen.py`](desktop/screen.py) |
| Android app | Kotlin, Jetpack Compose | [`android/`](android/) |

## Privacy and security

- **No account, no cloud storage, no telemetry.** Phone and computer talk directly on your own network.
- **A relay for your other phones and tablets.** So that your own devices can find each other when they aren't on the same
  Wi‑Fi, the phone app stays in touch with a public relay run by the [iroh](https://iroh.computer) project. Links are
  encrypted from device to device: the relay can pass data on but not read it. It does see your internet address and your
  device's public key.
- **Encrypted and pinned.** All traffic is TLS. The phone pins the computer's certificate when you pair, so
  another machine on the Wi‑Fi can't pretend to be your computer.
- **One-time pairing codes.** A code expires after five minutes and stops working after five wrong tries.
  Pairing gives the phone a long-lived token; the computer stores only its hash.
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
- **Windows 10 and 11:** the whole app runs there and passes its tests in virtual PCs; it comes after a check on real laptops and code signing
- Reaching the computer when the phone isn't on the same Wi‑Fi, without a VPN

Bug reports and ideas are welcome in [Issues](https://github.com/sbferdous/orbit-link/issues).

## License

GPL-3.0-or-later. Icons: Phosphor (MIT); fonts: Manrope and JetBrains Mono (OFL). See
[`THIRD-PARTY.md`](THIRD-PARTY.md).
