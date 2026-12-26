# SPDX-License-Identifier: GPL-3.0-or-later
"""PDF to DOCX in a process of its own, so that it can be cancelled: pdf2docx
can work for minutes and has no way to stop. Started by core.pdf.to_docx, which
writes {"src", "dst", "password"} to stdin (a password on the command line
would be visible to every user of the computer)."""

import json
import sys


def main() -> int:
    from ringconvert.core import backends

    task = json.load(sys.stdin)
    pdf2docx = backends.require_module("pdf2docx")
    converter = pdf2docx.Converter(task["src"], password=task["password"])
    try:
        converter.convert(task["dst"])
    finally:
        converter.close()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(exc, file=sys.stderr)
        sys.exit(1)
