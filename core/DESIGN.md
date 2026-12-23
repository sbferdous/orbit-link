# orbit-core design (protocol 2)

One Rust library in every Orbit app (Android, iPhone/iPad, Windows, macOS, Linux). Every device is equal:
each one can listen and dial, offer capabilities and use other devices' capabilities.
The plan behind it: the vault's "Every device plan".

## Identity
- Each device has one Ed25519 key, made on first start (`device.key`, readable only by this user; Android Keystore /
  iOS Keychain wrap it later). Its public key *is* the device's id. Nothing else (IP, name) identifies a device.
- Links run over iroh (QUIC + TLS 1.3 with raw public keys): both sides prove their key in the handshake, so the
  other side's id is known before a single message is read. Same Wi-Fi: direct. Elsewhere: hole punching. Otherwise a
  relay that only forwards encrypted packets.

## The group ("My devices")
- Each device keeps a list of the devices it trusts: id, name, kind (phone, tablet, laptop, desktop), os, when and by
  whom it was added, and its permissions on this device.
- Pairing two devices joins their groups: each tells the other its members, and each member it already trusts is told
  about the new one. Every change is a signed record ("A adds B", "A removes C", with a time), so a member accepts it
  only from a device it trusts. A removal wins over an older add.
- Removing a lost device from any member removes it everywhere it can reach, now or when they next connect.
- shortcut: any member may add or remove; fine for one person's or one family's devices. Upgrade to "owner devices"
  if groups ever get shared more widely.

## Pairing
- Device A shows a QR code: `orbit://pair?i=<A's id>&s=<one-time secret, 16 bytes>&n=<A's name>`.
- Device B scans it, dials A by id (ALPN `orbit/2`), and sends `{"t":"pair","s":secret,"name","kind","os"}` on a
  stream. A checks the secret (constant time; one use; 5 minutes; wrong tries don't burn it: 128 bits can't be
  guessed), asks its owner "Add B?" (someone may have photographed the code), adds B, and both exchange member lists.
- Later: a 6-digit code instead of a QR (nearby only: A announces "pairing" over mDNS / Bluetooth; the code is the
  secret).

## Talking
- A connection between two group members stays open while either needs it (phones: while in use, during transfers,
  or while forwarding notifications).
- Every request is one QUIC bi-stream: a JSON header (4-byte length, then JSON) and, for files or screen video, the raw
  bytes after it. The answer comes back the same way on that stream. Many requests run side by side; a big file never
  blocks a small request; no base64.
- Events (a notification, battery changed, clipboard changed) go on uni-streams: header plus optional bytes.
- First stream on every connection: `hello` both ways: name, kind, os, app version, protocol version, and the list
  of capabilities this device offers (`core/CAPABILITIES.md`), so each app shows only what the other can do.

## Permissions
- Each capability has a default for other members: open (battery, ring, receive a file, clipboard), ask (read texts,
  photos, control input, see the screen, run commands), never (pairing, permission changes, keys).
- The owner changes them per device: "Mum's phone can ring me but not read my texts".
- "ask" shows a prompt on this device the first time (Allow once / Always / Deny); the answer is remembered per device.
- Checked in the core, before any capability code runs, for every request, whatever app sends it.

## Tunnels (the computer link)
- A computer offers `computer.use`. A member opens a **tunnel** to it: a `{"t":"tunnel"}` request, then the stream
  stays open and carries messages both ways: 1 byte kind (0 text, 1 bytes), a 4-byte length, the data (16 MB at most).
- It carries protocol 1 (PROTOCOL.md) unchanged: the phone app's computer screens and the computer service's code are
  the same as over the WebSocket, and the token is still checked inside. So every computer feature works wherever both
  devices have internet, and removing the phone on the computer still cuts it off.
- Any of my devices may open one (at most 2 at a time each); what it may do inside is decided by the token, as
  before. The computer believes "this core device is that paired phone" only when a tunnel *from that device* says
  hello with the token, never from an id a message claims. Other members (a tablet that joined through the phone)
  get only harmless plain requests from a computer (`ping`, `stats`, `media`) until per-device choices (step 4).
- Removing the phone in the computer's window removes it from the group too and ends its tunnels (checked every 5 s).
- Apps: Android `CoreSocket` looks like OkHttp's WebSocket to `OrbitLink`; Linux `corelink.TunnelSocket` looks like a
  websockets connection to `orbitd.Server.handler`; Windows feeds it to `link()` like its WebSocket.
- Every end is heard on both sides. An app that fails on a message (a Kotlin or Python exception reaches the core as
  a panic) ends the tunnel as broken, like OkHttp does; a reader that died silently would leave the app believing in
  a dead link. Closing one wakes whoever reads it, and a closed one reports nothing queued, so no sender waits on it.

## Pairing from anywhere
- A computer's pairing QR (`orbit://pair?h=…&p=…&f=…&c=…`) also carries `j=`, its core pairing link. A phone first
  tries the computer's address as before; if that doesn't answer (another network), it joins with the core link (the
  computer's owner says yes), then pairs the usual way, with the QR's code, inside a tunnel. The phone keeps the
  computer's core id from then on.

## Old devices
- The computer keeps serving protocol 1 over its WebSocket (port 47391) to old apps.
- An old pairing upgrades itself, no new QR scan: the phone's `hello` carries its core id (`"core"`); the computer
  answers with its own (`"core_id"`) and, if the phone isn't in its group yet, a private one-time code (`"core"`,
  from `trusted_link`) that joins with no question (the token already proves the phone). From then on the phone
  opens a tunnel first and falls back to the WebSocket if that fails (an older computer, or no route).
- A device may have several codes alive at once: the one on screen (each new one replaces the last) and up to 3
  private ones; a new private one pushes out the oldest private one, never the one on screen. A computer gives each
  phone at most one private code per 5 minutes. Each works once, for 5 minutes.

## Addresses
- A device's addresses (in its pairing code and its hello) are its relay (`https://…`) and up to 5 IP:port, home
  network first. The relay is how a phone behind a mobile network or a home router is reached: with it, nobody has to
  look the device up anywhere.

## Away from home (off by default)
- `start_node(…, away)`: false uses only the home network: no relay, no public address directory (pkarr/DNS), no port
  opened on the router. True adds iroh's public servers. Changing it starts the node again. Both devices need it on.

## What lives where
- In the core: identity, group, pairing, links, requests/events, permissions, files, clipboard history, notes,
  the capability list, protocol 1 for old apps.
- In each app (Kotlin, Swift, Rust per desktop OS): what a capability does on that system (read texts, move the
  pointer, capture the screen) and the screens. The core calls into the app through one interface per capability
  (UniFFI callback interfaces on phones).
