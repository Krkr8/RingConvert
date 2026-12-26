# SPDX-License-Identifier: GPL-3.0-or-later
"""The Fedora package's files agree with the rest, and `ringconvert --setup`.
packaging/try-package.sh (run by GitHub) builds and installs the real package."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tomllib
from xml.etree import ElementTree

import pytest
from test_install import APP_ID, KEY_PATH, OTHER_KEY, ROOT, UUID, home, needs_gsettings  # noqa: F401

import ringconvert
from ringconvert import firstrun

METAINFO = ROOT / f"packaging/{APP_ID}.metainfo.xml"
SPEC = (ROOT / "packaging/ringconvert.spec").read_text(encoding="utf-8")


def test_one_version_everywhere():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    released = ElementTree.parse(METAINFO).find("releases/release").get("version")
    assert project == ringconvert.__version__ == released
    assert re.search(r"^Version: +(\S+)", SPEC, re.M)[1] == project


def test_metainfo_belongs_to_the_desktop_file():
    root = ElementTree.parse(METAINFO).getroot()
    assert root.findtext("id") == APP_ID
    assert (ROOT / "data" / root.findtext("launchable")).exists()


@pytest.mark.skipif(not shutil.which("appstreamcli"), reason="needs appstreamcli")
def test_metainfo_is_valid():
    proc = subprocess.run(["appstreamcli", "validate", "--no-net", METAINFO], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout


def test_the_launcher_has_no_placeholder_the_package_forgets():
    launcher = (ROOT / "scripts/launcher.py").read_text(encoding="utf-8")
    installer = (ROOT / "install.sh").read_text(encoding="utf-8")
    for name in set(re.findall(r"@RINGCONVERT_\w+@", launcher)):
        assert f"|{name}|" in SPEC and f"|{name}|" in installer


@needs_gsettings
def test_setup_and_undo(home):  # noqa: F811
    def setup(*args):
        code = f"import sys; sys.path.insert(0, {str(ROOT / 'src')!r}); from ringconvert import firstrun; "
        proc = home.call(sys.executable, "-c", code + f"sys.exit(firstrun.main({list(args)}))")
        assert proc.returncode == 0, proc.stderr

    def get(*key):
        return home.call("gsettings", "get", *key).stdout.strip()

    keys = (firstrun.MEDIA_KEYS, "custom-keybindings")
    entry = f"{firstrun.MEDIA_KEYS}.custom-keybinding:{KEY_PATH}"
    enabled = ("org.gnome.shell", "enabled-extensions")
    before = get(*keys), get(*enabled)
    setup()
    home.call("gsettings", "set", entry, "binding", "<Super>r")
    setup()  # twice: nothing doubled, a changed shortcut kept
    assert get(*keys) == f"['{OTHER_KEY}', '{KEY_PATH}']"
    assert get(*enabled) == f"['ding@rastersoft.com', '{UUID}']"
    assert get(entry, "binding") == "'<Super>r'" and get(entry, "command") == "'ringconvert --show'"
    setup("--undo")
    assert (get(*keys), get(*enabled)) == before
    assert get(entry, "command") == "''"


def test_setup_refuses_a_typo(capsys):
    assert firstrun.main(["--udno"]) == 2
    assert "Usage" in capsys.readouterr().err
