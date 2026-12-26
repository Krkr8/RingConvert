# SPDX-License-Identifier: GPL-3.0-or-later
# The Fedora package. The code goes to /usr/share/ringconvert, not into a folder
# that belongs to one Python version, so a Fedora upgrade can't leave it behind.
Name:           ringconvert
Version:        1.0.0
Release:        1%{?dist}
Summary:        Drag a file, press Shift, drop it on a format to convert it

License:        GPL-3.0-or-later
URL:            https://github.com/Krkr8/RingConvert
Source0:        %{url}/archive/v%{version}/%{name}-%{version}.tar.gz
BuildArch:      noarch

BuildRequires:  python3-devel
BuildRequires:  desktop-file-utils
BuildRequires:  appstream

Requires:       python3 >= 3.11
Requires:       python3-gobject
Requires:       python3-cairo
Requires:       gtk4
Requires:       libadwaita
Requires:       hicolor-icon-theme
Requires:       python3-pillow
Requires:       python3-PyMuPDF
Requires:       python3-img2pdf
# Each of these only adds conversions; RingConvert says so when one is missing.
Recommends:     gnome-shell >= 50
Recommends:     nautilus-python
Recommends:     (ffmpeg or ffmpeg-free)
Recommends:     libreoffice-writer
Recommends:     libreoffice-calc
Recommends:     libreoffice-impress
Recommends:     pandoc-cli
Recommends:     ghostscript
Recommends:     perl-Image-ExifTool
Recommends:     libavif-tools
Recommends:     librsvg2-tools
Recommends:     libjxl-utils
Recommends:     tesseract
Recommends:     tesseract-langpack-eng
Recommends:     tesseract-osd

%global app_id io.github.krkr8.RingConvert
%global uuid ringconvert@krkr8.github.io

%description
RingConvert is a file converter for GNOME. Drag a file and press Shift: a ring
of formats opens at the cursor. Drop the file on one to convert it, or press
Shift again for tools such as compress, crop, redact, join and split. It also
adds a right-click menu to Files and has a command line.

After installing, every user runs "ringconvert --setup" once. It adds the
keyboard shortcut and switches the GNOME Shell extension on.

%prep
%autosetup -n RingConvert-%{version}

%build
# Nothing to compile.

%install
install -d %{buildroot}%{_datadir}/%{name}
cp -a src/ringconvert %{buildroot}%{_datadir}/%{name}/
for command in ringconvert:ringconvert.app ringconvert-cli:ringconvert.cli; do
    target=%{buildroot}%{_bindir}/${command%%%%:*}
    install -Dpm755 scripts/launcher.py $target
    sed -i -e 's|@RINGCONVERT_SRC@|%{_datadir}/%{name}|' \
        -e "s|@RINGCONVERT_MODULE@|${command#*:}|" \
        -e 's|@RINGCONVERT_REPAIR@|Install it again: sudo dnf reinstall ringconvert.|' $target
done
install -Dpm644 data/%{app_id}.desktop %{buildroot}%{_datadir}/applications/%{app_id}.desktop
install -Dpm644 data/icons/hicolor/scalable/apps/%{app_id}.svg \
    %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/%{app_id}.svg
install -Dpm644 data/dbus-1/%{app_id}.service %{buildroot}%{_datadir}/dbus-1/services/%{app_id}.service
install -Dpm644 data/autostart/%{app_id}.desktop %{buildroot}%{_sysconfdir}/xdg/autostart/%{app_id}.desktop
install -Dpm644 packaging/%{app_id}.metainfo.xml %{buildroot}%{_metainfodir}/%{app_id}.metainfo.xml
sed -i 's|^Exec=ringconvert|Exec=%{_bindir}/ringconvert|' \
    %{buildroot}%{_datadir}/dbus-1/services/%{app_id}.service \
    %{buildroot}%{_sysconfdir}/xdg/autostart/%{app_id}.desktop
install -Dpm644 nautilus/ringconvert-nautilus.py \
    %{buildroot}%{_datadir}/nautilus-python/extensions/ringconvert-nautilus.py
sed -i 's|@RINGCONVERT_SRC@|%{_datadir}/%{name}|' \
    %{buildroot}%{_datadir}/nautilus-python/extensions/ringconvert-nautilus.py
install -Dpm644 -t %{buildroot}%{_datadir}/gnome-shell/extensions/%{uuid} \
    gnome-extension/%{uuid}/metadata.json gnome-extension/%{uuid}/extension.js
%py_byte_compile %{python3} %{buildroot}%{_datadir}/%{name}

%check
desktop-file-validate %{buildroot}%{_datadir}/applications/%{app_id}.desktop
desktop-file-validate %{buildroot}%{_sysconfdir}/xdg/autostart/%{app_id}.desktop
appstreamcli validate --no-net %{buildroot}%{_metainfodir}/%{app_id}.metainfo.xml
if grep -rn '@RINGCONVERT_' %{buildroot}%{_bindir} %{buildroot}%{_datadir}/nautilus-python; then exit 1; fi

%files
%license LICENSE
%doc README.md CHANGELOG.md
%{_bindir}/ringconvert
%{_bindir}/ringconvert-cli
%{_datadir}/%{name}/
%{_datadir}/applications/%{app_id}.desktop
%{_datadir}/icons/hicolor/scalable/apps/%{app_id}.svg
%{_datadir}/dbus-1/services/%{app_id}.service
%{_metainfodir}/%{app_id}.metainfo.xml
%config(noreplace) %{_sysconfdir}/xdg/autostart/%{app_id}.desktop
# Shared with packages that are only recommended.
%dir %{_datadir}/nautilus-python
%dir %{_datadir}/nautilus-python/extensions
%{_datadir}/nautilus-python/extensions/ringconvert-nautilus.py
%dir %{_datadir}/gnome-shell
%dir %{_datadir}/gnome-shell/extensions
%{_datadir}/gnome-shell/extensions/%{uuid}/

%changelog
* Sat Nov 14 2026 RingConvert contributors <noreply@github.com> - 1.0.0-1
- First package
