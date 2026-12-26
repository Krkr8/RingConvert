# SPDX-License-Identifier: GPL-3.0-or-later
"""`ringconvert --setup`: the parts of RingConvert that belong to a user.

A system package can't touch anybody's settings, so after installing it each
user runs this once: it adds the keyboard shortcut and switches the Shell
extension on. (install.sh does the same for its own kind of install.) Running
it again changes nothing, and a shortcut the user changed is kept.
"""

from __future__ import annotations

import sys

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio  # noqa: E402

EXTENSION = "ringconvert@krkr8.github.io"
MEDIA_KEYS = "org.gnome.settings-daemon.plugins.media-keys"
KEY_PATH = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/ringconvert/"
SHORTCUT = "<Super><Shift>c"


def _settings(schema: str, path: str | None = None) -> Gio.Settings | None:
    """None where GNOME doesn't have `schema` (Gio itself would abort)."""
    source = Gio.SettingsSchemaSource.get_default()
    if source is None or source.lookup(schema, True) is None:
        return None
    return Gio.Settings.new_with_path(schema, path) if path else Gio.Settings.new(schema)


def _add(settings: Gio.Settings, key: str, item: str) -> None:
    items = settings.get_strv(key)
    if item not in items:
        settings.set_strv(key, [*items, item])


def main() -> int:
    ok = True
    keys = _settings(MEDIA_KEYS)
    if keys is not None:
        shortcut = _settings(f"{MEDIA_KEYS}.custom-keybinding", KEY_PATH)
        shortcut.set_string("name", "RingConvert")
        shortcut.set_string("command", "ringconvert --show")
        if not shortcut.get_string("binding"):
            shortcut.set_string("binding", SHORTCUT)
        _add(keys, "custom-keybindings", KEY_PATH)
        print(f"Shortcut: {shortcut.get_string('binding')} opens the ring")
    else:
        ok = False
        print('Add a shortcut for "ringconvert --show" yourself: GNOME\'s settings aren\'t here', file=sys.stderr)
    shell = _settings("org.gnome.shell")
    if shell is not None:
        _add(shell, "enabled-extensions", EXTENSION)
        shell.set_strv("disabled-extensions",
                       [e for e in shell.get_strv("disabled-extensions") if e != EXTENSION])
        print("Shell extension: on. Log out and back in once to load it")
    else:
        ok = False
        print(f"Switch {EXTENSION} on yourself: GNOME Shell isn't here", file=sys.stderr)
    Gio.Settings.sync()
    return 0 if ok else 1
