#!/bin/sh
# Orbit Link installer: one command on any Linux.
#   curl -fsSL https://raw.githubusercontent.com/sbferdous/orbit-link/main/install.sh | sh
# It picks the right way for this distro (so later updates come with normal system updates):
#   Fedora → COPR · Ubuntu and its family → PPA · Debian → the release .deb · Arch family → AUR
#   anything else → just this user, from source, with no root (the app's setup guide does the rest)
# Options: --dry-run (only print what it would do), --from-source (skip the package repos)
set -eu

REPO="sbferdous/orbit-link"
COPR="sbferdous/orbit-link"
PPA="ppa:sbferdous/orbit-link"
AUR="orbit-link"
DRY=0
SOURCE=0
for a in "$@"; do
    case "$a" in
        --dry-run) DRY=1 ;;
        --from-source) SOURCE=1 ;;
        *) echo "Unknown option: $a" >&2; exit 2 ;;
    esac
done

say() { printf '\033[1m%s\033[0m\n' "$*"; }
fail() { printf '\033[31m%s\033[0m\n' "$*" >&2; exit 1; }
run() {
    echo "  \$ $*"
    [ "$DRY" = 1 ] || "$@"
}
SUDO=""
if [ "$(id -u)" != 0 ]; then
    command -v sudo >/dev/null 2>&1 && SUDO="sudo" || SUDO="pkexec"
fi
as_root() { run $SUDO "$@"; }

[ "$(uname -s)" = Linux ] || fail "This installer is for Linux. On Windows: winget install OrbitLink (coming soon)."
[ -r /etc/os-release ] || fail "Can't tell which Linux this is (no /etc/os-release)."
. /etc/os-release
ID_ALL=" ${ID:-} ${ID_LIKE:-} "
VER_MAJOR=$(echo "${VERSION_ID:-0}" | cut -d. -f1)
say "Installing Orbit Link on ${PRETTY_NAME:-$ID}"

has() { case "$ID_ALL" in *" $1 "*) return 0 ;; esac; return 1; }

from_source() {
    say "Installing for this user only (no package repository for this system yet)"
    if has fedora || has rhel; then
        as_root dnf install -y python3-gobject gtk4 libadwaita python3-evdev python3-websockets python3-qrcode \
            python3-pillow python3-cairo gobject-introspection python3-cryptography android-tools make curl
    elif has debian || has ubuntu; then
        as_root apt-get update -q
        as_root apt-get install -y python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 python3-evdev python3-websockets \
            python3-qrcode python3-pil python3-gi-cairo python3-cryptography adb make curl
    elif has arch; then
        as_root pacman -S --needed --noconfirm python-gobject gtk4 libadwaita python-evdev python-websockets \
            python-qrcode python-pillow python-cairo python-cryptography android-tools make curl
    elif has suse || has opensuse; then
        as_root zypper --non-interactive install python3-gobject-Gdk typelib-1_0-Gtk-4_0 typelib-1_0-Adw-1 \
            python3-evdev python3-websockets python3-qrcode python3-Pillow python3-gobject-cairo python3-cryptography \
            android-tools make curl
    else
        say "Install these with your package manager first: Python 3 GObject, GTK 4, libadwaita 1.5+, python evdev,"
        say "websockets, qrcode, cryptography, cairo and Pillow, and adb. Then run this again with --from-source."
    fi
    tmp=$(mktemp -d)
    if [ -n "${ORBIT_LINK_TARBALL:-}" ]; then
        run tar -xzf "$ORBIT_LINK_TARBALL" -C "$tmp"
    else
        run sh -c "curl -fsSL https://github.com/$REPO/archive/refs/heads/main.tar.gz | tar -xz -C '$tmp'"
    fi
    if [ "$DRY" = 1 ]; then
        echo "  \$ make -C <unpacked source> install-user"
    else
        for dir in "$tmp"/*/; do break; done
        make -C "$dir" install-user
    fi
    rm -rf "$tmp"
}

from_repo() {
    if has fedora; then
        as_root dnf install -y dnf-plugins-core && as_root dnf copr enable -y "$COPR" && as_root dnf install -y orbit-link
    elif has ubuntu; then
        # Ubuntu, Mint, Pop!_OS, Zorin, elementary… (needs 24.04 or newer underneath)
        base=${UBUNTU_CODENAME:-${VERSION_CODENAME:-}}
        case "$base" in focal|jammy) fail "Orbit Link needs Ubuntu 24.04 or newer (libadwaita 1.5).";; esac
        as_root apt-get update -q && as_root apt-get install -y software-properties-common &&
            as_root add-apt-repository -y "$PPA" && as_root apt-get install -y orbit-link
    elif has debian; then
        [ "$ID" != debian ] || [ "$VER_MAJOR" -ge 13 ] 2>/dev/null || fail "Orbit Link needs Debian 13 (trixie) or newer."
        tmp=$(mktemp -d)
        run sh -c "curl -fsSL -o '$tmp/orbit-link.deb' \
            \$(curl -fsSL https://api.github.com/repos/$REPO/releases/latest | grep -o 'https://[^\"]*_all\\.deb' | head -1)" &&
            as_root apt-get install -y "$tmp/orbit-link.deb"
        st=$?; rm -rf "$tmp"; return $st
    elif has arch; then
        if command -v paru >/dev/null 2>&1; then run paru -S --noconfirm "$AUR"
        elif command -v yay >/dev/null 2>&1; then run yay -S --noconfirm "$AUR"
        else
            [ "$(id -u)" != 0 ] || fail "On Arch, run this as your normal user (makepkg refuses root)."
            tmp=$(mktemp -d)
            as_root pacman -S --needed --noconfirm base-devel git &&
                run git clone --depth 1 "https://aur.archlinux.org/$AUR.git" "$tmp/$AUR" &&
                run sh -c "cd '$tmp/$AUR' && makepkg -si --noconfirm"
            st=$?; rm -rf "$tmp"; return $st
        fi
    else
        return 1  # no package repo for this system
    fi
}

if [ "$SOURCE" = 1 ]; then
    from_source
elif has fedora && [ -e /run/ostree-booted ]; then
    # Silverblue, Kinoite, Bazzite…: layer the package; it's ready after a restart
    run sh -c "curl -fsSL https://copr.fedorainfracloud.org/coprs/$COPR/repo/fedora-\$(rpm -E %fedora)/ \
        | $SUDO tee /etc/yum.repos.d/orbit-link.repo >/dev/null"
    as_root rpm-ostree install -y orbit-link
    say "Restart the computer to finish, then open Orbit Link from your apps."
    exit 0
else
    # a missing or unreachable package repo falls back to the per-user install instead of failing
    from_repo || { say "The package repository didn't work; installing from source instead."; from_source; }
fi

# start it for this session too (packages enable it for everyone from the next login)
if [ "$(id -u)" != 0 ] && command -v systemctl >/dev/null 2>&1; then
    run systemctl --user daemon-reload || true
    run systemctl --user enable --now orbit-link.service || true
    run systemctl --user try-restart orbit-link.service || true  # an update: the running one has the old code
fi
say "Done. Open Orbit Link from your apps menu: its setup guide checks this computer and pairs your phone."
