"""The open test footage behind `bench/results/video.md`, pinned by checksum so anyone can rerun the matrix.

    uv run python bench/footage.py fetch DIR     # download and verify the clips into DIR
    uv run python bench/footage.py list          # show the sources, checksums and licences

The clips are not stored in this repository. They are the 10-second 720p H.264 "5MB" encodes published by
test-videos.co.uk, which transcodes open films with FFmpeg. The checksums below are of the exact files the results
were measured on; if the site ever serves different bytes, `fetch` refuses them rather than produce numbers for
footage nobody can check.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
import tempfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path

BASE = "https://test-videos.co.uk/vids"
# The site refuses urllib's default User-Agent (HTTP 403), so say who is asking.
USER_AGENT = "invisimark-bench/1 (+https://github.com/Huckcity/invisimark)"


@dataclass(frozen=True)
class Clip:
    name: str  # local file name; the results table uses it as the heading
    url: str
    sha256: str
    size: int
    picture: str
    source: str
    licence: str


CLIPS: tuple[Clip, ...] = (
    Clip(
        "bbb720.mp4",
        f"{BASE}/bigbuckbunny/mp4/h264/720/Big_Buck_Bunny_720_10s_5MB.mp4",
        "bfb0b4b07b8bb61b707a052e62daec31305a13276fcbebc714f2462f31d96210",
        4999379,
        "textured animation",
        "Big Buck Bunny, (c) Blender Foundation, peach.blender.org",
        "CC BY 3.0",
    ),
    Clip(
        "jelly720.mp4",
        f"{BASE}/jellyfish/mp4/h264/720/Jellyfish_720_10s_5MB.mp4",
        "533d39108871a6d1ff19bc49c6f292ba9046d64f24157be1dad321d39525c6de",
        5241877,
        "natural footage",
        "Jellyfish test footage, jell.yfish.us",
        "free to download and use, per the publisher; not redistributed here",
    ),
    Clip(
        "sintel720.mp4",
        f"{BASE}/sintel/mp4/h264/720/Sintel_720_10s_5MB.mp4",
        "52f127a6e77a8544c80ef635f82fc1098615af1a8fc38b2c5c1bd10a740a7ee8",
        5242780,
        "flat shading, dark scenes",
        "Sintel, (c) Blender Foundation, durian.blender.org",
        "CC BY 3.0",
    ),
)


class FootageError(RuntimeError):
    pass


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def fetch_one(clip: Clip, dest: Path, timeout: float = 60.0) -> Path:
    """Download `clip` into `dest` unless a verified copy is already there. Never leaves an unverified file behind."""
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / clip.name
    if target.is_file() and sha256_of(target) == clip.sha256:
        return target
    fd, tmp_name = tempfile.mkstemp(prefix=".part-", dir=dest)
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as out, urllib.request.urlopen(
            urllib.request.Request(clip.url, headers={"User-Agent": USER_AGENT}), timeout=timeout
        ) as resp:
            for block in iter(lambda: resp.read(1 << 20), b""):
                out.write(block)
        got = sha256_of(tmp)
        if got != clip.sha256:
            raise FootageError(
                f"{clip.name}: {clip.url} served {tmp.stat().st_size} bytes with sha256 {got}, expected "
                f"{clip.size} bytes with sha256 {clip.sha256}; refusing to benchmark unverified footage"
            )
        tmp.chmod(0o644)
        tmp.replace(target)
        return target
    finally:
        tmp.unlink(missing_ok=True)


def manifest() -> str:
    lines = ["| clip | picture | source | licence | sha256 |", "|---|---|---|---|---|"]
    for c in CLIPS:
        lines.append(f"| [`{c.name}`]({c.url}) | {c.picture} | {c.source} | {c.licence} | `{c.sha256}` |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch", help="download and verify the clips")
    f.add_argument("dest", type=Path)
    sub.add_parser("list", help="print the manifest as a Markdown table")
    opts = ap.parse_args(argv)
    if opts.cmd == "list":
        print(manifest())
        return 0
    try:
        for clip in CLIPS:
            path = fetch_one(clip, opts.dest)
            print(f"{path}  sha256 {clip.sha256}  ok")
    except (FootageError, OSError) as exc:
        print(f"footage: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
