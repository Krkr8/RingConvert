# SPDX-License-Identifier: GPL-3.0-or-later
"""`ringconvert --setup`: the parts of RingConvert that belong to a user.

A system package can't touch anybody's settings, so after installing it each
user runs this once: it adds the keyboard shortcut and switches the Shell
extension on (install.sh does the same for its own kind of install). Running it
again changes nothing, and a shortcut the user changed is kept.
`ringconvert --setup --undo` takes both out again, before removing the package.
"""

from __future__ import annotations

import sys
from pathlib import Path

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


def _put(settings: Gio.Settings, key: str, item: str, wanted: bool) -> None:
    """Have `item` in the list `key` or not; the other entries stay as they are."""
    items = settings.get_strv(key)
    if (item in items) != wanted:
        settings.set_strv(key, [*items, item] if wanted else [i for i in items if i != item])


def _command() -> str:
    started = Path(sys.argv[0])
    return str(started.absolute()) if started.name == "ringconvert" else "ringconvert"


def _shortcut(undo: bool) -> bool:
    keys = _settings(MEDIA_KEYS)
    entry = _settings(f"{MEDIA_KEYS}.custom-keybinding", KEY_PATH)
    if keys is None or entry is None:
        print('GNOME\'s shortcut settings aren\'t here: add a shortcut for "ringconvert --show" yourself',
              file=sys.stderr)
        return False
    if undo:
        _put(keys, "custom-keybindings", KEY_PATH, False)
        for key in ("name", "command", "binding"):
            entry.reset(key)
        print("Shortcut: removed")
        return True
    entry.set_string("name", "RingConvert")
    entry.set_string("command", f"{_command()} --show")
    if not entry.get_string("binding"):
        entry.set_string("binding", SHORTCUT)
    _put(keys, "custom-keybindings", KEY_PATH, True)
    print(f"Shortcut: {entry.get_string('binding')} opens the ring")
    return True


def _extension(undo: bool) -> bool:
    shell = _settings("org.gnome.shell")
    if shell is None:
        print(f"GNOME Shell's settings aren't here: switch {EXTENSION} on yourself", file=sys.stderr)
        return False
    _put(shell, "enabled-extensions", EXTENSION, not undo)
    _put(shell, "disabled-extensions", EXTENSION, False)
    print("Shell extension: off" if undo else "Shell extension: on. Log out and back in once to load it")
    return True


def main(args: list[str]) -> int:
    if args not in ([], ["--undo"]):
        print("Usage: ringconvert --setup [--undo]", file=sys.stderr)
        return 2
    undo = args == ["--undo"]
    done = [_shortcut(undo), _extension(undo)]
    Gio.Settings.sync()
    return 0 if all(done) else 1
