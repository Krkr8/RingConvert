# SPDX-License-Identifier: GPL-3.0-or-later
from pathlib import Path

import pytest

jobs = pytest.importorskip("ringconvert.jobs")
from ringconvert.core.naming import Result  # noqa: E402


def run_sync(job):
    """Run a Job's work loop without threads or a main loop."""
    return job._run_work()


def test_work_job_collects_results_and_failures(tmp_path):
    good, bad = tmp_path / "a.png", tmp_path / "b.png"

    def work(path: Path, _progress) -> Result:
        if path == bad:
            raise ValueError("broken")
        return Result(outputs=[path.with_name("a Cropped.png")])

    seen = []
    job = jobs.Job([good, bad], "crop", seen.append, None, work)
    job._progress = seen.append  # skip GLib.idle_add
    result, failures = run_sync(job)
    assert [p.name for p in result.outputs] == ["a Cropped.png"]
    assert failures[0][0] == bad and str(failures[0][1]) == "broken"
    assert seen == [0.5, 1.0]


def test_tool_notification_titles(tmp_path):
    job = jobs.Job([tmp_path / "a.png"], "crop", None, None, lambda p, _progress: Result())
    note = jobs.build_notification(job, Result(outputs=[tmp_path / "a Cropped.png"]), [])
    assert note is not None
    assert jobs.TOOL_TITLES["crop"][0] == "Cropped"


def test_notification_when_there_was_nothing_to_do(tmp_path):
    job = jobs.Job([tmp_path / "a.jpg"], "compress", None, None, lambda p, _progress: Result())
    title, body = jobs.summary(job, Result(notes=["a.jpg is already small"]), [])
    assert title == "Nothing to do" and body == "a.jpg is already small"


def test_together_runs_once_for_all_files(tmp_path):
    calls = []
    job = jobs.Job([tmp_path / "a.pdf", tmp_path / "b.pdf"], "join", None, None,
                   lambda paths, _progress: calls.append(paths) or Result(outputs=[tmp_path / "a Joined.pdf"]),
                   together=True)
    result, failures = run_sync(job)
    assert calls == [job.paths] and len(result.outputs) == 1 and not failures


def test_cancel_stops_the_batch_and_says_what_was_finished(tmp_path):
    files = [tmp_path / name for name in ("a.png", "b.png", "c.png")]

    def work(path, _progress):
        if path == files[1]:
            job.cancel()
            jobs.procs.check()
        return Result(outputs=[path.with_suffix(".jpg")])

    done = []
    job = jobs.Job(files, "jpg", lambda _f: None, lambda *args: done.append(args), work)
    job._progress = lambda _f: None
    with jobs.procs.use(job._token):
        result, failures = run_sync(job)
    assert [p.name for p in result.outputs] == ["a.jpg"] and not failures
    assert jobs.summary(job, result, failures) == ("Cancelled", "Finished before that: a.jpg")
    assert jobs.summary(job, Result(), []) == ("Cancelled", "")
