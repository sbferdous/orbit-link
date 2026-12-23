# Orbit Link protocol

How Orbit Link devices find each other, pair, and talk. Part 1 describes **version 1**, what 0.1.x speaks today between one phone and one computer. Part 2 is the design of **version 2**: every phone and computer you own connected at once (your *Orbit*). Version 2 is a design and isn't implemented yet; comments and issues are welcome.

Anyone may build a client from this document: a GNOME or KDE widget, a command-line tool, another phone platform.

---

# Part 1: version 1 (0.1.x)

## Ports and transport
| What | Where |
|---|---|
| Link | **WebSocket over TLS** (TLS 1.2 or newer), TCP port **47391**, on the computer |
| Discovery | UDP port **47392**, on the computer |
| Messages | One JSON object per WebSocket text frame; every object has a type in `t` |

The computer's certificate is self-signed (EC, made once, kept in `~/.config/orbit/tls/`). The phone **pins its SHA-256 fingerprint**, learned from the pairing QR code, and refuses any other certificate. No certificate authority is involved.

## Discovery
When the phone can't reach the computer at its last address (for example, after the router hands out a new IP), it broadcasts the ASCII bytes `ORBIT?` to UDP port 47392. Each computer answers:
```json
{"orbit": 1, "port": 47391, "fp": "<sha-256 hex of its certificate>", "host": "<hostname>"}
```
The phone connects only to the answer whose `fp` matches the pinned one.

## Pairing
1. The computer's window writes a one-time code: six characters from `ABCDEFGHJKLMNPQRSTUVWXYZ23456789`, valid 5 minutes, burned after 5 wrong tries, renewed while the pairing dialog is open.
2. It shows the code as a QR code:
   ```
   orbit://pair?h=<ip>&p=<port>&f=<cert fingerprint>&c=<code>&n=<computer name>
   ```
3. The phone connects, pinning `f`, and sends `{"t": "pair", "code": "<code>", "name": "<phone name>"}`.
4. The computer answers `{"t": "paired", "ok": true, "token": "<random 256-bit token>", "host": "<hostname>"}`. It stores only a **hash** of the token (`devices.json`).
5. From then on the phone opens every link with `{"t": "hello", "token": "<token>"}` and gets `{"t": "hello", "ok": true, "host": "<hostname>"}`. On `ok: false` the computer has forgotten the phone, and the phone returns to pairing.

Until `hello` succeeds, the computer accepts only `hello` and `pair`.

The `hello` answer also carries `"wall_have"`: the SHA-256 (hex) of the phone's wallpaper as the computer has it, empty
if it has none (only while one phone is paired). The phone sends its wallpaper again when that differs from what it has.

A phone with the core (core/) adds `"core": "<its core id>"` to `hello`. A computer with the core answers with
`"core_id": "<its core id>"` and, if the phone isn't one of its core devices yet, `"core": "orbit://join?…"`: a
private one-time code the phone joins with (no question asked). Then this whole protocol also runs inside a core
tunnel (core/DESIGN.md, "Tunnels"), which reaches the computer from anywhere.

## Requests and replies

A slow request must not hold up the others: replies can come back in a different order from the requests, so match them
by `id`. File transfers, the screen and the away switch are still handled in order.
- **Phone → computer:** the phone may add an `id`; the computer copies it into its reply.
- **Computer → phone:** the computer adds `rid`; the phone copies it into its reply.
- Messages without `id`/`rid` are one-way events.
- `{"t": "ping"}` → `{"t": "pong"}` keeps idle links alive.

## Files
Either side sends a file as:
```
{"t": "file_begin", "fid": "<id>", "name": "<file name>", "size": <bytes>}
{"t": "file_chunk", "fid": "<id>", "data": "<base64, up to 192 KiB of file data>"}   … repeated
{"t": "file_end",   "fid": "<id>"}
```
The receiver writes to `<name>.part` and renames it at the end. Received files go to `~/Downloads/Orbit/` on the computer.
Optional in `file_begin` from a phone: `"dir"` (a folder path kept under it; each such file arrives quietly, and
`{"t": "files_done", "name": …, "n": …}` makes one notification for all), `"to"` (a home folder picked in the Files tab),
and `"backup": true` (the phone's photo backup: into the computer's Pictures folder, quietly, not listed as received).
Messages are handled in order. `{"t": "file_saved", "fid": …}` answered after `file_end` says whether that file is on
disk (`"ok": true`) or was thrown away (too big, too many at once, disk full); the photo backup asks it before counting a
photo as done. A backup file with the same name and size as one already in its folder replaces it (sent again, not copied twice).

