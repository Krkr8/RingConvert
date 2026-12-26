# Changelog

All notable changes to RingConvert. Versions follow [Semantic Versioning](https://semver.org).

## [Unreleased]

### Security
- Redacting a PDF now really removes what's under a box in two cases where it didn't: on rotated
  pages the box missed the text, and the values of form fields stayed in the file. Comments under
  a box, bookmarks, attached files and alternative texts are removed as well. **If you redacted a
  PDF form or a rotated page with 1.0.0 or older, check that copy and redact the original again.**

### Added
- **Cancel:** a job without a visible ring shows a notification with a Cancel button.
- **Settings** window: image, video and PDF page quality, and a folder for results. The command line
  has `--quality`, `--dpi`, `--video-quality` and `--output-dir`.
- **Join** images and PDFs into one PDF, and **Split** a PDF into pages.
- Locked PDFs: RingConvert asks for the password. It is kept in memory until the job ends, and never
  put on a command line.
- More files to convert from: SVG, ICO, PSD, JPEG XL, camera RAW (the JPEG inside it), EPUB, AVI, WMV,
  FLV, MPEG, 3GP, MTS, AAC, WMA and AIFF.
- Text recognition (OCR) for scanned pages, in PDF to TXT and PDF to DOCX.
- A spec file for a Fedora package, and `ringconvert --setup` to add the shortcut and switch the
  extension on after installing it.
- The ring works from the keyboard (arrow keys, Enter) and with a screen reader.

### Fixed
- RingConvert starts at login on GNOME 51, which ignored the old autostart entry.
- RingConvert keeps working after a Fedora upgrade brings a new Python. If it can't start, or
  drag + Shift gets no answer, a notification says so.
- PDF annotations land where you draw them on rotated pages.
- Annotation text works in any script (Arabic, Japanese, …), on images and in PDFs.
- Videos with an odd width or height convert to MP4 and MOV.
- Subtitles are kept between MP4, MOV, MKV and WEBM; picture subtitles that a format can't hold are
  left out with a note. MP4 files with subtitles no longer fail to become MKV.
- Metadata can be stripped from videos with a timecode track, and from BMP images.
- A damaged video can't make a conversion hang any more.
- Every page of a TIFF and every sheet of a workbook is converted (`Name 1.jpg`, `Name Sheet.csv`).
- Crop, Edit, Annotate and Redact keep animations moving.
- Phone photos that hold a second picture (MPO) are turned the right way up.
- Compress never leaves a copy that isn't smaller than the original.

### Changed
- MP4 files get H.264 video and AAC or MP3 sound. DivX video and AC-3 sound used to be copied as they
  were, and many players can't open those.
- A program you install because a message asked for it works at once, without restarting RingConvert.
- `install.sh` writes the `ringconvert` commands itself and uses pip only for the libraries.
- The tests run on GitHub for every pull request.

## [1.0.0] - 2026-11-14

First public release.

### Added
- GNOME 51 support (GNOME Shell 51 / Fedora 45), next to GNOME 50.
- The Shell extension is ready for [extensions.gnome.org](https://extensions.gnome.org): homepage
  link, and `scripts/pack-extension.sh` builds the upload zip.
- Changelog, contributing guide, release guide and issue templates.

### Changed
- The ring is black smoked glass with a monochrome hover, in light and dark mode.
  `RINGCONVERT_THEME=warm` brings back the original cream-peach ring.
- The tool windows (Crop, Edit, Annotate, Add BG, Redact, Metadata) now use the same smoked-glass
  look as the ring.
- New IDs in the maintainer's own namespace: the app is `io.github.krkr8.RingConvert` and the
  extension `ringconvert@krkr8.github.io`. `install.sh` and `uninstall.sh` remove an install made
  under the old IDs (`io.github.ringconvert.RingConvert`, `ringconvert@ringconvert.github.io`).
- The extension no longer writes to the GNOME Shell log when it's switched on or off.

## [0.1.0]

Initial version: convert and tools rings, drag + Shift through the Shell extension, keyboard
shortcut, Files right-click menu, Open With, command-line tool, background service.

[Unreleased]: https://github.com/Krkr8/RingConvert/compare/v1.0.0...main
[1.0.0]: https://github.com/Krkr8/RingConvert/releases/tag/v1.0.0
[0.1.0]: https://github.com/Krkr8/RingConvert/commit/750d4da
