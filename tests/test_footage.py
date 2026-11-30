"""bench/footage.py must only ever hand the benchmark the exact bytes its results were measured on."""

from __future__ import annotations

import hashlib
import sys
from dataclasses import replace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bench"))
import footage  # noqa: E402


def _clip(src: Path, sha: str) -> footage.Clip:
    return replace(footage.CLIPS[0], name="clip.mp4", url=src.as_uri(), sha256=sha, size=src.stat().st_size)


def test_verified_download_lands(tmp_path: Path) -> None:
    src = tmp_path / "src.bin"
    src.write_bytes(b"footage")
    got = footage.fetch_one(_clip(src, hashlib.sha256(b"footage").hexdigest()), tmp_path / "dest")
    assert got.read_bytes() == b"footage"
    assert [p.name for p in (tmp_path / "dest").iterdir()] == ["clip.mp4"]


def test_wrong_bytes_are_refused_and_nothing_is_left_behind(tmp_path: Path) -> None:
    src = tmp_path / "src.bin"
    src.write_bytes(b"tampered")
    with pytest.raises(footage.FootageError, match="refusing"):
        footage.fetch_one(_clip(src, hashlib.sha256(b"footage").hexdigest()), tmp_path / "dest")
    assert list((tmp_path / "dest").iterdir()) == []


def test_a_verified_local_copy_is_not_downloaded_again(tmp_path: Path) -> None:
    dest = tmp_path / "dest"
    dest.mkdir()
    (dest / "clip.mp4").write_bytes(b"footage")
    missing = tmp_path / "gone.bin"
    missing.write_bytes(b"")
    clip = replace(_clip(missing, hashlib.sha256(b"footage").hexdigest()), url=(tmp_path / "nope").as_uri())
    assert footage.fetch_one(clip, dest).read_bytes() == b"footage"


def test_every_pinned_clip_has_a_full_checksum() -> None:
    assert len({c.name for c in footage.CLIPS}) == len(footage.CLIPS)
    for c in footage.CLIPS:
        assert len(c.sha256) == 64 and int(c.sha256, 16) >= 0
        assert c.url.startswith("https://")
