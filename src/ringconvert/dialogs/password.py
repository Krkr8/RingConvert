# SPDX-License-Identifier: GPL-3.0-or-later
"""Asks for the password of a locked PDF before a job or a tool opens it. The
password stays in memory (core.pdf.unlock) and is dropped after the job."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gtk, Pango  # noqa: E402

from ..core import pdf  # noqa: E402
from . import ToolDialog, row  # noqa: E402


class PasswordDialog(ToolDialog):
    def __init__(self, app, path: Path, then: Callable[[], None]):
        super().__init__(app, "Locked PDF", "Unlock", width=420, reset=None)
        self.path = path
        self.then = then

        controls = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        controls.add_css_class("dialog-controls")
        name = Gtk.Label(label=path.name, xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.MIDDLE)
        name.add_css_class("meta-file")
        controls.append(row("File", name))
        self.entry = Gtk.PasswordEntry(show_peek_icon=True, hexpand=True)
        self.entry.add_css_class("num-field")
        self.entry.connect("activate", lambda _e: self.apply())
        self.entry.connect("changed", lambda _e: self._on_change())
        controls.append(row("Password", self.entry))
        self.body.append(controls)
        self.set_focus(self.entry)
        self._on_change()

    def _on_change(self) -> None:
        self.primary_button.set_sensitive(bool(self.entry.get_text()))
        self.set_note("")

    def apply(self) -> None:
        if not self.entry.get_text():
            return
        if not pdf.unlock(self.path, self.entry.get_text()):
            self.set_note("That password doesn't open it")
            self.entry.select_region(0, -1)
            return
        self.close()
        self.then()
