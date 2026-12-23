#!/bin/sh
# Build every Linux package of the current commit in clean containers (podman or docker):
#   packaging/build-all.sh [OUTDIR]     → OUTDIR (default dist/) gets:
#   orbit-link-V.tar.gz, orbit-link-V-1.fcNN.noarch.rpm + .src.rpm, orbit-link_V-1_all.deb, orbit-link-V-1-any.pkg.tar.zst
# The release workflow runs this too, so what's tested here is what ships.
set -eu
cd "$(dirname "$0")/.."
V=$(sed -n 's/^VERSION *= *//p' Makefile)
OUT=$(mkdir -p "${1:-dist}" && cd "${1:-dist}" && pwd)
CT=$(command -v podman || command -v docker) || { echo "needs podman or docker" >&2; exit 1; }
NICE="nice -n 19"

# the same tarball GitHub makes for tag vV (orbit-link-V/…), from the committed tree
git archive --prefix="orbit-link-$V/" -o "$OUT/orbit-link-$V.tar.gz" HEAD
echo "source: orbit-link-$V.tar.gz"

echo "== rpm (Fedora)"
$NICE "$CT" run --rm -v "$OUT:/out:Z" -v "$PWD/packaging/rpm:/spec:Z,ro" registry.fedoraproject.org/fedora:43 sh -euc "
    dnf install -y -q rpm-build make python3 desktop-file-utils appstream systemd-rpm-macros python3-websockets >/dev/null 2>&1
    mkdir -p /b/SOURCES && cp /out/orbit-link-$V.tar.gz /b/SOURCES/
    rpmbuild -ba --define '_topdir /b' /spec/orbit-link.spec >/b/log 2>&1 || { tail -30 /b/log; exit 1; }
    cp /b/RPMS/noarch/*.rpm /b/SRPMS/*.rpm /out/"

echo "== deb (Ubuntu 24.04)"
$NICE "$CT" run --rm -v "$OUT:/out:Z" -v "$PWD/packaging/debian:/debian:Z,ro" ubuntu:24.04 sh -euc "
    export DEBIAN_FRONTEND=noninteractive
    apt-get update -qq >/dev/null && apt-get install -y -qq debhelper python3 python3-websockets make >/dev/null
    mkdir /b && cd /b && tar -xzf /out/orbit-link-$V.tar.gz && cp -r /debian orbit-link-$V/debian
    cd orbit-link-$V && dpkg-buildpackage -us -uc -b >/b/log 2>&1 || { tail -30 /b/log; exit 1; }
    cp /b/*.deb /out/"

echo "== Arch"
$NICE "$CT" run --rm -v "$OUT:/out:Z" -v "$PWD/packaging/arch:/arch:Z,ro" docker.io/library/archlinux:latest sh -euc "
    pacman -Syu --noconfirm -q base-devel python python-websockets >/dev/null 2>&1
    useradd -m b && mkdir /home/b/p && cp /arch/* /out/orbit-link-$V.tar.gz /home/b/p/ && chown -R b /home/b/p
    cd /home/b/p && sed -i 's|^source=.*|source=(orbit-link-$V.tar.gz)|' PKGBUILD
    su b -c 'makepkg -f --noconfirm --nodeps' >/home/b/log 2>&1 || { tail -30 /home/b/log; exit 1; }
    cp /home/b/p/*.pkg.tar.zst /out/"

echo "== installed on clean systems"
try() {
    echo "$1:"
    $NICE "$CT" run --rm -v "$OUT:/out:Z,ro" -v "$PWD/packaging:/p:Z,ro" "$2" sh -euc "$3
        sh /p/try-install.sh"
}
try Fedora registry.fedoraproject.org/fedora:43 "dnf install -y -q --setopt=install_weak_deps=False /out/orbit-link-$V-1.fc*.noarch.rpm >/tmp/i 2>&1 || { tail -20 /tmp/i; exit 1; }"
try Ubuntu ubuntu:24.04 "export DEBIAN_FRONTEND=noninteractive; { apt-get update -qq && apt-get install -y -qq --no-install-recommends /out/orbit-link_$V-1_all.deb; } >/tmp/i 2>&1 || { tail -20 /tmp/i; exit 1; }"
try Arch docker.io/library/archlinux:latest "{ pacman -Syu --noconfirm -q && pacman -U --noconfirm /out/orbit-link-$V-1-any.pkg.tar.zst; } >/tmp/i 2>&1 || { tail -20 /tmp/i; exit 1; }"

echo "== the phone's camera and screen, with the packages' recommended parts"
video() { echo "$1:"; $NICE "$CT" run --rm -v "$OUT:/out:Z,ro" "$2" sh -euc "{ $3; } >/tmp/i 2>&1 || { tail -20 /tmp/i; exit 1; }
    python3 -I -c 'import sys; sys.path.insert(0, \"/usr/share/orbit-link/desktop\"); import h264; h264.decoder(); print(\"a video decoder starts\")'"; }
video Fedora registry.fedoraproject.org/fedora:43 "dnf install -y -q /out/orbit-link-$V-1.fc*.noarch.rpm"
video Ubuntu ubuntu:24.04 "export DEBIAN_FRONTEND=noninteractive; apt-get update -qq; apt-get install -y -qq /out/orbit-link_$V-1_all.deb"
video Arch docker.io/library/archlinux:latest "pacman -Syu --noconfirm -q; pacman -U --noconfirm /out/orbit-link-$V-1-any.pkg.tar.zst; pacman -S --noconfirm -q gst-libav gst-plugins-good"

ls -1 "$OUT"
