# SPDX-License-Identifier: GPL-3.0-or-later
import json
import subprocess
import threading

import pytest

from conftest import ffmpeg_gen
from ringconvert.core import convert, media, metadata
from ringconvert.core.compress import compress
from ringconvert.core.detect import detect

pytestmark = pytest.mark.slow


def streams(path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams",
                          "-show_format", str(path)], capture_output=True, text=True, check=True).stdout
    info = json.loads(out)
    return {
        "video": [s["codec_name"] for s in info["streams"] if s["codec_type"] == "video"],
        "audio": [s["codec_name"] for s in info["streams"] if s["codec_type"] == "audio"],
        "subs": [s["codec_name"] for s in info["streams"] if s["codec_type"] == "subtitle"],
        "data": [s for s in info["streams"] if s["codec_type"] == "data"],
        "size": next(((s["width"], s["height"]) for s in info["streams"] if s["codec_type"] == "video"), None),
        "tags": info["format"].get("tags", {}),
        "duration": float(info["format"].get("duration", 0)),
    }


@pytest.mark.parametrize("target, video, audio", [
    ("mkv", ["h264"], ["aac"]),      # stream copy
    ("mov", ["h264"], ["aac"]),      # stream copy
    ("webm", ["vp9"], ["opus"]),     # re-encode
    ("gif", ["gif"], []),
    ("mp3", [], ["mp3"]),
    ("m4a", [], ["aac"]),
    ("wav", [], ["pcm_s16le"]),
])
def test_video(mp4_file, target, video, audio):
    seen = []
    [out] = convert(mp4_file, target, progress=seen.append).outputs
    assert out.name == f"Clip.{target}"
    info = streams(out)
    assert info["video"] == video and info["audio"] == audio
    assert seen and seen[-1] == 1.0


@pytest.mark.parametrize("target, codec", [
    ("mp3", "mp3"), ("m4a", "aac"), ("ogg", "vorbis"), ("flac", "flac"),
])
def test_audio(wav_file, target, codec):
    [out] = convert(wav_file, target).outputs
    info = streams(out)
    assert info["audio"] == [codec]
    assert abs(info["duration"] - 2.0) < 0.2


def test_compress_video(mp4_file):
    [out] = compress(detect(mp4_file)).outputs
    assert out.name == "Clip Compressed.mp4"
    info = streams(out)
    assert info["video"] == ["h264"] and info["audio"] == ["aac"]


def test_compress_audio(wav_file):
    mp3 = ffmpeg_gen(wav_file.with_suffix(".mp3"), "-i", str(wav_file), "-c:a", "libmp3lame", "-b:a", "320k")
    [out] = compress(detect(mp3)).outputs
    assert out.name == "Tone Compressed.mp3"


def test_wav_has_no_compress(wav_file):
    from ringconvert.core.detect import tools

    assert "compress" not in tools(detect(wav_file))


def test_metadata_strip(mp4_file):
    info = detect(mp4_file)
    assert streams(mp4_file)["tags"].get("title") == "Test Clip"
    [out] = metadata.strip(info).outputs
    assert out.name == "Clip Clean.mp4"
    assert "title" not in streams(out)["tags"]
    assert any("Test Clip" in value for _, _, value in metadata.read(info))


@pytest.mark.parametrize("target", ["mp4", "mov"])
def test_odd_sized_video(tmp_path, target):
    src = ffmpeg_gen(tmp_path / "Screen.webm", "-f", "lavfi", "-i", "testsrc=s=321x241:d=1:r=10",
                     "-c:v", "libvpx-vp9", "-pix_fmt", "yuv420p")
    [out] = convert(src, target).outputs
    assert streams(out)["size"] == (320, 240)


def _with_subtitles(mp4, dst, codec):
    srt = dst.with_suffix(".srt")
    srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nHello there\n")
    return ffmpeg_gen(dst, "-i", str(mp4), "-i", str(srt), "-map", "0", "-map", "1", "-c", "copy", "-c:s", codec)


@pytest.mark.parametrize("source, codec, target, expected", [
    ("Film.mp4", "mov_text", "mkv", "subrip"),
    ("Film.mkv", "srt", "mp4", "mov_text"),
    ("Film.mkv", "srt", "mov", "mov_text"),
    ("Film.mkv", "srt", "webm", "webvtt"),
    ("Film.mkv", "ass", "mkv", "ass"),
])
def test_subtitles_are_kept(mp4_file, tmp_path, source, codec, target, expected):
    src = _with_subtitles(mp4_file, tmp_path / source, codec)
    if src.suffix == f".{target}":
        src = src.rename(tmp_path / "Film.input")  # same container: exercise the copy path directly
        args, _notes = media.build_args(src, media.probe(src), target)
        out = tmp_path / f"Out.{target}"
        media.run_ffmpeg(args, out, 0, None)
    else:
        [out] = convert(src, target).outputs
    assert streams(out)["subs"] == [expected]


def test_picture_subtitles_are_left_out_with_a_note(mp4_file):
    info = media.probe(mp4_file)
    info["streams"].append({"codec_type": "subtitle", "codec_name": "hdmv_pgs_subtitle"})
    args, notes = media.build_args(mp4_file, info, "mov")
    assert not any(a.startswith("0:s") for a in args)
    assert any("ubtitle" in n for n in notes)


def test_compress_keeps_subtitles(mp4_file, tmp_path):
    src = _with_subtitles(mp4_file, tmp_path / "Film.mkv", "srt")
    out = tmp_path / "Small.mkv"
    media.compress(src, out)
    assert streams(out)["subs"] == ["subrip"]


def test_strip_video_with_a_timecode_track(tmp_path):
    src = ffmpeg_gen(tmp_path / "Camera.mp4", "-f", "lavfi", "-i", "testsrc=s=320x240:d=1:r=10",
                     "-timecode", "01:00:00:00", "-metadata", "title=Holiday", *media.h264_args(28))
    assert streams(src)["data"]
    [out] = metadata.strip(detect(src)).outputs
    info = streams(out)
    assert info["video"] == ["h264"] and not info["data"] and "title" not in info["tags"]


def test_many_ffmpeg_errors_end_in_an_error_not_a_hang(tmp_path, monkeypatch):
    fake = tmp_path / "ffmpeg"
    fake.write_text("#!/bin/sh\nhead -c 300000 /dev/zero | tr '\\0' x >&2\necho 'the last line' >&2\n"
                    "echo progress=end\nexit 1\n")
    fake.chmod(0o755)
    monkeypatch.setattr(media.backends, "require_program", lambda _name: str(fake))
    caught = []

    def run():
        try:
            media.run_ffmpeg([], tmp_path / "out.mp4", 1, None)
        except media.RingConvertError as exc:
            caught.append(str(exc))

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(10)
    assert not thread.is_alive(), "hung on ffmpeg's error output"
    assert "the last line" in caught[0]
