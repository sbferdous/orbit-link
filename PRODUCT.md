# Product

<!-- impeccable:product-schema 1 -->

## Platform

adaptive

Two native apps, one product: a Linux desktop app (GTK4 + libadwaita, Python) and an Android app (Kotlin + Jetpack Compose). Each follows its own OS's conventions.

## Users

People who run Linux on a laptop and carry an Android phone, and who miss the polished phone–PC link that Windows users get (Motorola Smart Connect, Phone Link). They use it:

- **At the desk:** phone lying next to the open laptop; reading and answering messages and notifications, mirroring the phone, moving files.
- **Lid closed:** the laptop shut but kept running (Caffeine Mode), checked and controlled from the phone.
- **Remote / couch:** away from the laptop; the phone as touchpad, keyboard, media and volume remote, app launcher, command runner.
- **Second screen:** the phone used as an extra monitor for the laptop.

## Product Purpose

Make the phone and the Linux laptop feel like one setup, both ways: the laptop shows and drives the phone (status, notifications, SMS, mirroring, single apps in windows, webcam, files, media), and the phone shows and drives the laptop (dashboard, input, apps, commands, screens, keep-awake). Success: KDE Connect can be uninstalled, and the user stops reaching for scrcpy commands or a USB cable.

## Positioning

Orbit doesn't re-implement solved protocols. It is one native front end over proven open-source engines (scrcpy for mirroring and camera, wayvnc for the second screen, systemd-inhibit for keep-awake) plus its own small encrypted link (orbitd on the laptop, a foreground service on the phone) for everything else: notifications, SMS, media, files, clipboard, find my phone and laptop control. It works on any compositor, including wlroots ones that other tools skip.

## Operating Context

- Desktop: Linux, Wayland, any compositor; developed on Fedora with a wlroots compositor. scrcpy, adb and wayvnc installed from the distro.
- Phone: Android 10+ with the Orbit app (it shows the second screen itself; no VNC app needed); wireless debugging paired once for mirroring, then Orbit turns it back on by itself after Settings → "Reconnect on its own"; optional port 5555 fallback.
- Same Wi-Fi network; the laptop is often closed and on a desk or shelf.

## Capabilities and Constraints

- Desktop pages: Home (phone cards, media, second-screen layout), Messages, Apps (phone apps in windows), Files, Webcam, Settings.
- Phone pages: Home (laptop, Caffeine Mode + hotspot, second screen, media, controls), Touchpad + keyboard, Monitor (btop-style), Apps (laptop apps), Commands (your own buttons: background command, terminal command, website or app; added and changed from the phone, saved on the laptop, which shows a notification for each change).
- orbitd: TLS WebSocket with a pinned certificate, one-time QR pairing, token per phone; input through uinput; only its own command list runs.
- Must stay light on CPU and memory: many users run it on modest laptops.
- Open: phone as second monitor (in progress, Mango virtual outputs); taking calls on the laptop (not available).

## Brand Commitments

- Name: **Orbit**. Everything else about the visual identity is open; the first look was rejected as generic.

## Evidence on Hand

- Working apps in this repo (desktop/, android/); tested against a real phone during development.
- No users, testimonials, metrics or press exist; do not invent any.

## Product Principles

1. Native on each side: a GTK app should feel like a good Linux app, an Android app like a good Android app.
2. Engines stay upstream: wrap proven tools, don't fork them.
3. Quiet when idle: no polling, no background work without a visible reason.
4. Safe by default: nothing on the laptop runs unless a paired phone asks, and destructive actions confirm.
5. Honest about limits: say what isn't possible instead of hiding it.

## Accessibility & Inclusion

- Bengali (Bangla) text appears in real messages and notifications; layouts must handle it.
- Every icon-only control needs an accessible label; destructive actions need confirmation.

## Future work (to discuss and polish before building)

Raised 2026-12-08, parked until phase 1 (Graphite-only redesign) ships.

- **Away mode over Tailscale.** Laptop and phone are already on the user's tailnet. Orbit falls back to the laptop's 100.x address when not on the same Wi-Fi; cards, Monitor, Caffeine and the second screen keep working. The phone still needs the Tailscale app (Android allows one VPN at a time); Orbit only detects it.
- **tmux sessions.** "Terminal" opens/attaches a named tmux session so agents and commands survive dropped connections; plus a text-only terminal view in the phone app (much lighter than VNC on mobile data).
- **Remote screen share.** wayvnc on the real laptop output (virtual output when the lid is closed), view and control from the phone; tailnet-only, password, and a visible "phone is viewing your screen" notice on the laptop.
- **Known limit:** a sleeping laptop can't be woken remotely; Caffeine Mode must be on when leaving it at home.
