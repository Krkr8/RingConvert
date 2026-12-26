# SPDX-License-Identifier: GPL-3.0-or-later
"""RingConvert GTK application.

    ringconvert            show the convert ring; drag files onto it
    ringconvert FILE...    show the ring for these files (hover + click a format)
    ringconvert --tools    start on the tools ring (Shift switches rings while it has focus)
    ringconvert --stay     keep the ring open after each drop (handy for testing)
    ringconvert --show     toggle the ring (what the keyboard shortcut runs)
    ringconvert --service  stay resident in the background without a window (autostart)
    ringconvert --settings open the Settings window
    ringconvert --setup    add the shortcut and switch the Shell extension on (for the Fedora
                           package); --setup --undo takes them out again
    ringconvert --quit     stop the running instance

Single instance: later launches hand their options and files to the running
one. The app also exports io.github.krkr8.RingConvert on D-Bus (dbus.py)
and is D-Bus activatable, so Show/ShowTools/Hide start it when needed.
"""

from __future__ import annotations

import sys
from importlib import resources
from pathlib import Path

import gi

gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from . import APP_ID  # noqa: E402
from .core import pdf  # noqa: E402
from .core.detect import detect  # noqa: E402
from .dbus import RingService, show_in_files  # noqa: E402
from .debug import debug  # noqa: E402
from .jobs import Job, build_notification, running_notification  # noqa: E402
from .ring_window import DIALOG_TOOLS, DIRECT_TOOLS, SINGLE_FILE_TOOLS, TOGETHER_TOOLS, RingWindow  # noqa: E402

# A job this long without a visible ring gets a notification with Cancel.
ANNOUNCE_MS = 1500


