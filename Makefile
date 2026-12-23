# Orbit Link: one install layout for every package (rpm, deb, Arch) and for install.sh.
#   make install DESTDIR=… PREFIX=/usr        a system package
#   make install-user                          just this user, into ~/.local (no root; the setup guide fixes the rest)
VERSION   = 0.1.6
APPID     = io.github.sbferdous.OrbitLink
PREFIX   ?= /usr
DESTDIR  ?=
BINDIR    = $(PREFIX)/bin
APPDIR    = $(PREFIX)/share/orbit-link
DATADIR   = $(PREFIX)/share
UNITDIR  ?= $(PREFIX)/lib/systemd/user
SYSLIB   ?= $(PREFIX)/lib

D = packaging/data

.PHONY: all install install-user uninstall-user check test e2e preview preview-laptop preview-phone core

all:
	@echo "Nothing to build. Try: make check, make install DESTDIR=… PREFIX=/usr, or make install-user"

check:
	python3 -I desktop/system.py --selftest
	python3 -I desktop/orbitd.py --selftest

# everything, including the GTK window (needs GTK 4 and libadwaita; package builds only run check)
test: check
	python3 -I desktop/screen.py --selftest
	python3 -I desktop/orbit.py --selftest
	python3 -I desktop/orbitmenu.py --selftest
	python3 -I desktop/tray.py --selftest
	python3 -I desktop/cli.py --selftest
	python3 -I desktop/mirror.py --selftest
	python3 -I desktop/player.py --selftest
	python3 -I desktop/notepad.py --selftest
	python3 -I desktop/gallery.py --selftest
	python3 -I desktop/details.py --selftest
	python3 -I desktop/morph.py --selftest
	python3 -I desktop/hover.py --selftest
	python3 -I desktop/live.py --selftest
	python3 -I desktop/camera.py --selftest
	python3 -I desktop/place.py --selftest
	python3 -I desktop/winhost.py --selftest
	python3 -I desktop/board.py --selftest
	python3 -I desktop/phones.py --selftest

# the Rust core (core/) for the service: reach the phone from anywhere by its key. Optional: without it the
# service works as before. The glue comes from the debug build (the release one is stripped of what it needs).
core:
	cd core && cargo build --release --lib && cargo build --features bindgen && target/debug/uniffi-bindgen generate \
		--library target/debug/liborbit_core.so --language python --no-format --out-dir ../desktop
	cp core/target/release/liborbit_core.so desktop/

# the app itself, the launcher, the menu entry, the icon, the store listing and the user service
install-app:
	install -d $(DESTDIR)$(APPDIR)/desktop $(DESTDIR)$(BINDIR)
	install -m 0644 desktop/orbit.py desktop/orbitd.py desktop/screen.py desktop/system.py desktop/guide.py desktop/orbitmenu.py desktop/tray.py desktop/cli.py desktop/mirror.py \
		desktop/player.py desktop/gallery.py desktop/notepad.py desktop/details.py desktop/morph.py desktop/hover.py desktop/board.py desktop/phones.py \
		$(DESTDIR)$(APPDIR)/desktop/
	install -m 0644 desktop/corelink.py $(DESTDIR)$(APPDIR)/desktop/
	if [ -f desktop/orbit_core.py ]; then install -m 0644 desktop/orbit_core.py desktop/liborbit_core.so $(DESTDIR)$(APPDIR)/desktop/; fi
	cp -r assets $(DESTDIR)$(APPDIR)/
	rm -rf $(DESTDIR)$(APPDIR)/desktop/__pycache__ $(DESTDIR)$(APPDIR)/assets/__pycache__
	sed -e 's|@APPDIR@|$(APPDIR)|' -e 's|@VERSION@|$(VERSION)|' $(D)/orbit-link.in > $(DESTDIR)$(BINDIR)/orbit-link
	chmod 0755 $(DESTDIR)$(BINDIR)/orbit-link
	install -Dm 0644 $(D)/$(APPID).desktop $(DESTDIR)$(DATADIR)/applications/$(APPID).desktop
	install -Dm 0644 $(D)/$(APPID).metainfo.xml $(DESTDIR)$(DATADIR)/metainfo/$(APPID).metainfo.xml
	install -Dm 0644 assets/$(APPID).svg $(DESTDIR)$(DATADIR)/icons/hicolor/scalable/apps/$(APPID).svg
	install -d $(DESTDIR)$(UNITDIR)
	sed -e 's|@BINDIR@|$(BINDIR)|' $(D)/orbit-link.service.in > $(DESTDIR)$(UNITDIR)/orbit-link.service
	install -Dm 0644 LICENSE $(DESTDIR)$(DATADIR)/licenses/orbit-link/LICENSE

# system-wide only: uinput access, the uinput module at boot, and a firewalld service definition
install: install-app
	install -Dm 0644 $(D)/60-orbit-link-uinput.rules $(DESTDIR)$(SYSLIB)/udev/rules.d/60-orbit-link-uinput.rules
	install -Dm 0644 $(D)/orbit-link-modules.conf $(DESTDIR)$(SYSLIB)/modules-load.d/orbit-link.conf
	install -Dm 0644 $(D)/orbit-link.firewalld.xml $(DESTDIR)$(SYSLIB)/firewalld/services/orbit-link.xml

install-user:
	$(MAKE) install-app PREFIX=$(HOME)/.local UNITDIR=$(HOME)/.config/systemd/user
	-systemctl --user daemon-reload
	-systemctl --user enable --now orbit-link.service
	-update-desktop-database $(HOME)/.local/share/applications 2>/dev/null

uninstall-user:
	-systemctl --user disable --now orbit-link.service
	rm -rf $(HOME)/.local/share/orbit-link $(HOME)/.local/bin/orbit-link \
		$(HOME)/.config/systemd/user/orbit-link.service \
		$(HOME)/.local/share/applications/$(APPID).desktop $(HOME)/.local/share/metainfo/$(APPID).metainfo.xml \
		$(HOME)/.local/share/icons/hicolor/scalable/apps/$(APPID).svg $(HOME)/.local/share/licenses/orbit-link

# the real phone app in an emulator against this checkout's service: pairing, files, notes, screen, touch, typing
e2e:
	python3 tools/e2e.py

# see this checkout's apps before releasing: videos + checks in preview-out/index.html (tools/preview/preview.py)
preview:
	python3 tools/preview/preview.py record

preview-laptop:
	python3 tools/preview/preview.py laptop

preview-phone:
	python3 tools/preview/preview.py phone
