# Contributing to Orbit Link

Thanks for wanting to help. Bug reports, fixes, translations, ideas and testing on your distro or phone are all welcome.

## Reporting a bug
Open an issue with:
- your distro and desktop (GNOME, KDE, Sway, …) and your phone model and Android version,
- what you did, what happened, and what you expected,
- the output of `orbit-link --check`, and the service log: `journalctl --user -u orbit-link -n 100`.

## How it fits together
| Part | Where | What it does |
|---|---|---|
| Background service | `desktop/orbitd.py` | Runs at login. Talks to the phone over an encrypted, pinned link (ports 47391/tcp and 47392/udp) and controls the laptop for it. |
| Laptop window | `desktop/orbit.py` | The GTK4 + libadwaita app. Asks the service for everything over a local socket. |
| Setup guide and tour | `desktop/guide.py` | First-launch guide and the feature tour. |
| System checks | `desktop/system.py` | Detects the distro, desktop and firewall, checks what's missing, and holds the one-click fixes. `orbit-link --check` runs it. |
| Second screen | `desktop/screen.py` | Phone as a second screen on wlroots desktops (Sway, Hyprland, Mango). |
| Phone's screen | `desktop/mirror.py` | Shows and controls the phone over the link, without wireless debugging (new; `Mirror.kt` is the phone's half). |
| Phone app | `android/` | Kotlin + Jetpack Compose. |
| Everything together | `tools/e2e.py` | `make e2e`: the real phone app in an emulator against this checkout's service. Also runs on every push (`.github/workflows/check.yml`). |
| Packaging | `Makefile`, `packaging/`, `install.sh` | Install layout, rpm/deb/Arch packages, the one-line installer. |
| Releases | `.github/workflows/release.yml` | A `v*` tag tests, builds and publishes everything. |

Mirroring, phone apps in windows and the webcam use [scrcpy](https://github.com/Genymobile/scrcpy).

## Running the laptop side from source
Install the dependencies (Fedora shown; `orbit-link --check` names them for other distros):
```
sudo dnf install python3-gobject gtk4 libadwaita python3-evdev python3-websockets python3-qrcode python3-pillow android-tools
```
Then, from the repo:
```
python3 desktop/orbitd.py     # the service (stop the installed one first: systemctl --user stop orbit-link)
python3 desktop/orbit.py      # the window, in another terminal
```

## Building the phone app
Needs JDK 17 and the Android SDK (Android Studio brings both).
```
cd android
./gradlew assembleDebug       # app/build/outputs/apk/debug/app-debug.apk
```
A debug build has a different signature from the released app, so uninstall the released one first.

## Tests
```
make test                                      # every laptop-side self-test
cd android && ./gradlew testDebugUnitTest      # phone app unit tests
```
Both run on every release. Please run them before opening a pull request, and add a small test or self-test check when you add logic.

## See your change before it ships

```sh
make preview-laptop   # the laptop app from your checkout, with sample devices; click around
make preview-phone    # the phone app from your checkout, in an Android emulator window (demo mode)
make preview          # scripted runs of both, as videos with pass/fail checks: preview-out/index.html
```

Nothing here touches a real phone, a real pairing or the Orbit Link you have installed. The phone part
needs the Android SDK emulator with one virtual device (create it in Android Studio's Device Manager).

## Pull requests
- Keep each one to one change, with a short description of what and why.
- Match the style of the surrounding code. Small and simple beats clever.
- The look is "Graphite": neutral greys, colour only for real states (connected, error), no gradients.
- By contributing you agree your work is released under the project's license, GPL-3.0-or-later.

## Good first issues
Look for issues labeled **good first issue**. They're small and say where to start. Questions are fine to ask right on the issue.
