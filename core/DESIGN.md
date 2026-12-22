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
  stream. A checks the secret (constant time; one use; 5 minutes; 5 wrong tries burn it), adds B, and both
  exchange their member lists.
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

## Old devices
- The core keeps speaking protocol 1 (today's WebSocket JSON on port 47391) to old apps until most have updated.
- An old pairing upgrades itself: over the existing protocol-1 link (already authenticated by token + certificate),
  both sides exchange their new ids and join each other's group. No new QR scan.

## What lives where
- In the core: identity, group, pairing, links, requests/events, permissions, files, clipboard history, notes,
  the capability list, protocol 1 for old apps.
- In each app (Kotlin, Swift, Rust per desktop OS): what a capability does on that system (read texts, move the
  pointer, capture the screen) and the screens. The core calls into the app through one interface per capability
  (UniFFI callback interfaces on phones).
