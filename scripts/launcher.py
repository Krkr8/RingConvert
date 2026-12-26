#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""RingConvert launcher. install.sh copies this to ~/.local/bin and fills in the @…@ parts.

It runs the code straight from the folder install.sh was started in, not from
a pip package: those live in a folder per Python version, so they vanish when a
Fedora upgrade brings a new Python. If RingConvert can't start, it says so in a
notification, because a shortcut or a menu has nowhere else to show an error.
"""

import importlib
import subprocess
import sys

SOURCE = "@RINGCONVERT_SRC@"
MODULE = "@RINGCONVERT_MODULE@"


def complain(reason: str) -> None:
    text = f"{reason}\nRun ./install.sh again from the RingConvert folder."
    print(f"RingConvert can't start: {text}", file=sys.stderr)
    if sys.stderr.isatty():
        return
    try:
        subprocess.run(["notify-send", "--app-name=RingConvert", "--icon=dialog-error",
                        "RingConvert can't start", text], timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        pass


sys.path.insert(0, SOURCE)
try:
    main = importlib.import_module(MODULE).main
except Exception as exc:  # moved folder, missing library, …
    complain(f"{type(exc).__name__}: {exc}")
    sys.exit(1)
sys.exit(main())
