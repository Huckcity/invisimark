"""Missing or cut-down ffmpeg builds must fail in words, not with a traceback from deep inside calibration."""

from __future__ import annotations

import os
import shutil
import stat
from pathlib import Path

import pytest

from invisimark import cli, media

# What `ffmpeg -encoders` lists on a build without libx264 (Fedora's default ffmpeg-free): other H.264 encoders only.
NO_X264 = """Encoders:
 V..... = Video
 ------
 V....D libopenh264          OpenH264 H.264 / AVC / MPEG-4 AVC / MPEG-4 part 10 (codec h264)
 V....D h264_vaapi           H.264/AVC (VAAPI) (codec h264)
 V....D libx264rgb_missing   not the real encoder, and not a prefix match either
"""


def _fake_bin(tmp_path: Path, encoders: str) -> Path:
    """A PATH directory whose ffmpeg lists `encoders` and whose ffprobe exists, both doing nothing else."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "encoders.txt").write_text(encoders)
    cat = shutil.which("cat")  # absolute, because some tests leave only this directory on PATH
    for name, body in (("ffmpeg", f'{cat} "{bin_dir}/encoders.txt"'), ("ffprobe", "exit 1")):
        tool = bin_dir / name
        tool.write_text(f"#!/bin/sh\n{body}\n")
        tool.chmod(tool.stat().st_mode | stat.S_IXUSR)
    return bin_dir


def test_ffmpeg_without_libx264_is_named(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(_fake_bin(tmp_path, NO_X264)))
    with pytest.raises(media.MediaError, match=r"has no libx264 \(H\.264\) encoder.*Images do not need it"):
        media.require_h264_encoder()


def test_ffmpeg_with_libx264_passes(tmp_path, monkeypatch):
    listing = NO_X264 + " V....D libx264              libx264 H.264 / AVC / MPEG-4 AVC (codec h264)\n"
    monkeypatch.setenv("PATH", str(_fake_bin(tmp_path, listing)))
    media.require_h264_encoder()


@pytest.mark.parametrize("missing", ["ffmpeg", "ffprobe"])
def test_missing_tool_is_named(tmp_path, monkeypatch, missing):
    bin_dir = _fake_bin(tmp_path, NO_X264)
    (bin_dir / missing).unlink()
    monkeypatch.setenv("PATH", str(bin_dir))
    with pytest.raises(media.MediaError, match=f"{missing} is not on PATH"):
        media.require_h264_encoder()


def test_missing_ffprobe_while_probing_is_a_media_error(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))  # nothing on PATH at all
    with pytest.raises(media.MediaError, match="ffprobe is not on PATH"):
        media.probe(tmp_path / "x.mp4")


def test_cli_issue_says_what_is_wrong(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("INVISIMARK_HOME", str(tmp_path / "home"))
    assert cli.main(["keygen"]) == 0
    master = tmp_path / "master.mp4"
    master.write_bytes(b"not decoded: the check runs before ffmpeg is asked to read anything")
    monkeypatch.setenv("PATH", str(_fake_bin(tmp_path, NO_X264)) + os.pathsep + os.environ.get("PATH", ""))
    capsys.readouterr()
    assert cli.main(["issue", str(master), "--to", "alice"]) == 1
    err = capsys.readouterr().err
    assert err.startswith("error: the ffmpeg at ") and "no libx264" in err
    assert "Traceback" not in err