## Messages
Field details live in the handlers: `desktop/orbitd.py` (`Server.handler`, `Hub`) and `android/app/src/main/java/local/orbit/` (`OrbitLink.kt`, `PhoneSide.kt`).

**Phone → computer: controlling the computer**
| Type | Purpose |
|---|---|
| `move`, `scroll`, `button`, `key`, `text` | Touchpad and keyboard |
| `pen` | The phone as a drawing tablet (no reply): `x`, `y` 0–32767 over the computer's screen, `p` pressure 0–1, `s` `hover`/`down`/`out`, `r` eraser end, `b` side button. The computer makes a uinput tablet ("Orbit Link pen") the first time; a pen that goes quiet for a second is lifted, so a dropped link never leaves a line drawing |
| `board`, `board_ink`, `board_erase`, `board_undo`, `board_clear` | The whiteboard (below) |
| `volume`, `brightness`, `media` | Computer volume, screen brightness, media players |
| `power_info` / `power_mode` | Battery panel: `{battery, watts, left` (minutes to empty or full)`, hours` (24 bars `[percent, charging]` or null)`, mode, modes}`; `{mode}` switches the computer's power mode, only to one it listed. A computer without a battery adds `uptime` (seconds), `disk {free, total}`, and its `hours` say how busy it was. `sleep_at`: when the sleep timer ends, or 0 |
| `sleep_in` | `{min}`: puts the computer to sleep after that many minutes; 0 cancels |
| `sound` / `mic` / `output` | Controls panel: `{mic: {pct, muted}, outputs: [{id, name, on}]}`; `mic {v}` or `{mute}`; `output {sink}` picks where sound comes out |
| `apps`, `launch`, `appicon`, `icon` | List and open the computer's apps |
| `commands`, `command_save`, `command_delete {cmd}`, `run {cmd}` | Your command buttons |
| `stats`, `top`, `kill`, `monitor`, `subscribe`, `unsubscribe` | CPU/RAM monitor and processes (`subscribe` starts a stats stream every 2 s, while the phone app is on screen; `unsubscribe` stops it) |
| `insomnia`, `awake`, `hotspot` | Caffeine Mode (stay awake with the lid closed), joining the phone's hotspot |
| `screen` | Phone as a second screen |
| `wallpaper`, `lapwall`, `lapart` | Wallpapers and album art shown on the other side (`lapart {art}`: the id from `media.art`) |
| `media {player, a}` | A button for the computer's music: `PlayPause`, `Next`, `Previous`, `seek {ms}` |

