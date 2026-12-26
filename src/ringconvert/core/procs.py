# SPDX-License-Identifier: GPL-3.0-or-later
"""Running external programs so that a job can be cancelled.

A job runs under `use(token)` in its own thread. `run` and `popen` start
programs for it, and `token.cancel()`, from any thread, kills the one that is
running with everything it started. Work done in Python calls `check()`
between steps. Both raise `Cancelled` in the job's thread, where the
converters clean up their unfinished files like after any other error.
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import threading

from .errors import Cancelled


class CancelToken:
    def __init__(self):
        self._cancelled = threading.Event()
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None

    @property
    def cancelled(self) -> bool:
        return self._cancelled.is_set()

    def cancel(self) -> None:
        self._cancelled.set()
        with self._lock:
            if self._proc is not None:
                _kill(self._proc)

    def _watch(self, proc: subprocess.Popen | None) -> None:
        with self._lock:
            self._proc = proc
            if proc is not None and self.cancelled:  # cancelled while it was starting
                _kill(proc)


_job = threading.local()


@contextlib.contextmanager
def use(token: CancelToken):
    """Make `token` the one this thread's `run`, `popen` and `check` obey."""
    previous = getattr(_job, "token", None)
    _job.token = token
    try:
        yield token
    finally:
        _job.token = previous


def check() -> None:
    """Raise `Cancelled` if this thread's job was cancelled."""
    token = getattr(_job, "token", None)
    if token is not None and token.cancelled:
        raise Cancelled()


def _kill(proc: subprocess.Popen) -> None:
    """Kill `proc` and its children (LibreOffice is a script that starts the real one)."""
    if proc.poll() is None:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)


@contextlib.contextmanager
def popen(cmd: list[str], **kwargs):
    """`subprocess.Popen` that a cancelled job kills; never outlives the block."""
    check()
    kwargs.setdefault("stdin", subprocess.DEVNULL)
    token = getattr(_job, "token", None)
    # Its own process group, so that _kill gets the children too.
    proc = subprocess.Popen(cmd, start_new_session=True, **kwargs)
    try:
        if token is not None:
            token._watch(proc)
        yield proc
    except BaseException:  # Ctrl+C doesn't reach another process group by itself
        _kill(proc)
        raise
    finally:
        if token is not None:
            token._watch(None)
        proc.wait()
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            if stream is not None:
                with contextlib.suppress(OSError):
                    stream.close()
    check()


def run(cmd: list[str], *, timeout: float | None = None, input: str | None = None,
        **kwargs) -> subprocess.CompletedProcess:
    """`subprocess.run(cmd, capture_output=True, text=True)` that can be cancelled."""
    if input is not None:
        kwargs["stdin"] = subprocess.PIPE
    with popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace",
               **kwargs) as proc:
        out, err = proc.communicate(input, timeout=timeout)
    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)
