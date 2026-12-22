# Orbit Link capabilities (draft for the symmetric design)

Draft feature list for the "every device is equal" redesign on a shared Rust core. Built from reading the code as it is today (protocol v1), not from PROTOCOL.md part 2. Nothing here is implemented yet.

Sources read: `desktop/orbitd.py` (`Server.dispatch`, `Hub.event`, `Hub.local`, `TO_PHONE`, `RELAYED`), `desktop/orbit.py` (window requests), `service/src/main.rs` (`dispatch`), `android/.../OrbitLink.kt` (`handle`), `PhoneSide.kt` (`answer`), `Peers.kt`, `PROTOCOL.md`.

## How to read this

- A capability has a **provider** (the device that owns the thing and does the work) and a **user** (the device that asks for it, or receives its push). In the new design any device can be either.
- Today, "provider" = the side that answers. Direction words:
  - computer answers (orbitd.py `dispatch`, Rust `dispatch`): phone asks, with `id`.
  - phone answers (`PhoneSide.answer`): computer asks, with `rid`, phone replies with `re`.
  - push: sent unasked (phone to computer: `Hub.event`; computer to phone: `OrbitLink.handle`).
  - window: the computer's GUI over the unix socket (`Hub.local`); it is a user only, never a provider, and goes away in the new design (the window becomes just another client of the local core).
- Platform columns, in this order: Android, iPhone/iPad, Windows, macOS, Linux.
  - P = can provide. U = can use. - = impossible. ? = unsure (explained).
  - Written as `P/U` when both, `U` when it can only use, and so on.
- Privacy levels for another device in the group using it:
  - **open**: any device in my Orbit may use it with no per-device step.
  - **ask**: each device needs a permission the owner grants (and can revoke) per device.
  - **never-remote**: only the device itself, never another device.
- Privacy suggestions are defaults; the owner may tighten any of them. Today only phone-to-phone has such a gate (`Peers.kt`: OPEN vs PRIVATE, switched by "Share with my other phones"); phone-to-computer is all-or-nothing after pairing.

## iPhone and iPad limits (applies to every entry below)

- iOS cannot: read SMS or the call log; read other apps' notifications (only Bluetooth ANCS to a paired accessory-like consumer, which is not a general feed); be remotely controlled (no injected touch, no remote keyboard, no remote launch of other apps); run as a background server that stays listening; read the clipboard in the background (only while foreground, and with the paste prompt); control other apps' media (only its own audio session and Now Playing of its own app); set volume, brightness, ringer, torch or Do Not Disturb for other devices to trigger; list or launch other installed apps; browse the whole filesystem.
- iOS can: share sheet (send to Orbit from any app); files via the document picker, File Provider extension (appears in Files app); photos via PhotoKit; camera capture; ReplayKit screen **broadcast** (view-only, started by the user on the phone via the broadcast picker); App Intents, widgets and Siri shortcuts as ways to *trigger* things on other devices; Live Activities (for example "receiving file", "caffeine on"); local network with Bonjour (needs the Local Network permission); push notifications (APNs, needs a relay to wake it, see `push.wake`); Bluetooth ANCS to a paired consumer; location in background with permission; Focus status via intents.
- Consequence: an iPhone is mostly a **user** and a **limited provider** (files, photos, camera, screen view, battery, clipboard when foreground). It wakes through push or on foreground, so "always connected" is best-effort for it.
- iPadOS is the same as iPhone for this list; iPad has a larger screen, which only matters for screen.view layout.

## Message types that exist today

Grouped by who sends what. "Dir" shows who answers or consumes it.

### Pairing, link, housekeeping
- `hello`, `pair`, `paired`: pairing and login. Handled in `Server.handler` (Python) and the `hello`/`pair` arms (Rust). The phone consumes the `hello` reply in `OrbitLink.handle`.
- `ping` / `pong`: computer answers (`dispatch`, both implementations).
- `peers`: computer pushes the list of other phones to each phone. Python only; Rust has one phone slot, no peers.
- `far` (field of the `hello` reply): Tailscale address. Python only.
- `bin` (field of `hello`): "send file chunks as binary frames". Both.
- UDP `ORBIT?` discovery: Python `Discovery`; the phone's `rediscover`. Not checked in Rust main.rs (no discovery listener seen there).

