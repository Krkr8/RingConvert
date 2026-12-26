#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Builds the Fedora package, installs it and tries it. It installs and removes
# packages as root, so run it only in a throwaway container:
#   podman run --rm --security-opt label=disable -v "$PWD:/src:ro" registry.fedoraproject.org/fedora:45 /src/packaging/try-package.sh
set -euo pipefail
if [[ ! -e /run/.containerenv && ! -e /.dockerenv ]]; then
    echo "Run this in a container: it installs packages as root." >&2
    exit 1
fi
cd "$(dirname "$(readlink -f "$0")")/.."
APP_ID=io.github.krkr8.RingConvert
OUT=$(mktemp -d)
WORK=$(mktemp -d)
step() { printf '\n==> %s\n' "$*"; }
install() {
    dnf install -y -q --setopt=install_weak_deps=False "$@" >"$WORK/dnf.log" 2>&1 || { tail -40 "$WORK/dnf.log"; exit 1; }
}

step "Building"
install git-core make rpm-build rpmlint python3-devel desktop-file-utils appstream dbus-daemon \
    gsettings-desktop-schemas gnome-shell gnome-settings-daemon
make -f .copr/Makefile srpm outdir="$OUT"
rpmbuild --rebuild --define "_rpmdir $OUT" "$OUT"/*.src.rpm >"$OUT/build.log" 2>&1 || { tail -40 "$OUT/build.log"; exit 1; }
rpmlint "$OUT"/noarch/*.rpm || true  # advice only

step "Installing"
install "$OUT"/noarch/ringconvert-*.rpm

step "The command line converts a picture (nothing optional installed)"
useradd --create-home tester
as_user() { (cd /home/tester && runuser -u tester -- env HOME=/home/tester "$@"); }
as_user python3 -c 'from PIL import Image; Image.new("RGB", (40, 30), "red").save("Dot.png")'
as_user ringconvert-cli Dot.png --to jpg
as_user test -s Dot.jpg
as_user ringconvert-cli --check || true  # says 1: nothing optional is there

step "--setup adds the shortcut and the extension, --setup --undo removes them"
user_settings=(GSETTINGS_BACKEND=keyfile)
as_user "${user_settings[@]}" ringconvert --setup
as_user "${user_settings[@]}" gsettings get org.gnome.shell enabled-extensions | grep -F "ringconvert@krkr8.github.io"
as_user "${user_settings[@]}" ringconvert --setup --undo
as_user "${user_settings[@]}" gsettings get org.gnome.shell enabled-extensions | grep -vF "ringconvert@"

step "D-Bus can start the app's file, and the menu extension finds the code"
grep -x "Exec=/usr/bin/ringconvert --gapplication-service" /usr/share/dbus-1/services/$APP_ID.service
as_user python3 -c 'import sys; sys.path.insert(0, "/usr/share/ringconvert"); import ringconvert.core.detect'
as_user /usr/bin/ringconvert --help >"$WORK/help"
grep -q -- --setup "$WORK/help"

step "Removing it leaves nothing behind"
dnf remove -y -q ringconvert >"$WORK/dnf.log" 2>&1 || { tail -40 "$WORK/dnf.log"; exit 1; }
left=$(find /usr /etc -iname '*ringconvert*' -print)
[[ -z $left ]] || { echo "Left behind: $left"; exit 1; }
step "Package OK"
