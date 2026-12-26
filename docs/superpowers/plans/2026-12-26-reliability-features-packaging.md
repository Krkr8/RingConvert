# Reliability, everyday features and packaging: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix every fault found in the December 2026 audit and add the missing features, in three reviewable pull requests.

**Architecture:** The converters stay in `core/` (no GTK) and the GUI and CLI keep calling the same functions. The pull requests are stacked: 2 builds on 1, 3 builds on 2. Every fix starts from a test that fails on 1.0.0.

**Tech stack:** Python 3.11+, PyMuPDF, Pillow, Pango/Cairo, ffmpeg, LibreOffice, tesseract, GTK 4, GJS, RPM.

**Spec:** the audit's findings, listed per task below.

## Global constraints

- English only: no translation work.
- Never overwrite; every output name comes from `core/naming.py`.
- Every external program is optional and raises `BackendMissing` with a hint.
- At most 9 ring segments; the hub is a readout, never a button.
- Dialogs use `ToolDialog` and the `--rc-*` colours in `style.css`.
- New source files start with the SPDX line. No personal data anywhere.
- The Shell extension's UUID never changes.

## Review focus

- A redaction that looks right but leaves the text in the file (forms, rotated pages, bookmarks, attachments).
- Cancelling half-way through a batch: finished files stay, partial files go, the original is untouched.
- A PDF password must not reach a command line, a log or a notification.
- Joining files of mixed kinds, or with a locked PDF among them.
- An installed copy after Python itself is upgraded.

---

## Pull request 1: fixes (`fix/redaction-and-reliability`)

### Task 1: PDF redaction and annotation
**Files:** `core/pdf.py`, `core/text.py` (new), `core/imageops.py`, `dialogs/annotate.py`; `tests/test_pdf.py`, `tests/test_tools.py`
**Produces:** `text.layout(cr, text, size)`, `text.render(text, size, color) -> PIL.Image`
- [ ] Tests: the text under a box is gone at 0/90/180/270°; a form value under a box is not in the saved bytes and other fields stay; bookmarks and attachments are gone, with a note; an annotation lands where it was drawn at each rotation; Arabic and Japanese notes leave visible ink.
- [ ] Boxes and points arrive in displayed coordinates: map them with `page.derotation_matrix`.
- [ ] Delete widgets that touch a box, the XFA form copy, bookmarks and attachments.
- [ ] Text is laid out by Pango (font fallback, right-to-left). In PDFs, text outside Latin-1 becomes a stamp annotation that keeps the text in its contents.

### Task 2: Video and audio
**Files:** `core/media.py`; `tests/test_media.py`
- [ ] Tests: 321×241 WEBM → MP4 is 320×240; MP4 with subtitles → MKV keeps them; MKV with subtitles → MP4 keeps them; picture subtitles are left out with a note; stripping an MP4 with a timecode track works; 200 KB of ffmpeg errors ends in an error, not a hang.
- [ ] Crop to even sizes for H.264, choose a subtitle codec per container, drop data tracks when stripping, and send ffmpeg's errors to a temporary file.

### Task 3: Nothing lost silently
**Files:** `core/image.py`, `core/imageops.py`, `core/office.py`, `core/compress.py`, `core/metadata.py`, `jobs.py`; tests alongside
- [ ] Tests: Crop/Edit/Annotate/Redact keep all frames of an animation; a 3-page TIFF becomes 3 images; Compress keeps its 3 pages; editing it keeps page 1 with a note; a 2-sheet workbook becomes 2 CSV files; Compress leaves no file when it can't make a smaller one; BMP strips.
- [ ] A job with no output and no failure gets the notification title "Nothing to do".

### Task 4: Starting reliably
**Files:** `scripts/launcher.py` (new), `install.sh`, `uninstall.sh`, `data/autostart/*`, `extension.js`; `tests/test_install.py`, `tests/test_shell_extension.py`
- [ ] Tests: the autostart entry has no `X-GNOME-Autostart-Phase`; the installed commands run with no `ringconvert` package in Python's folders; a missing source folder produces a notification and exit status 1; the extension reports an app that can't start, once.
- [ ] install.sh writes the two commands itself and uses pip only for the libraries.

### Task 5: Checks on GitHub and documents
**Files:** `.github/workflows/tests.yml` (new), `README.md`, `CHANGELOG.md`, `TESTING.md`, `CONTRIBUTING.md`
- [ ] Run the test suite in Fedora 44 and 45 containers on every pull request.
- [ ] Stop saying the extension is already listed on extensions.gnome.org.

## Pull request 2: everyday features (`feat/cancel-settings-join-split`)

### Task 6: Cancel
**Files:** `core/procs.py` (new), every `subprocess` user in `core/`, `jobs.py`, `app.py`, `ring_window.py`, `cli.py`
**Produces:** `procs.CancelToken` (`cancel()`, `cancelled`), `procs.use(token)`, `procs.check()`, `procs.run(cmd, **kw)`, `errors.Cancelled`
- [ ] Tests: cancelling kills the running program within a second and leaves no partial file; a batch keeps what was finished; the original is unchanged.
- [ ] Esc still hides the ring. A job without a visible ring shows a notification with a **Cancel** button.

### Task 7: Settings
**Files:** `core/settings.py` (new), `dialogs/settings.py` (new), `app.py`, desktop file
**Produces:** `settings.Settings(image_quality=92, pdf_dpi=200, video_quality="high", output_folder="")`, `settings.load()`, `settings.save(s)`
- [ ] Tests: a round trip; a damaged file means defaults; out-of-range values are clamped; converters use the values.
- [ ] Opens from the app icon's menu, `ringconvert --settings`, or Ctrl+comma in the ring.

### Task 8: Join, split and locked PDFs
**Files:** `core/pdf.py`, `core/detect.py`, `ring_widget.py` (icons), `dialogs/password.py` (new), `app.py`, `cli.py`, `nautilus/`
**Produces:** `pdf.join(paths)`, `pdf.split(path)`, `pdf.locked(path)`, `pdf.unlock(path, password)`, `errors.PasswordNeeded`
- [ ] Tests: join keeps order across images and PDFs; split numbers pages; JOIN needs two files; a wrong password is refused; every PDF conversion and tool works once unlocked; the password isn't in any command line.

### Task 9: Keyboard and screen readers
**Files:** `ring_widget.py`, `ring_window.py`
- [ ] Tests: arrows skip dimmed segments and wrap; Enter starts the selected segment; Enter without a file asks for one; the ring names itself and the selection.

## Pull request 3: more files, OCR and a Fedora package (`feat/formats-ocr-packaging`)

### Task 10: More file types
**Files:** `core/detect.py`, `core/image.py`, `core/office.py`, `core/media.py`, desktop file
- [ ] Read SVG, ICO, PSD, JXL, camera RAW (the embedded JPEG), EPUB, AVI, WMV, FLV, MPEG, 3GP, MPEG-TS, AAC, WMA and AIFF. They are inputs only; image tools write PNG.

### Task 11: Text from scans
**Files:** `core/ocr.py` (new), `core/pdf.py`
- [ ] PDF → TXT and PDF → DOCX read pages without text with tesseract, with a note.

### Task 12: Fedora package
**Files:** `packaging/ringconvert.spec`, `packaging/*.metainfo.xml`, `.copr/Makefile`, `app.py` (`--setup`), workflow
- [ ] CI builds the RPM in Fedora 44 and 45, installs it and runs a conversion. The package depends on Fedora's Python version, so an upgrade can't leave it behind silently.
- [ ] `ringconvert --setup` adds the shortcut and switches the extension on for the current user.