### Phone asks the computer (computer answers, `id` in the request)
- Input: `move`, `scroll`, `button`, `key`, `text`.
- System: `volume`, `brightness`, `monitor`, `stats`, `top`, `kill`, `subscribe`, `unsubscribe`.
- Power: `insomnia`, `awake`, `hotspot`.
- Apps and commands: `apps`, `icon`, `launch`, `commands`, `command_save`, `command_delete`, `run`.
- Media: `media` (with `a`: PlayPause, Next, Previous, `seek` plus `ms`).
- Notes: `notes`, `note_save`, `note_delete`.
- Files: `lfiles` (browse the computer), `lpull` (fetch from the computer), plus `file_begin`/`file_chunk`/`file_end`/`files_done` in both directions.
- Screen: `screen` (second screen for the phone, `do`: on, off, layout, terminal, move, status, view, app).
- Look and feel: `lapwall` (computer wallpaper to phone), `lapart` (computer album art), `wallpaper` (phone sends its wallpaper to the computer).

### Phone pushes to the computer (no reply expected; `Hub.event`)
- `phone` (battery, charging, net, signal, wifi), `ring_stopped`.
- `notifs` (full list), `notif`, `notif_gone`.
- `media` (what the phone is playing, with optional cover art `art`/`art_id`).
- `clip` (phone clipboard changed).
- `sms_new` (new text arrived; only the thread id).
- `appicon` (PNG icon for an app package, used by notifications on the computer).
- `mirror` (state events `on`/`off`, `w`, `h`, `touch`, `why`) and binary video frames.
- `share_text` (phone to other phone via relay, see below).
- `file_begin`/`file_chunk`/`file_end`/`files_done` (phone sends a file or folder).

