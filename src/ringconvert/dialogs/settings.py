# SPDX-License-Identifier: GPL-3.0-or-later
"""Settings window: quality and where results go (core.settings)."""

from __future__ import annotations

from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gio, GLib, Gtk, Pango  # noqa: E402

from ..core import settings  # noqa: E402
from . import Segmented, ToolDialog, row  # noqa: E402

BESIDE, FOLDER = "Next to the file", "One folder"
VIDEO = {"High": "high", "Balanced": "balanced", "Small file": "small"}


class SettingsDialog(ToolDialog):
    def __init__(self, app):
        super().__init__(app, "Settings", "Save", width=500, reset="Defaults")
        self.folder = ""

        controls = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        controls.add_css_class("dialog-controls")

        self.place = Segmented([BESIDE, FOLDER], self._on_place)
        controls.append(row("Save results", self.place))
        self.folder_label = Gtk.Label(xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.START)
        self.folder_label.add_css_class("dialog-caption")
        choose = Gtk.Button(label="Choose…")
        choose.add_css_class("dialog-secondary")
        choose.connect("clicked", lambda _b: self._choose())
        self.folder_row = row("Folder", self.folder_label, choose)
        controls.append(self.folder_row)

        self.quality = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 40, 100, 1)
        self.quality.set_draw_value(False)
        self.quality.set_hexpand(True)
        self.quality_label = Gtk.Label(xalign=1, width_chars=5)
        self.quality_label.add_css_class("slider-value")
        self.quality.connect("value-changed",
                             lambda s: self.quality_label.set_text(f"{round(s.get_value())}%"))
        controls.append(row("Images", self.quality, self.quality_label))

        self.dpi = Segmented([str(d) for d in settings.DPI_CHOICES], lambda _v: None)
        unit = Gtk.Label(label="dpi")
        unit.add_css_class("dialog-caption")
        controls.append(row("PDF pages", self.dpi, unit))

        self.video = Segmented(list(VIDEO), lambda _v: None)
        controls.append(row("Videos", self.video))
        self.body.append(controls)
        self.set_note("Used by conversions and tools from now on")
        self.show_settings(settings.load())

    def show_settings(self, s: settings.Settings) -> None:
        self.folder = s.output_folder
        self.place.set_value(FOLDER if s.output_folder else BESIDE)
        self._show_folder()
        self.quality.set_value(s.image_quality)
        self.quality_label.set_text(f"{round(self.quality.get_value())}%")
        # A value typed into the file may not have a button: show the nearest.
        self.dpi.set_value(str(min(settings.DPI_CHOICES, key=lambda d: abs(d - s.pdf_dpi))))
        self.video.set_value(next(k for k, v in VIDEO.items() if v == s.video_quality))

    def current(self) -> settings.Settings:
        return settings.Settings(
            image_quality=round(self.quality.get_value()),
            pdf_dpi=int(self.dpi.value),
            video_quality=VIDEO[self.video.value],
            output_folder=self.folder if self.place.value == FOLDER else "")

    # ------------------------------------------------------------ the folder

    def _on_place(self, _option: str) -> None:
        self._show_folder()
        if self.place.value == FOLDER and not self.folder:
            self._choose()

    def _show_folder(self) -> None:
        on = self.place.value == FOLDER
        self.folder_row.set_visible(on)
        home = str(Path.home())
        shown = f"~{self.folder[len(home):]}" if self.folder.startswith(home + "/") else self.folder
        self.folder_label.set_text(shown or "None chosen")
        self.primary_button.set_sensitive(not on or bool(self.folder))

    def _choose(self) -> None:
        dialog = Gtk.FileDialog(title="Save Results To", modal=True)
        if self.folder:
            dialog.set_initial_folder(Gio.File.new_for_path(self.folder))

        def done(dlg, result):
            try:
                chosen = dlg.select_folder_finish(result)
            except GLib.Error:
                return
            if chosen.get_path():
                self.folder = chosen.get_path()
                self._show_folder()

        dialog.select_folder(self, None, done)

    # ------------------------------------------------------------ actions

    def reset(self) -> None:
        self.show_settings(settings.Settings())

    def apply(self) -> None:
        try:
            settings.save(self.current())
        except OSError as exc:
            self.set_note(f"Couldn't save: {exc.strerror}")
            return
        self.close()