class RingConvertApp(Adw.Application):
    def __init__(self):
        # HANDLES_COMMAND_LINE: every launch hands its own options and files to
        # the running instance, so `ringconvert FILE` means the convert ring
        # even when an earlier `--tools --stay` instance is still up.
        super().__init__(application_id=APP_ID,
                         flags=Gio.ApplicationFlags.HANDLES_OPEN | Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.window: RingWindow | None = None
        self.stay = False
        self.mode = "convert"
        self.resident = False
        self._job_count = 0
        self._jobs: dict[int, Job] = {}  # running
        self._settings = None  # the Settings window while it is open
        self._service = RingService(self)
        self.add_main_option("stay", 0, GLib.OptionFlags.NONE, GLib.OptionArg.NONE,
                             "Keep the ring open after each drop", None)
        self.add_main_option("tools", 0, GLib.OptionFlags.NONE, GLib.OptionArg.NONE,
                             "Start on the tools ring", None)
        self.add_main_option("show", 0, GLib.OptionFlags.NONE, GLib.OptionArg.NONE,
                             "Show the ring, or hide it if it is showing", None)
        self.add_main_option("service", 0, GLib.OptionFlags.NONE, GLib.OptionArg.NONE,
                             "Run in the background without showing the ring", None)
        self.add_main_option("settings", 0, GLib.OptionFlags.NONE, GLib.OptionArg.NONE,
                             "Open the Settings window", None)
        # Handled in main(); listed here for --help.
        self.add_main_option("setup", 0, GLib.OptionFlags.NONE, GLib.OptionArg.NONE,
                             "Add the shortcut and switch the Shell extension on (--setup --undo: remove)", None)
        self.add_main_option("quit", 0, GLib.OptionFlags.NONE, GLib.OptionArg.NONE,
                             "Stop the running instance", None)

    def do_command_line(self, command_line: Gio.ApplicationCommandLine) -> int:
        options = command_line.get_options_dict()
        if options.contains("quit"):
            debug("command line: quit")
            self.quit()
            return 0
        if options.contains("service"):
            debug("command line: service")
            self.become_resident()
            return 0
        if options.contains("settings"):
            self.show_settings()
            return 0
        if options.contains("stay"):
            self.stay = True
            if self.window is not None:
                self.window.stay = True
        mode = "tools" if options.contains("tools") else "convert"
        files = [command_line.create_file_for_arg(arg) for arg in command_line.get_arguments()[1:]]
        debug("command line %s cwd=%s -> mode=%s stay=%s",
              command_line.get_arguments(), command_line.get_cwd(), mode, self.stay)
        if options.contains("show") and not files:
            self.toggle_ring(mode)
        else:
            self.show_ring(files, mode)
        return 0

    def become_resident(self) -> None:
        """Keep running with no window until quit (autostart, D-Bus activation)."""
        if not self.resident:
            self.resident = True
            self.hold()

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        css = Gtk.CssProvider()
        css.load_from_string(resources.files("ringconvert").joinpath("style.css").read_text())
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        open_files = Gio.SimpleAction.new("show-in-files", GLib.VariantType.new("as"))
        open_files.connect("activate", lambda _a, uris: show_in_files(uris.unpack()))
        self.add_action(open_files)
        quit_action = Gio.SimpleAction.new("quit", None)
        quit_action.connect("activate", lambda *_: self.quit())
        self.add_action(quit_action)
        settings_action = Gio.SimpleAction.new("settings", None)
        settings_action.connect("activate", lambda *_: self.show_settings())
        self.add_action(settings_action)
        cancel_action = Gio.SimpleAction.new("cancel-job", GLib.VariantType.new("i"))
        cancel_action.connect("activate", lambda _a, job_id: self.cancel_job(job_id.unpack()))
        self.add_action(cancel_action)

        # Started by D-Bus (a Show call, a notification button) rather than a
        # command line: stay up like the autostarted service.
        if self.get_flags() & Gio.ApplicationFlags.IS_SERVICE:
            self.become_resident()

    def do_dbus_register(self, connection: Gio.DBusConnection, object_path: str) -> bool:
        if not Adw.Application.do_dbus_register(self, connection, object_path):
            return False
        self._service.register(connection, object_path)
        return True

    def do_dbus_unregister(self, connection: Gio.DBusConnection, object_path: str) -> None:
        self._service.unregister()
        Adw.Application.do_dbus_unregister(self, connection, object_path)

    def do_shutdown(self) -> None:
        # Don't leave half-written files or a stray ffmpeg behind.
        for job in list(self._jobs.values()):
            job.cancel()
        for job in list(self._jobs.values()):
            job.wait(3)
        Adw.Application.do_shutdown(self)

    def do_activate(self) -> None:
        self.show_ring()

    def do_open(self, files, _n_files, _hint) -> None:
        self.show_ring(list(files))

    def show_ring(self, files: list[Gio.File] | None = None, mode: str | None = None) -> None:
        if self.window is None:
            self.window = RingWindow(self, stay=self.stay, mode=mode or self.mode)
        self.window.present_ring(files, mode)

    def ring_shown(self) -> bool:
        if self.window is not None:
            debug("ring state: visible=%s closing=%s busy=%s windows=%d", self.window.get_visible(),
                  self.window.ring.closing, self.window.busy, len(self.get_windows()))
        return self.window is not None and self.window.shown

    def show_at(self, x: int, y: int, mode: str) -> None:
        """D-Bus Show/ShowTools. Wayland won't let us place the window: the
        Shell extension moves it to the (x, y) it asked for (or the cursor)."""
        self.show_ring(None, mode)

    def hide_ring(self) -> None:
        if self.ring_shown():
            self.window.dismiss()

    def toggle_ring(self, mode: str) -> None:
        """`--show` (the keyboard shortcut): open the ring, or close it if open."""
        if self.ring_shown():
            self.hide_ring()
        else:
            self.show_ring(None, mode)

    def do_window_removed(self, window) -> None:
        # A closed ring leaves the application but stays alive while we hold
        # it (GTK4 only emits "destroy" on the last unref), and re-presenting
        # it would make a window outside the app: forget it, build a new one.
        if self.window is window:
            self.window = None
        if self._settings is window:
            self._settings = None
        Adw.Application.do_window_removed(self, window)

    # ------------------------------------------------------------ jobs

    def open_tool(self, paths, tool: str) -> None:
        """Show the dialog for a tools-ring segment."""
        from .dialogs import open_dialog

        self._with_passwords(paths, lambda: open_dialog(self, tool, paths))

    def show_settings(self) -> None:
        from .dialogs.settings import SettingsDialog

        if self._settings is None:
            self._settings = SettingsDialog(self)
        self._settings.present()

    def _first_locked(self, paths) -> Path | None:
        return next((Path(p) for p in paths if detect(p).kind == "pdf" and pdf.locked(Path(p))), None)

    def _with_passwords(self, paths, then) -> None:
        """Run `then` once every locked PDF in `paths` has its password; never
        if the user closes the password window."""
        from .dialogs import password

        path = self._first_locked(paths)
        if path is None:
            then()
        else:
            password.PasswordDialog(self, path, lambda: self._with_passwords(paths, then)).present()

    def convert_files(self, paths, target: str) -> None:
        """D-Bus Convert (the Files menu): convert without showing the ring."""
        self.start_job(list(paths), target, None)

    def run_menu_tool(self, paths, tool: str) -> None:
        """D-Bus RunTool (the Files menu): a tools-ring entry without the ring."""
        paths = list(paths)
        if tool in SINGLE_FILE_TOOLS and len(paths) > 1:
            raise ValueError(f"{tool} works on one file at a time")
        if tool in TOGETHER_TOOLS and len(paths) < 2:
            raise ValueError(f"{tool} needs at least two files")
        if tool in DIRECT_TOOLS:
            self.start_job(paths, tool, None, DIRECT_TOOLS[tool])
        elif tool in DIALOG_TOOLS:
            self.open_tool(paths, tool)
        else:
            raise ValueError(f"unknown tool: {tool}")

    def run_tool(self, paths, tool: str, work) -> None:
        """Run a dialog's `work(path, progress) -> Result` on each path in a thread."""
        self.start_job(paths, tool, None, work)

    def start_job(self, paths, target: str, window: RingWindow | None, work=None) -> None:
        if window is not None and self._first_locked(paths) is not None:
            # The password window replaces the ring; the job then runs without it.
            window.job_finished()
            window = None
        self._with_passwords(paths, lambda: self._run_job(paths, target, window, work))

    def cancel_job(self, job_id: int) -> None:
        job = self._jobs.get(job_id)
        if job is not None:
            debug("cancel job %d", job_id)
            job.cancel()

    def announce_jobs(self, only: int | None = None) -> bool:
        """Notify, with a Cancel button, about running jobs no ring shows."""
        if not self.ring_shown():
            for job_id, job in self._jobs.items():
                if only in (None, job_id) and not job.cancelled:
                    self.send_notification(f"job-{job_id}", running_notification(job, job_id))
        return GLib.SOURCE_REMOVE

    def _run_job(self, paths, target: str, window: RingWindow | None, work=None) -> None:
        self._job_count += 1
        job_id = self._job_count
        self.hold()  # keep running until the job reports, even if the ring closes

        def progress(fraction: float) -> bool:
            if window is not None and self.window is window:
                window.job_progress(fraction)
            return GLib.SOURCE_REMOVE

        def done(job: Job, result, failures) -> bool:
            del self._jobs[job_id]
            pdf.forget(paths)
            self.send_notification(f"job-{job_id}", build_notification(job, result, failures))
            for out in result.outputs:
                print(f"→ {out}", flush=True)
            for path, exc in failures:
                print(f"ringconvert: {path.name}: {exc}", file=sys.stderr, flush=True)
            if window is not None and self.window is window:
                window.job_finished()
            self.release()
            return GLib.SOURCE_REMOVE

        job = self._jobs[job_id] = Job(paths, target, progress, done, work, target in TOGETHER_TOOLS)
        job.start()
        GLib.timeout_add(ANNOUNCE_MS, self.announce_jobs, job_id)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    if argv[1:2] == ["--setup"]:  # no window, no running instance needed
        from . import firstrun

        return firstrun.main(argv[2:])
    return RingConvertApp().run(argv)


if __name__ == "__main__":
    sys.exit(main())
