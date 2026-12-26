# SPDX-License-Identifier: GPL-3.0-or-later
"""Cancelling: programs die at once, unfinished files go, finished ones stay."""

import threading
import time
from pathlib import Path

import pytest

from conftest import ffmpeg_gen, needs
from ringconvert.core import convert, procs
from ringconvert.core.convert import convert_many
from ringconvert.core.errors import Cancelled


def cancel_after(token, seconds):
    timer = threading.Timer(seconds, token.cancel)
    timer.start()
    return timer


def running(seconds: str) -> bool:
    """Whether a `sleep seconds` is still there."""
    for proc in Path("/proc").iterdir():
        try:
            if proc.name.isdigit() and (proc / "cmdline").read_bytes() == f"sleep\0{seconds}\0".encode():
                return True
        except OSError:
            pass
    return False


def test_run_returns_output_and_input_reaches_the_program():
    done = procs.run(["sh", "-c", "cat; echo problem >&2; exit 3"], input="hello")
    assert (done.returncode, done.stdout, done.stderr) == (3, "hello", "problem\n")


def test_cancel_kills_the_program_and_its_children():
    token = procs.CancelToken()
    started = time.monotonic()
    with procs.use(token), pytest.raises(Cancelled):
        cancel_after(token, 0.3)
        procs.run(["sh", "-c", "sleep 31.4159 & wait"])  # a script that starts the real program
    assert time.monotonic() - started < 3
    time.sleep(0.1)
    assert not running("31.4159")


def test_nothing_starts_once_cancelled(tmp_path):
    token = procs.CancelToken()
    token.cancel()
    with procs.use(token), pytest.raises(Cancelled):
        procs.run(["touch", str(tmp_path / "made")])
    assert not (tmp_path / "made").exists()
    procs.run(["touch", str(tmp_path / "made")])  # other work goes on
    assert (tmp_path / "made").exists()


def test_an_error_in_the_caller_kills_the_program():
    with pytest.raises(KeyboardInterrupt):
        with procs.popen(["sleep", "27.1828"]):
            raise KeyboardInterrupt
    assert not running("27.1828")


@needs("ffmpeg")
def test_cancelled_video_leaves_nothing_behind(tmp_path):
    src = ffmpeg_gen(tmp_path / "Long.mp4", "-f", "lavfi", "-i", "testsrc2=s=1280x720:d=60:r=30",
                     "-c:v", "mpeg4", "-q:v", "9")
    size = src.stat().st_size
    token = procs.CancelToken()
    with procs.use(token), pytest.raises(Cancelled):
        convert(src, "webm", progress=lambda f: f > 0 and token.cancel())
    assert [p.name for p in tmp_path.iterdir()] == ["Long.mp4"] and src.stat().st_size == size


def test_cancelled_pages_leave_nothing_behind(pdf3):
    token = procs.CancelToken()
    with procs.use(token), pytest.raises(Cancelled):
        convert(pdf3, "png", progress=lambda _f: token.cancel())
    assert [p.name for p in pdf3.parent.iterdir()] == ["Report.pdf"]


def test_a_cancelled_batch_keeps_what_is_finished(jpg, png_rgba):
    token = procs.CancelToken()
    with procs.use(token):
        result, failures = convert_many([jpg, png_rgba], "webp", lambda _f: token.cancel())
    assert [p.name for p in result.outputs] == ["Photo.webp"] and not failures
    assert not (png_rgba.parent / "Logo.webp").exists()