### Computer asks the phone (phone answers, `rid` in the request; `PhoneSide.answer`; list `TO_PHONE`)
- Texts: `sms_threads`, `sms_thread`, `sms_send`.
- Calls: `calls`, `call`.
- Notification actions: `notif_reply`, `notif_dismiss`, `notif_action`.
- Media on phone: `media_ctl`, `media_vol`, `media_seek`.
- Clipboard: `clip_set`.
- Find: `ring`, `ring_stop`.
- Phone switches: `torch`, `ringer`, `dnd`.
- Status: `phone_stats`.
- Photos: `gallery`, `albums`, `photo` (sends the file as a transfer).
- Files: `files` (browse), `pull` (fetch; sends a transfer).
- Pictures for the window: `app_icons`, `contact_photos`.
- Mirroring: `mirror` (on, max, fps), `adb_wifi` (enable wireless adb).
- Hotspot: `hotspot` (phone shows a prompt; Android won't let an app flip it silently).
- Peer text: `share_text`.

### Computer pushes to the phone (`OrbitLink.handle`)
- `stats` (every 2 s while subscribed), `peers`, `alert` (title, text), `notes` (with `fresh`), `received` (answer to a file), `clips` (clipboard history; handled in the window snapshot, the phone has no arm for it), `toast`.
- `touch`, `nav`, `type` (only while the phone screen is mirrored; the phone's `Mirror.input`).
- `file_begin`/`file_chunk`/`file_end` (computer sends a file).
- `ack` (generic ok/msg reply; the phone toasts failures that nobody waited for).

### Window to computer service (unix socket, `Hub.local`)
- Forwarded to the phone as is: every type in `TO_PHONE` above.
- Computer-local: `notes`, `note_save`, `note_delete`, `lapart`, `awake`, `hotspot`, `send_file`, `use_phone`, `snapshot`.
- Same code as the phone's request: `stats`, `volume`, `brightness`, `monitor`, `screen`, `top`, `kill`.
- Pushes to the window: `snapshot`, `phones`, `phone`, `notif`, `notifs`, `notif_gone`, `media`, `ringing`, `clips`, `toast`, `received`, `sms_new`, `notes`, `mirror` frames (`J`/`V`).
- Other: `daemon` (window control of the service lifetime; seen in orbit.py only).

### Phone to phone (relayed by the computer, `RELAYED`)
- `ring`, `ring_stop`, `phone_stats`, `clip_set`, `share_text`: always allowed.
- `sms_threads`, `sms_thread`, `sms_send`, `calls`, `gallery`, `albums`, `photo`, `files`, `pull`, `contact_photos`: only after the asked phone turns on "Share with my other phones".
- Files between phones: same file messages with `peer`.

## Capabilities

Order: link, files, clipboard, notes, notifications, messaging, calls, media, phone controls, computer controls, screen, apps, sharing, status.

### files.receive
- Accept a file or folder pushed to me; saved to Downloads/Orbit or the phone's Download/Orbit; shows "Received from…".
- Today: `file_begin`, `file_chunk`, `file_end`, `files_done`, `received`, `send_file` (window), `Hub.send_tree` for folders. Chunks are base64 text or binary when `bin`.
- Provide: Android P, iPhone P (share-sheet target and foreground only; saved into the app/Files), Windows P, macOS P, Linux P.
- Use (send to it): all U.
- Privacy: **ask** the first time per device (a per-device "may send me files" with an auto-accept option); the receiving size limits stay (`MAX_FILE` 4 GiB in Rust).
- Note: the new design must work in both directions between any pair. Today computer-to-phone is `send_file`/`file_*` and phone-to-computer is `file_*`; they are the same wire format.

### files.browse
- Browse and list a device's folders (with a hidden-files switch) and download selected paths.
- Today: `lfiles` + `lpull` (phone asks computer; computer side limits to home and hides secrets: `secret()`); `files` + `pull` (computer or another phone asks phone; phone side `PhoneControls.files`/`storageFile`).
- Provide: Android P (needs All files access), iPhone ? (only the app's own container and File Provider locations the user picked; no whole-disk browse), Windows P, macOS P (Full Disk Access prompts), Linux P.
- Use: all U.
- Privacy: **ask**. Never expose outside the user's home; never expose secret locations (ssh keys, keyrings).

### clipboard.sync
- A copy on one device is available as a paste on the others.
- Today: `clip` (phone pushes), `clip_set` (computer or another phone pushes to the phone), `clips` (history in the window). Computer sets its own clipboard with `wl-copy`.
- Provide (read my clipboard): Android P (Android 10+ only reads while foreground or via accessibility hack; the app uses a foreground approach), iPhone P only in foreground (paste prompt), Windows P, macOS P, Linux P (Wayland needs wl-paste watcher).
- Use (write my clipboard): all U; Android U, iPhone U only when foreground (or via notification action "copy"), others U.
- Privacy: **open** inside the group is the intended default, but passwords are a risk: offer **ask** per device and a "skip password managers" rule. Never auto-share clipboard to new devices before the user approves.

### notes.sync
- Shared small text notes, edited on any device.
- Today: `notes`, `note_save`, `note_delete` (phone asks computer; computer stores in notes file; window uses the same). The computer pushes `notes` back and the phone shows an alert for a fresh note.
- Provide (store): Windows P, macOS P, Linux P, Android ? (stores nothing today), iPhone ? (could, but no always-on server). New design: every device keeps a copy and merges.
- Use: all U.
- Privacy: **open**.

### notify.mirror
- Show this device's notifications on other devices (the phone's notifications on the computer, with reply, dismiss and action buttons).
- Today: push `notifs`, `notif`, `notif_gone`, `appicon`; remote actions `notif_reply`, `notif_dismiss`, `notif_action`. The computer shows a desktop notification (`notify`).
- Phone to phone or tablet (through the core): the showing device asks `notif_subscribe` (this capability, ask), the answer carries the list as it is; then `notif` / `notif_gone` events as they happen and a whole `notifs` list each time it reconnects. Each push has a rising number `n`: they travel side by side, so a late one with an older number is dropped. Reply and swipe-away go back as `notif_reply` / `notif_dismiss` (`notify.act`, ask). `notif_unsubscribe` is open (stopping is always fine); a device that gets pushes it no longer wants sends it.
- Provide: Android P (NotificationListenerService), iPhone - (cannot read other apps' notifications; only own app's, or Bluetooth ANCS to a paired consumer which is a different mechanism), Windows ? (UserNotificationListener works for packaged apps; needs permission), macOS - (no public API to read other apps' notifications), Linux ? (can read through the D-Bus notification monitor; reads only what apps send via D-Bus).
- Use (display): all U (iPhone U through local notifications while running or via push).
- Privacy: **ask** (per device; includes message text). Allow a per-app block list. The `silent` flag exists in the `notif` message today.

### notify.send
- Send a simple alert (title and text) to another device.
- Today: `alert` (computer to phone). Computer-to-computer none. Phone-to-computer happens only as a side effect of `phone` (battery alerts), `files_done`.
- Provide: all P as a sender. Use (show it): all U.
- Privacy: **open** (rate-limited). This is the pattern for "found it" messages, "file arrived", battery alerts.

### sms.read
- List text conversations and read one thread; contact photos.
- Today: `sms_threads`, `sms_thread`, `contact_photos`; push `sms_new` (thread id only).
- Provide: Android P (default SMS app not required for reading; needs permission), iPhone - (iOS has no SMS API), Windows -, macOS - (Messages database needs Full Disk Access and breaks easily: not a supported provider), Linux -.
- Use: all U (iPhone U).
- Privacy: **ask**. Phone to another phone only with "Share with my other phones" (PRIVATE today).

### sms.send
- Send a text from a device that has a SIM.
- Today: `sms_send` (address, text).
- Provide: Android P, others -.
- Use: all U.
- Privacy: **ask** (stronger than read: costs money, impersonates). Show on the phone that "X sent a text".

### calls.log
- Recent calls list.
- Today: `calls` (n).
- Provide: Android P, others -. Use: all U.
- Privacy: **ask**.

### calls.dial
- Start a phone call from another device.
- Today: `call` (number).
- Provide: Android P, iPhone - (cannot be told to dial; a tel: link only prompts the user), others -.
- Use: all U.
- Privacy: **ask**.

### media.control
- See what a device is playing and press play, pause, next, previous, seek, volume on it.
- Today: computer is the controlled side: `media` (PlayPause, Next, Previous), `media` with `a: seek`, via MPRIS (`media_action`/`media_seek`); `lapart` (cover art), `volume`. Phone is controlled side: `media_ctl`, `media_seek`, `media_vol`; push `media` (what the phone plays).
- Provide: Android P (MediaSession), iPhone - (cannot see or control other apps' media; only its own app), Windows P (SMTC), macOS ? (private MediaRemote framework; blocked since macOS 15.4 for third parties), Linux P (MPRIS).
- Use: all U.
- Privacy: **open** (low risk), with a note that titles are visible.
- Rust gap: Windows service answers `media` with "Not on this computer yet".

### volume.set
- Set another device's volume (computer master, phone media volume).
- Today: `volume` (to computer, v 0..150, via wpctl), `media_vol` (to phone, via `PhoneControls.mediaVol`).
- Provide: Android P (media stream), iPhone - (apps cannot change system volume), Windows P (not in Rust yet), macOS P, Linux P.
- Use: all U.
- Privacy: **open**.

### brightness.set
- Set a computer's screen brightness.
- Today: `brightness` (v 1..100; Python uses brightnessctl). Also `monitor` (turn a screen on or off; refuses the last one).
- Provide: Android ? (can write settings with permission; not used today), iPhone - , Windows P (not in Rust yet), macOS P (needs a helper; private), Linux P (laptops; brightnessctl).
- Use: all U.
- Privacy: **open** within group (it is reversible and harmless).

### monitor.toggle
- Turn an individual monitor on or off.
- Today: `monitor` (name, on). Python only (wlr-randr, Wayland wlroots compositors).
- Provide: Linux ? (wlroots only, not GNOME or KDE), Windows ?, macOS -, others -. Use: all U.
- Privacy: **ask**. Keep the "never turn off the only screen" rule.



### awake.keep
- Caffeine Mode: keep a computer awake with the lid closed, and the matching hotspot step for when you leave.
- Today: `insomnia` (phone to computer, on), `awake` (window; with no `on` it reads state), Rust `awake::set`. Hub holds a `systemd-inhibit` lock. `stats` carries `insomnia` so the phone shows the state. `hotspot` helps the computer join the phone's hotspot (see hotspot.join).
- Provide: Windows P (Rust has it, restores lid setting with `--restore`), macOS P (caffeinate; lid closed needs clamshell conditions: ?), Linux P, Android ? (the phone can hold a wake lock but that means "stay awake", a different meaning), iPhone - (no).
- Use: all U.
- Privacy: **ask** (drains battery, can overheat a closed laptop). Keep battery rules (stop at low battery).

### hotspot.join
- Ask the phone to put up its hotspot; the computer joins it.
- Today: `hotspot` from phone to computer (the Caffeine card), `hotspot` computer to phone (prompt), `adb_wifi` unrelated. Python only (`nmcli`); Rust returns "Not on this computer yet".
- Provide (hotspot host): Android P (only through a prompt: the user taps a notification), iPhone - (apps cannot start a Personal Hotspot), others - .
- Use (join): Linux U (nmcli), Windows U, macOS U, Android U (join another phone's hotspot: ? needs `WifiNetworkSuggestion`), iPhone ? (NEHotspotConfiguration prompts the user).
- Privacy: **ask**.

### input.pointer
- Use a device as a touchpad for another: move, scroll, buttons.
- Today: `move` (dx, dy), `scroll` (dy, dx), `button` (b, a). No reply (one-way events). Both Python and Rust implement them. Touchpad UI is `Touchpad.kt`.
- Provide (be controlled): Windows P, macOS P (Accessibility permission), Linux P (uinput; Wayland needs a virtual device), Android ? (Accessibility can do gestures but not a free cursor; mirror's `touch` is the touch version), iPhone - (cannot be remotely controlled).
- Use: Android U, iPhone U, Windows U, macOS U, Linux U.
- Privacy: **ask** (a device that controls your input can do anything you can).

### input.keyboard
- Use a device's keyboard to type on another: keys with modifiers and text.
- Today: `key` (k, mods) and `text` (s, up to 2000 chars); both reply `ack`.
- Provide and use: same as input.pointer.
- Privacy: **ask**. Same permission as pointer ("remote input").

### input.touch
- Remote control of a phone screen while it is shared: tap, swipe, back/home/recents/shade, type text.
- Today: `touch` (a, x, y), `nav` (k), `type` (s or k), accepted only while `mirror` is on. Needs Accessibility on Android (`touch` flag in mirror state).
- Provide: Android P (Accessibility), iPhone - , others -.
- Use: all U.
- Privacy: **ask**, and always show a visible "being controlled" indicator on the phone; the user can stop it from the phone.

### screen.share
- Send this device's screen as video to another device.
- Today: `mirror` (phone side `Mirror.kt`: H.264 over binary frames headed `mirrorscreen`; request `mirror on max fps`; reply `state`, `w`, `h`, `touch`, `why`). Android asks the user each time.
- Provide: Android P, iPhone P (ReplayKit broadcast; view-only; started by the user from the picker, extension memory limited), Windows ? (not in code; screen capture API exists), macOS ? (ScreenCaptureKit, permission), Linux ? (PipeWire portal; today uses `desktop/screen.py` with a VNC server for the second screen, see below).
- Use: see screen.view.
- Privacy: **ask**, per session on the owner's device (today's Android prompt every time is the model). Never remote-start silently.

### screen.view
- Watch another device's screen in a window.
- Today: window `mirror` session (`Hub.mirror_session`), frames `J` and `V` on the unix socket. Rust has no viewer.
- Provide: n/a. Use: Android U (needs a decoder; ok), iPhone U, Windows U, macOS U, Linux U.
- Privacy: follows screen.share.

### screen.control
- Same as input.touch but for any viewed screen (computer screens too).
- Today only for phones (`touch`, `nav`, `type`).
- Provide (be controlled): Android P, Windows ? , macOS ? , Linux ? (needs input injection plus a viewer: these exist separately as input.* and screen.share), iPhone -.
- Use: all U except where nothing to view.
- Privacy: **ask**, stronger than viewing.

### screen.extend
- Use a phone or tablet as a second screen for a computer, or run one computer app on the phone.
- Today: `screen` request (phone to computer): `do` is `on`, `off`, `layout`, `terminal`, `move`, `status`, `view`, `app`. Reply carries a one-time password for a VNC stream (`Rfb.kt` is the viewer, `ScreenActivity.kt` the UI). Python only: `desktop/screen.py`; Rust says "isn't on this computer yet". `view` makes the computer notify "Your phone is viewing this screen".
- Provide (the screen being extended from): Linux P (wlroots/virtual output), Windows ? , macOS ? (virtual display is hard), Android - , iPhone - .
- Use (show the extended screen): Android U, iPhone U (VNC viewer is fine), Windows U, macOS U, Linux U.
- Privacy: **ask**; visible notice on the computer while open (exists).

### apps.list
- List a computer's apps, with icons.
- Today: `apps`, `icon` (phone asks computer; Linux reads .desktop files); `appicon` and `app_icons` go the other way for phone apps. Rust returns an empty list.
- Provide: Linux P, Windows ? (Start menu entries: not done), macOS P (not done), Android P (the phone knows its packages; only icons via `app_icons`/`appicon` today, no list), iPhone - (cannot list installed apps).
- Use: all U.
- Privacy: **open** (list), launch is separate.

### apps.launch
- Open an app or URL on another device.
- Today: `launch` (app id; Python only, checks that the app is a real visible one; uses `gtk-launch`); `run` with `kind` url or app.
- Provide: Linux P, Windows P (not done), macOS P (not done), Android ? (can start apps but not from background on Android 10+ without overlay or notification trick), iPhone - (cannot launch other apps remotely; a notification the user taps is the only route).
- Use: all U.
- Privacy: **ask**.

### commands.run
- Named command buttons saved on a computer, run on request (including in a terminal, as a URL, as an app).
- Today: `commands`, `command_save`, `command_delete`, `run`. Only commands from the computer's own saved list can run; saving a command from another device notifies the owner. Rust returns an empty list and refuses `run`.
- Provide: Linux P, Windows P (not done), macOS P (not done), Android -, iPhone -.
- Use: all U.
- Privacy: **ask**, with the separate rule that saving new commands needs more trust than running existing ones. Never allow arbitrary command text from a remote device without it being in the owner's saved list.

### stats.read
- CPU, RAM, disk, battery, network of a computer; a live stream while the viewer's app is on screen.
- Today: `stats`, `subscribe`, `unsubscribe` (stream every 2 s). Both Python and Rust.
- Provide: Windows P, macOS P, Linux P, Android P (as `phone_stats`), iPhone P (battery, storage, thermal; limited).
- Use: all U.
- Privacy: **open**.

### process.manage
- Process list (like top) and ending a program.
- Today: `top` (sample), `kill` (pid, force); only your own programs (`kill_ok`). Both implementations.
- Provide: Windows P, macOS P, Linux P, Android -, iPhone -.
- Use: all U.
- Privacy: **ask** for `kill`, open for the list is acceptable but process names leak what you do, so default **ask** for both.

### battery.report
- Battery level, charging, signal, network name of a device (shown on other devices; triggers "battery high/low" alerts).
- Today: `phone` push (battery, charging, net, signal, wifi), `peers` list shows other phones' battery; `stats` carries computer battery. Alerts are in `battery_alert`.
- Provide: Android P, iPhone P (foreground or push; Wi-Fi name needs entitlement), Windows P (laptops), macOS P, Linux P.
- Use: all U.
- Privacy: **open**, but Wi-Fi name is location-revealing: make network name **ask**.

### find.ring
- Make a device ring loudly to find it; stop it on the device or remotely.
- Today: `ring`, `ring_stop` (computer or another phone asks; always allowed between phones), push `ring_stopped`; `ringing` to the window. Up to 45 s, flashes the light, speaks.
- Provide: Android P, iPhone ? (a foreground app cannot ring loudly when silenced without Find My; a push notification with critical alert entitlement may; honest answer: not reliable), Windows ? (could play a sound), macOS ?, Linux ?.
- Use: all U.
- Privacy: **open** (that is why it exists; today phone-to-phone allows it without the share switch).

### phone.switches
- Remote torch, ringer mode (normal, vibrate, silent), Do Not Disturb.
- Today: `torch` (on), `ringer` (mode), `dnd` (on). DND needs the policy-access permission on Android.
- Provide: Android P, iPhone - (no apps can set these), others -.
- Use: all U.
- Privacy: **ask** (ringer and DND can make someone miss calls). Torch could be **open**.

### photos.browse
- Browse a phone's albums and photos, download one.
- Today: `albums`, `gallery` (n, offset, album), `photo` (sends a file transfer); window request by id.
- Provide: Android P, iPhone P (PhotoKit with the user's permission, limited library choice), Windows ? (Pictures folder, same as files.browse), macOS ? (Photos library needs PhotoKit), Linux ? (folder).
- Use: all U.
- Privacy: **ask**. Phone-to-phone only with "Share with my other phones".

### wallpaper.share
- Show one device's wallpaper on another and set a phone wallpaper as the computer's.
- Today: `lapwall` (phone asks computer; the phone sends `have`, the computer sends data only when different), `wallpaper` (phone sends its picture to the computer; checked for image type and size), `lapart` (album art).
- Provide: Linux P (path knowledge), Windows ? , macOS ? , Android P (reads current wallpaper), iPhone - (cannot read home screen wallpaper).
- Use: Android U (shows computer wall on the dashboard), computers U, iPhone U (display only).
- Privacy: **open**.

### devices.list
- Know the other devices in the group, with name and battery.
- Today: `peers` (computer to each phone), `phones` and `use_phone` for the window. Computer to computer: none.
- Provide and use: all P/U in the new design (identity and membership are the core's job).
- Privacy: **open**.

### devices.relay
- Reach a device that this device has no direct link to (phone to phone through the computer).
- Today: `peer` field on any message, `from`, `from_name`, `re`; `RELAYED` set in Python only. Rust has no relay.
- Providers of relaying: Linux P, Windows P (not done), macOS P; phones do not relay (they always dial computers).
- Privacy: **open** itself; every relayed request is still checked by the receiving device.

### share.text
- Send a link or a bit of text to another device (link opens from a notification; text goes to the clipboard).
- Today: `share_text` between phones only (`Peers.received`).
- Provide (receive): Android P, iPhone P (via notification and share extension), computers ? (no handler today).
- Use: all U.
- Privacy: **open** (always allowed between phones today).

### adb.wifi
- Turn on wireless debugging so the computer can use `adb` to mirror (the older screen path).
- Today: `adb_wifi` (Android 11+, Android-specific).
- Provide: Android P, others -. Use: computers U.
- Privacy: **ask**. This disappears when `screen.share` replaces adb mirroring; keep only as legacy.

### link.keepalive
- Keep connections up: `ping`/`pong`, `subscribe` as "app is on screen".
- Today: both. Not a user feature; part of the core.

## Planned (not in code)

### photos.backup
- Phone sends new photos to a chosen computer folder automatically, only on Wi-Fi/charging.
- Provide (source): Android P, iPhone P (PhotoKit; background runs are limited, so use a Live Activity or push to start a sync), others -.
- Use (target): Windows P, macOS P, Linux P.
- Privacy: **ask**, one target per source; never-remote to change the target.

### location.share
- Show a phone's position to your other devices (find a lost phone; arrive notifications).
- Provide: Android P (needs background location permission), iPhone P (Core Location, background with permission), computers ? (coarse by Wi-Fi; weak).
- Use: all U.
- Privacy: **ask**, per device, with an on-device indicator. Consider **never-remote** for history.

### proximity.lock
- Lock the computer when the phone moves away; unlock-assist when it returns.
- Needs Bluetooth RSSI or Wi-Fi presence. Provide (the token): Android P, iPhone P (BLE in background, limited), Windows P/ macOS P/ Linux P as the locker.
- Privacy: **ask** (a lock is safe; unlock is dangerous and should be **never-remote** to automate).
- Depends on power.lock below.

### push.wake
- Wake a sleeping phone or iPhone so it reconnects: FCM on Android, APNs on iOS, with a small relay that only sends "wake" without content.
- iOS is the main reason: no background server. Android benefits for Doze.
- Provide: relay is optional and self-hostable (a computer in the group can be the relay for its own devices if it has a public address or Tailscale).
- Privacy: payload never contains data, only "connect now".

### power.lock, power.sleep
- Lock and sleep a computer from another device. Not in code today (no lock, sleep or suspend message exists).
- Provide: Windows P, macOS P, Linux P; Android -, iPhone -.
- Use: all U.
- Privacy: **ask** (lock **open** is arguably fine; sleep **ask**).

### camera.share
- Use the phone camera as a computer webcam and photos taken on the phone arriving on the computer.
- Provide: Android P, iPhone P (foreground), computers P (webcam).
- Use: computers U (virtual camera driver is the hard part), phones U (view only).
- Privacy: **ask** each session with a visible indicator; never silent.

### handoff
- Continue a link, file or media on another device (PROTOCOL.md part 2 section 10).
- Provide and use: all; iPhone via Handoff-like intents.
- Privacy: **ask** the first time.

## Privacy summary

- open: stats.read, media.control, volume.set, brightness.set, find.ring, battery.report (not Wi-Fi name), notes.sync, wallpaper.share, notify.send, share.text, apps.list, devices.list.
- ask: files.receive, files.browse, clipboard.sync, notify.mirror, sms.read, sms.send, calls.log, calls.dial, phone.switches, awake.keep, hotspot.join, input.pointer, input.keyboard, input.touch, screen.share, screen.view, screen.control, screen.extend, apps.launch, commands.run, process.manage, photos.browse, monitor.toggle, adb.wifi.
- never-remote: pairing and unpairing a device, changing the permission list, approving a new device, the pairing code itself, the device private key, token or secret material, changing the photos.backup target, deleting the member log. These are always done on the device in your hand.
- Rule of thumb for the permission list: one switch per group of related capabilities (input, files, messages, screen, apps) per device, off by default for each newly paired device except the open list.

## Inconsistencies between Python, Rust and Kotlin

- The Rust service is partial. Implemented: `hello`, `pair`, `ping`, `move`, `scroll`, `button`, `key`, `text`, `stats`, `top`, `kill`, `notes`, `note_save`, `note_delete`, `lfiles`, `lpull`, file transfer, `files_done`, `insomnia`/`awake`, `subscribe`/`unsubscribe`. Answered "Not on this computer yet": `launch`, `run`, `hotspot`, `volume`, `brightness`, `media`, `monitor`. `commands` and `apps` return empty lists. `screen` returns `ok: false` with an `error` field. Everything the phone pushes (`phone`, `notif*`, `media`, `clip`, `sms_new`, `appicon`, `mirror`) is ignored.
- `screen` failure shape: Rust returns `{"t": "screen", "ok": false, "error": …}`; Python returns `error` too, but other failures use `msg` (`ack`). The phone must look at both `error` and `msg`.
- Failure replies in general: some handlers return `{"t": "ack", "ok", "msg"}`, others return a typed reply with `ok`/`msg`, and `awake` in Rust returns `{"ok": true, "on": …}` with no `t` at all (Python's `Hub.local` adds fields; the phone path in Rust replies without `t`). `insomnia` vs `awake`: the phone sends `insomnia`, the window sends `awake`, and the computer accepts both with `on`, but only `awake` without `on` is a read.
- Request id naming: phone to computer uses `id`, computer to phone uses `rid` with the reply as `re`, and relays use `id` plus `from`. `clip_set` is sent to other phones with `rid: 0`, which cannot be matched to anything (Python, `Hub.event`). PROTOCOL.md part 2 proposes `id`/`re` in both directions: that is the right fix.
- `hello` reply fields: Python sends `host`, `bin`, `far`; Rust sends `host`, `bin` only (no `far`, so a Rust computer cannot give a Tailscale address).
- `peers`/relay: Python only (`Hub.relays`, `RELAYED`, `peers`, `peer`/`from`/`from_name`). Rust holds one phone (`Hub.phone: Option<Phone>`), so a second phone replaces the first.
- Discovery: `ORBIT?` is answered by Python `Discovery` (UDP 47392); the Rust service does not seem to answer it (not found in `main.rs`). Check before relying on it on Windows.
- `media` has two meanings: phone to computer is the phone's playback state (push); computer's `media` request from the phone is a control (`a`). Python distinguishes by context (`Hub.event` vs `Server.dispatch`). The same word, both directions, different fields (`title`, `playing`, `art` vs `a`, `player`, `ms`). Rename in the new design (`media.state`, `media.do`).
- `media_ctl` (control phone) versus `media` (control computer): same action, two names and two argument shapes. The phone's control uses `a`; the computer's uses `a` plus `player`.
- `notes`: a request from the phone (`id`, no body) and a push to the phone (with `notes`, `fresh`) share the name. The Rust `notes()` returns `{"ok": true, "notes": …}`; Python sets `t: "notes"`.
- `lfiles`/`lpull` (computer's files) versus `files`/`pull` (phone's files): same feature, different names, different field handling (`hidden` flag only in Python's `lfiles`; Rust `list_dir(path)` ignores `hidden`). New names: `files.list`, `files.pull`.
- `volume` vs `media_vol`; `apps`/`icon` vs `app_icons`/`appicon`: the verb, noun and direction are swapped depending on who answers. `icon` returns a PNG for an app id; `appicon` is a push for a package name.
- `wallpaper`, `lapwall`, `lapart`: inconsistently prefixed (`lap` = laptop); `lapart` is looked up in the window with `ok: True`, but in `dispatch` without `ok`.
- `hotspot`: phone to computer means "join my hotspot"; computer to phone means "show your hotspot prompt". Same name, opposite meaning.
- `mirror`: on the websocket it is a phone feature; on the unix socket it turns the connection into a binary stream (`J`/`V` frames), a different protocol under the same word. `screen` (second screen) and `mirror` (see the phone) are both "screen" features in opposite directions.
- Binary frames: file chunks and mirror video share one binary format whose first 12 bytes are the id; mirror is the 12-byte `mirrorscreen`. A file with that id would collide. Use a typed frame header in the new core.
- Phone-only: `ring_stopped` push, `sms_*`, `calls`, `call`, `torch`, `ringer`, `dnd`, `gallery`, `albums`, `photo`, `adb_wifi`, `share_text`, `clip_set`, `notif_*`. Computer-only: `launch`, `run`, `commands`, `command_*`, `apps`, `icon`, `kill`, `top`, `monitor`, `volume`, `brightness`, `lapwall`, `lapart`, `screen`, `lfiles`, `lpull`. Only `stats`/`phone_stats`, `files`/`lfiles`, `media`, `clip`/`clip_set`, `notes` exist on both sides as counterparts with different names.
- Kotlin handles pushes that Python never sends: none found. Python sends `clips`, `snapshot`, `phones`, `ringing`, `toast`, `received` to windows or phones; `OrbitLink.handle` has no arm for `received`, `clips`, `toast` (falls to the `else` branch, treated as a reply and dropped when nobody waits), so those are for windows only.
- `ack` handling on the phone: failed `ack`s with no waiter become a toast; successful ones are silent. A reply without `t` (Rust `awake`) never hits the toast path.
- Limits differ: Python `text` max 2000 characters, Rust 2000 (same); file chunk 192 KiB (PROTOCOL.md) vs `CHUNK` 256 KiB in Rust; `MAX_FILE` 4 GiB in Rust, set separately in Python. Move to one constant in the core.
- Authorisation granularity differs: phone-to-computer has none after pairing (any paired phone may `run`, `kill`, `key`), phone-to-phone has OPEN/PRIVATE (`Peers.kt`). The new permission model must unify them.
- Docs: PROTOCOL.md says `phone` carries "signal and other status" and lists `adb_wifi` as computer to phone; both true, but it omits `lfiles`, `lpull`, `files_done`, `received`, `top`, `monitor`, `subscribe` detail, `share_text`'s relay rule is there, `daemon` is nowhere.

## Not found in code (do not treat as existing)

- Lock screen, sleep/suspend, shutdown messages.
- Camera sharing, location, photo backup, push wake, proximity.
- Any phone-to-computer "send URL" other than `run` with kind `url` (computer side) and `share_text` (phone to phone).
- SMS receive on computers as a notification: `sms_new` only carries a thread id and the window refreshes.