**Phone → computer: the phone's own data**
| Type | Purpose |
|---|---|
| `phone` | Battery, signal, and other phone status; `maker` and `model` (Android's names) so the computer draws this phone's design |
| `notif`, `notif_gone`, `notifs` | Phone notifications appearing, going away, the full list |
| `ring_stopped` | Find my phone was stopped on the phone itself (the computer resets its Stop button) |
| `sms_new` | A new text message |
| `clip` | The phone's clipboard changed |
| `notes`, `note_save`, `note_delete`, `note_image` | Shared notes (see Notes below) |

**Computer → phone** (sent on behalf of the computer's window)
| Type | Purpose |
|---|---|
| `sms_threads`, `sms_thread`, `sms_send` | Read and send texts |
| `calls`, `call` | Call log, start a call |
| `notif_reply`, `notif_dismiss`, `notif_action` | Act on a phone notification |
| `gallery`, `albums`, `photo` | Browse photos |
| `files`, `pull` | Browse and fetch phone files |
| `app_icons`, `contact_photos` | Icons and pictures for the window |
| `media_ctl`, `media_vol`, `media_seek` | Control the phone's media |
| `ring`, `ring_stop`, `torch`, `ringer`, `dnd` | Find the phone (rings up to 45 s) and stop it, torch, ringer mode, Do Not Disturb |
| `clip_set`, `phone_stats`, `adb_wifi` | Set the phone's clipboard, phone stats (also `volumes`: media, ring, notification, alarm, call 0–100; `full_in`: seconds to full while charging, -1 unknown; `saver`: battery saver on; `ssid`: the Wi-Fi network's name, `""` when unknown or Location isn't allowed), enable wireless adb for mirroring |
| `stream_vol`, `storage_detail` | One of the phone's volumes (`stream`, `v` 0–100); what fills the phone (`total`, `free`, `photos`, `videos`, `audio`, `downloads` in bytes) |
| `saver` | Battery saver `on` or off. With the phone's WRITE_SECURE_SETTINGS grant it switches: `{"ok", "on"}`; otherwise its switch opens on the phone*: `{"ok", "asked": true, "msg"}` |
| `wifi_scan`, `wifi_allow` | The Wi-Fi networks the phone sees: `nets` `[{"ssid", "level" 0–4, "secure", "now"}]`, strongest first, one per name, hidden ones left out, at most 12. Android shows them only with Location allowed and on; not allowed: `{"ok": false, "fix": "location", "msg"}`, and `wifi_allow` opens Orbit Link's app settings on the phone* to allow it |
| `wifi_pick`, `net_panel` | Android lets only the user switch networks: `wifi_pick` (`ssid`) opens the Wi-Fi panel, `net_panel` the mobile data one, on the phone*; `msg` says what to tap |
| `cleanup` | What could be cleared, read only: `backed_up` `{"count", "bytes"}` (camera photos and videos the photo backup already copied, still on the phone), `videos` (300 MB or more) and `downloads` (older than a year, or app installers), each `[{"id", "name", "size", "time"}]`, biggest first, at most 30; `id`s are MediaStore ids |
| `cleanup_free`, `storage_settings` | `what: "backed_up"` or `ids`: Android's own "Allow Orbit Link to delete N items?" comes up on the phone* (Android 11+); nothing is deleted without it. `{"ok", "asked": true, "count", "msg"}`; that question takes only photos, videos and music, so other files open in Downloads instead. `storage_settings` opens the phone's storage settings* |
| `timer`, `alarm` | `secs` (1–86400) or `hour`/`minute`, and `label`: the phone rings it itself (exact when "Alarms & reminders" is allowed); one of each at a time. The reply's `msg` says what was set |
| `backup` | Photo backup to this computer: `on` sets it; without `on` it only asks. Replies `on` and `note` (why it waits, if it does) |
| `mirror` | `on`, `max` (longest side), `fps`: show the phone's screen on the computer, or stop (below) |

\* Opened on the phone at once when Orbit Link's Accessibility service is on (or the app is on screen); otherwise a notification to tap, as Android allows.

**Computer → phone: events**: `alert`, `toast`, `received`, `clips`, `notes`, `snapshot`, `ack`, `board_ink`, `board_erase`, `board_clear`.

## Whiteboard
The computer keeps one board (`~/.config/orbit/board.json`, at most 4000 strokes); the window and every phone draw
on it. Points are `[x, y, pressure]`, each 0–1 over a 16:10 board, so every screen shows the same picture.

- `board` → `{"ok": true, "strokes": [{"id", "dev", "c", "w", "tool", "pts"}]}`: `dev` who drew it, `c` `#rrggbb`
  (`#ececec` is "ink": drawn in the text colour, so it shows on light boards too), `w` 0.5–40 (thousandths of the
  board's width), `tool` `pen` (width follows pressure) or `marker` (wide, see-through).
- `board_ink {id, dev, c, w, tool, pts, done}`: a piece of a stroke while it's drawn (about every 60 ms); pieces with the same `id`
  join up. The computer saves when `done`, and passes each piece on at once to the window and the other phones.
- `board_erase {ids}`, `board_undo {dev}` (that device's last stroke; passed on as `board_erase`), `board_clear`.

## Notes
The computer keeps the notes (`~/.config/orbit/notes.json`); every phone and window gets the whole list as
`{"t": "notes", "notes": [...]}` after any change (and `fresh`: the id of a note just written on the computer).
A note:

| Field | |
|---|---|
| `id` | 12 hex characters; a sender may choose it for a new note (anything else gets a new one) |
| `title` | one line, up to 200 characters |
| `text` | the body, up to 20000 characters; light markdown (`**bold**`, `_italic_`, `# heading`, `- item`) shown as typed by apps that don't draw it |
| `done` | the whole note ticked off |
| `time` | last change, seconds since 1970 |
| `pinned` | listed first |
| `items` | the checklist: up to 200 `{"text" (≤500), "done"}`; empty ones are dropped |
| `remind` | when to remind, seconds since 1970; 0 = none. The computer shows a notification then; phones set their own alarm from it |
| `reminded` | the computer has shown it; a new `remind` time sets it back to false |
| `images` | up to 10 pictures, each the SHA-256 (64 lowercase hex) of a JPEG the computer keeps |

- `note_save {note}` saves; fields a sender leaves out keep their stored value, so apps from before titles and
  checklists (which send only `id`, `text`, `done`) never wipe them. Unknown fields are dropped, long ones clipped.
  A note needs a title, text, an item or a picture: otherwise `{"ok": false, "msg": "Write something first"}`.
- `note_delete {nid}` deletes. Pictures no note uses are deleted a while later (10 minutes, room for an undo).
- `note_image {sha}` → `{"ok": true, "sha", "jpeg": <base64>}`: a note's picture, at most 1600 px on its longest side.
- Window only: `note_image_put {path}` → `{"ok": true, "sha"}` stores a scaled private copy of a picture the user picked.

## The phone's screen
1. The computer asks `{"t": "mirror", "on": true, "max": 1600, "fps": 60}`. The phone shows Android's own "share your screen?" question, every time.
2. Allowed: the phone sends `{"t": "mirror", "state": "on", "w": …, "h": …, "touch": true}`, again whenever the size changes (rotation, or a phone that can't keep up) or control is switched on or off. `touch` says whether mouse and keyboard work (the phone's Accessibility setting for Orbit Link).
3. Each picture is one binary frame: the 12 bytes `mirrorscreen` where a file chunk has its id, 2 bytes with the picture's age in ms when it left the phone, then one H.264 picture (Annex B; complete pictures carry SPS/PPS).
4. While the screen is shared the computer may send one-way `{"t": "touch", "a": "down|move|up", "x": 0..1, "y": 0..1}`, `{"t": "nav", "k": "back|home|recents|shade"}` and `{"t": "type", "s": "text"}` or `{"t": "type", "k": "enter|backspace|delete|tab|left|right|up|down|linestart|lineend"}`. The phone ignores them at any other time.
5. `{"t": "mirror", "state": "off", "why": "…"}` when it ends on the phone; `"on": false` from the computer, or a dropped link, stops the capture too.

## Several phones, and phone to phone
A computer keeps every paired phone connected at once. Each has a short id (from its pairing) that the others see.
- **Who's here:** the computer sends each phone `{"t": "peers", "you": "<its id>", "phones": [{"id", "name", "battery", "charging"}]}` whenever a phone comes, goes or its battery changes.
- **To another phone:** any message with `"peer": "<id>"` is passed to that phone, with `peer` removed and `"from": "<sender id>", "from_name": "<sender name>"` added. With an `id`, it's a request: the other phone answers as it answers the computer, and its answer comes back with the original `id` and `from`. Files work the same way (`file_begin`/`file_chunk`/`file_end` with `peer`; binary chunks of such a file are passed on too).
- **What a phone allows:** the phone asked decides. Always: `ring`, `ring_stop`, `phone_stats`, `clip_set`, and `share_text` (`text`: a link opens from a notification, other text goes to the clipboard). Only after "Share with my other phones" is turned on there: texts, calls, photos and files (`sms_*`, `calls`, `gallery`, `albums`, `photo`, `files`, `pull`, `contact_photos`).
- **One clipboard:** a phone's `clip` reaches the computer and, as `clip_set`, the other phones.
- **Away from home:** the `hello` answer carries `far`, the computer's Tailscale address when it has one. A phone that can't find the computer on its network tries that address (the certificate check still applies).
- **The windows** show one phone at a time: the snapshot has `phones` and `cur`, `{"t": "phones"}` updates them, and `{"t": "use_phone", "phone": "<id>"}` switches.

## The window socket (computer only)
The computer's window talks to its background service over a Unix socket at `$XDG_RUNTIME_DIR/orbit/orbitd.sock`, one JSON object per line. The first line is a state snapshot. Requests carry an `id`, which the service uses for reply matching and strips before forwarding anything to the phone. Only the same user can open the socket.

The window's own requests (not forwarded): `battery_log` (the shown phone's charge over two days: `[[unix time, percent, charging], …]`, kept in `battery.json`), `clip_forget` (`text`) and `clip_clear` (the clipboard history is memory only), plus the notes requests above.

A connection whose first request is `{"t": "mirror"}` becomes the phone's screen: `J` (JSON) or `V` (a picture, from its age on) + a 4-byte length + the bytes come down, and `touch`/`nav`/`type` go up as lines. Closing it stops the capture.

## Security summary
- The phone trusts exactly one certificate (pinned); the computer trusts exactly the phones it paired (token hashes).
- Pairing codes are one-time, short-lived, compared in constant time, and burned after 5 failures.
- Everything stays on your local network. There's no server and no account.

---

# Part 2: version 2 (design, not implemented)

## Goals
1. **Pair once:** add a device to any one of your devices, and all of them trust it.
2. **Always connected:** every device keeps a live link to every other device on the network, so switching between them is instant (only the view changes; nothing reconnects).
3. **One thing, once:** a notification, clipboard change or file goes to the right place without echoing around the network.
4. **Version 1 keeps working** while devices upgrade.

## Words
| Word | Meaning |
|---|---|
| **Device** | One phone, laptop or desktop running Orbit Link |
| **Device ID** | SHA-256 of the device's public key, hex. Stable for the life of the device's key. |
| **Orbit** | Your group of devices that trust each other |
| **Member log** | The signed list of who was added to, and removed from, the Orbit |
| **Link** | One encrypted WebSocket between two devices |

## 1. Identity: every device has a key
- Every device, the phone included, makes its own long-term key pair (EC P-256) and a self-signed certificate.
- Links use **mutual TLS**: both sides present their certificate, and both check the other's device ID against the member log. This replaces v1's tokens.

## 2. The Orbit and its member log
The Orbit has a random 256-bit **Orbit secret**, created by the first device and given only to members.

The member log is a list of signed records:
```json
{"op": "add", "id": "<device id>", "cert": "<base64 DER>", "name": "Pixel", "kind": "phone",
 "by": "<id of the device that added it>", "at": 1765190000, "sig": "<signature by 'by'>"}
{"op": "remove", "id": "<device id>", "by": "<device id>", "at": 1765199999, "sig": "<…>"}
```
- The first record is the founding device adding itself.
- A record is valid only if `by` was a member when it was signed.
- Devices **merge** logs on every connect (union of records). A `remove` wins over any `add` of the same device, so a removed device can't be re-added by an old copy of the log.
- Removing a device from **any** member reaches the others on their next contact (seconds on the same network). They close its links and refuse it from then on.

## 3. Pairing a new device
Same QR flow as v1, from any member:
```
orbit://pair?h=<ip>&p=<port>&f=<cert fingerprint>&c=<one-time code>&n=<name>&v=2
```
1. The new device connects (pinning `f`) and sends `{"t": "pair", "v": 2, "code": "…", "cert": "<its certificate>", "name": "…", "kind": "phone|laptop|desktop"}`.
2. The member checks the code, signs an `add` record for it, and replies with the full member log and the Orbit secret.
3. The new device now trusts, and is trusted by, every member. It connects to the others as it discovers them.

## 4. Discovery
- **mDNS / DNS-SD:** each computer advertises `_orbitlink._tcp` on port 47391 with TXT records `v=2` and `tag=<orbit tag>`.
- **Orbit tag** = first 8 bytes of HMAC-SHA256(Orbit secret, UTC date), hex. Members recognise each other; strangers on the network see a value that changes daily, so nobody can track your devices or learn their names.
- The v1 UDP broadcast stays, answering `ORBIT?` as before, plus `ORBIT2?` with `{"orbit": 2, "port": …, "tag": …}`.

## 5. Who connects to whom
- **Phones always dial computers.** Phones don't listen for connections; that saves battery and works with Android's background limits.
- **Computer ↔ computer:** the device with the lower device ID dials, so there's exactly one link per pair.
- **Phone ↔ phone:** relayed through any computer that has links to both (see `to` below). Direct phone links may come later.
- One background connection service on the phone carries all its links.

## 6. Envelope
Every v2 message:
```json
{"v": 2, "t": "<type>", "from": "<device id>", "to": "<device id>|*", "id": "<request id>", "re": "<id being answered>", …}
```
- `from` is checked against the link's certificate; a mismatch drops the link.
- `to` is optional on direct links. When set to another device, a computer with a link to it forwards the message unchanged. `*` means every member.
- `id`/`re` replace v1's `id`/`rid` and work the same in both directions.

## 7. Hello and capabilities
After TLS, each side sends:
```json
{"v": 2, "t": "hello", "from": "…", "name": "Living room PC", "kind": "desktop",
 "os": "fedora-43", "model": "…", "app": "0.2.0",
 "caps": ["input", "media", "clipboard", "files", "screen", "sms", "calls", "find", "pointer_share"]}
```
`caps` lists what this device can do; the other side's interface hides what's missing instead of failing.

## 8. Presence and smart focus
Each device broadcasts presence on change, at most once a second:
```json
{"t": "presence", "active": true, "last_input": 1765190000, "screen_on": true, "battery": 81, "charging": false}
```
**The focused computer** is the one with the most recent `last_input`; ties go to the lower device ID. Every device computes the same answer, so no coordination is needed. The user can override it by swiping to another device in the interface.

## 9. One thing, once
| Thing | Rule |
|---|---|
| **Clipboard** | `{"t": "clip", "cid": "<random>", "at": <ms>, "text": …}` to `*`. Each device remembers recent `cid`s and never re-sends one, so nothing echoes. The newest `at` wins. |
| **Phone notifications** | The phone sends `notif` to `*`. Only the **focused** computer pops it up; the others list it silently. `notif_gone` to `*` removes it everywhere. |
| **Texts and calls** | Any device can ask; the request goes `to` the phone with the SIM. With two phones, the sender picks which. |
| **Files** | As v1 (`file_begin`/`file_chunk`/`file_end`), plus `"sha256"` in `file_end`, checked before the rename. |

## 10. Computer ↔ computer
**Shared pointer and keyboard:** move the mouse off a screen edge, and it continues on the neighbouring computer.
```json
{"t": "screens", "outputs": [{"w": 2560, "h": 1440, "scale": 1.25}], "neighbors": {"right": "<device id>"}}
{"t": "pointer_enter", "edge": "left", "pos": 0.42}
{"t": "pointer_leave", "edge": "left", "pos": 0.40}
```
While the pointer is on another computer, v1's `move`/`scroll`/`button`/`key`/`text` are sent to it, and the clipboard follows.

**Continue on…:**
```json
{"t": "handoff", "kind": "url|file|media", "url": "…", "position_ms": 81234}
```

## 11. Compatibility with version 1
- A v2 computer still accepts v1 phones (`hello` with `token`) and speaks v1 to them.
- When a v1-paired phone upgrades, it sends its new certificate inside its first token-authenticated `hello`. The computer signs an `add` record for it and retires the token, so the user doesn't pair again.
- `v` absent means version 1.

## 12. Open questions
- Exact retry and backoff timings for links on flaky Wi‑Fi.
- Whether phone ↔ phone should ever link directly (Wi‑Fi Direct) instead of via a computer.
- The relay for reaching devices outside the local network is iroh's public one, off by default (Settings → Away from home); a self-hosted one is planned.
