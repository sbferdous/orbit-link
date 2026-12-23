Name:           orbit-link
Version:        0.2.0
Release:        1%{?dist}
Summary:        Your Android phone and this computer, as one
License:        GPL-3.0-or-later AND MIT AND OFL-1.1
URL:            https://github.com/sbferdous/orbit-link
Source0:        %{url}/archive/v%{version}/%{name}-%{version}.tar.gz
BuildArch:      noarch

BuildRequires:  make
BuildRequires:  python3
BuildRequires:  desktop-file-utils
BuildRequires:  appstream
BuildRequires:  systemd-rpm-macros

Requires:       python3
Requires:       python3-gobject
Requires:       gtk4
Requires:       libadwaita >= 1.5
Requires:       gobject-introspection
Requires:       python3-cairo
Requires:       python3-cryptography
Requires:       python3-evdev
Requires:       python3-websockets
Requires:       python3-qrcode
Requires:       python3-pillow
Requires:       android-tools
Requires:       polkit
# features that work without them, with the setup guide offering to add them
Recommends:     gstreamer1-plugin-gtk4
Recommends:     gstreamer1-plugins-good
Recommends:     gstreamer1-plugin-openh264
Recommends:     NetworkManager
Recommends:     wireplumber
Recommends:     brightnessctl
Recommends:     libnotify
Recommends:     xdg-user-dirs
Suggests:       wayvnc
Suggests:       wlr-randr

%description
Orbit Link connects an Android phone to this computer over your own Wi-Fi:
notifications with replies, text messages and calls, photos and albums,
clipboard, synced notes and files, phone apps in their own windows, the phone
as a webcam or second screen, and the phone as a touchpad, keyboard and remote.
A setup guide checks the computer and walks you through pairing the phone app.

%prep
%autosetup -n %{name}-%{version}

%build
# pure Python and data files: nothing to build

%install
%make_install PREFIX=%{_prefix} UNITDIR=%{_userunitdir} SYSLIB=%{_prefix}/lib
# the license goes through %%license instead
rm -rf %{buildroot}%{_datadir}/licenses/%{name}

%check
make check
desktop-file-validate %{buildroot}%{_datadir}/applications/io.github.sbferdous.OrbitLink.desktop
appstreamcli validate --no-net %{buildroot}%{_metainfodir}/io.github.sbferdous.OrbitLink.metainfo.xml

%post
%systemd_user_post orbit-link.service
# on for everyone at their next login (the window also starts it right away)
systemctl --global enable orbit-link.service >/dev/null 2>&1 || :
modprobe uinput >/dev/null 2>&1 || :
udevadm control --reload >/dev/null 2>&1 || :
udevadm trigger --name-match=uinput >/dev/null 2>&1 || :
firewall-cmd --reload >/dev/null 2>&1 || :

%posttrans
# a running service keeps the old code until it restarts: restart it for everyone logged in, under a short
# sleep lock so a laptop kept awake with its lid closed (Caffeine Mode) doesn't suspend in between
users=$(loginctl list-users --no-legend 2>/dev/null | awk '{print $2}')
if [ -n "$users" ]; then
    systemd-run --collect systemd-inhibit --what=sleep:idle:handle-lid-switch --who="Orbit Link" \
        --why="Updating Orbit Link" --mode=block sleep 20 >/dev/null 2>&1 || :
    for u in $users; do systemctl --user -M "$u@" try-restart orbit-link.service >/dev/null 2>&1 || :; done
fi

%preun
%systemd_user_preun orbit-link.service
if [ "$1" -eq 0 ]; then systemctl --global disable orbit-link.service >/dev/null 2>&1 || :; fi

%files
%license LICENSE THIRD-PARTY.md
%{_bindir}/orbit-link
%{_datadir}/orbit-link/
%{_datadir}/applications/io.github.sbferdous.OrbitLink.desktop
%{_metainfodir}/io.github.sbferdous.OrbitLink.metainfo.xml
%{_datadir}/icons/hicolor/scalable/apps/io.github.sbferdous.OrbitLink.svg
%{_userunitdir}/orbit-link.service
%{_prefix}/lib/udev/rules.d/60-orbit-link-uinput.rules
%{_prefix}/lib/modules-load.d/orbit-link.conf
%{_prefix}/lib/firewalld/services/orbit-link.xml

%changelog
* Wed Dec 23 2026 sbferdous - 0.2.0-1
- Fixed: on a clean system the background service didn't start, because two Python libraries weren't installed with it (python3-cryptography, python3-cairo).
- The phone's Home fits one screen: the computer, one panel for battery, system, music, controls or notes, a volume bar, and a drawer of shortcuts you arrange.
- Desk mode: the phone on the desk is a clock (ten to choose from), with cards, or buttons and two knobs, a tap away.
- The phone is a drawing tablet with pressure, and a whiteboard shared with the computer.
- Pick up here: the page, video or route open on the phone, one click away on the computer.
- The computer window is new: cards that open up, full pages for the gallery, music with the song's words, notes with reminders and timers, and storage.
- Photos can back up to the computer by themselves.
- Phones and tablets connect to each other without a computer.
- The phone's screen and camera no longer need wireless debugging.
- Fixed: play, pause and next on the phone reach the computer's music; the album cover shows; your own commands can be deleted.
- An away computer no longer keeps the phone busy.
- Away from home: reaching your devices from other networks is a switch, off by default. Nothing outside your own network is contacted until you turn it on.

* Wed Dec 09 2026 sbferdous - 0.1.6-1
- Files tab on the phone: send files, photos or folders to any laptop folder; get laptop files and folders
- Laptop apps can open on the phone, sized like a phone app (Mango)
- Apps opened from the phone no longer close right after starting
- Updates restart the background service on their own

* Wed Dec 09 2026 sbferdous - 0.1.5-1
- Laptop screen on the phone: joystick, mouse buttons, scroll, pinch to zoom, movable controls
- The tray cup turns Caffeine Mode on and off
- The background service restarts itself after an update

* Wed Dec 09 2026 sbferdous - 0.1.4-1
- See the laptop's screen on the phone and control it, even with the lid closed (Home > Screen)
- orbit-link from the terminal: status, send, clip, ring, caffeine

* Wed Dec 09 2026 sbferdous - 0.1.3-1
- Orbit menu: the devices visibly travel round; no ghost after closing it
- Caffeine Mode shows a coffee cup in the system tray while it's on
- Phone: sharing works on Android 10-12; Find my phone always stops cleanly
- Webcam page text readable in light mode

* Tue Dec 08 2026 sbferdous - 0.1.2-1
- Orbit menu: tap the device on Home to see all your devices orbiting the one in your hand
- Find my phone: rising alarm, torch, vibration and voice; stop it from the computer
- The phone finds the computer on the phone's own hotspot and on Wi-Fi without internet
- The phone app tells you when an update is out

* Tue Dec 08 2026 sbferdous - 0.1.1-1
- The setup guide's QR code downloads the phone app directly

* Tue Dec 08 2026 sbferdous - 0.1.0-1
- First public preview
