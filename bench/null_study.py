"""False-accusation study: how high do the detector's statistics get when there is nothing to find?

    uv run python bench/null_study.py [VIDEO ...] [--mark VIDEO ...] [--marked MARKED.mp4 ...] [--out FILE]

Every run is traced with a wrong key of its own against 200 names that were never issued, so nothing may be called
marked and nobody may be named:

- each VIDEO, unmarked, through 8 attacks;
- each `--mark` VIDEO, first marked here the way `bench/attacks.py` marks it (its key, its recipient, strength
  calibrated per clip), then through the same attacks;
- each `--marked` file, already marked elsewhere, through the same attacks;
- scikit-image's sample images at 5 sizes, `--key-repeats` wrong keys each (0 skips the images).

A video run's wrong key is fixed by its label (clip and attack) and an image run's by its image, size and repeat, so a
rerun on any machine uses the same keys. The output opens with `#` lines saying what ran where (commit, ffmpeg, clip
checksums, marking strengths), and its summary is computed from the rows as printed, so it can be checked from the
file alone. The largest sync z seen sets how far below it the decision threshold must sit.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2
import numpy as np

from invisimark import calibrate, detect, embed

cv2.setNumThreads(1)
sys.path.insert(0, str(Path(__file__).parent))
from attacks import ATTACKS, KEY as MARK_KEY, RECIPIENT, provenance  # noqa: E402
from footage import sha256_of  # noqa: E402

WRONG_KEY = b"a-key-that-never-touched-these"
# Image run seeds are i*7+j for image i and size j (at most 172), plus KEY_STRIDE per extra key, so repeat 0 keeps
# the keys of the first published runs and every repeat gets a key of its own (two bytes: at most 65 repeats).
KEY_STRIDE = 1000
ATTACK_SET = ["none", "crf34", "360p", "up1080p", "zoom80", "screenrec", "blur2", "grain"]
CANDIDATES = [f"user{i}" for i in range(200)]
IMAGES = ["astronaut", "camera", "coffee", "chelsea", "rocket", "brick", "grass", "gravel", "moon", "page", "text",
          "retina", "immunohistochemistry", "colorwheel", "coins", "clock", "horse", "cell", "checkerboard", "logo",
          "motorcycle_left", "microaneurysms", "lily", "eagle", "hubble_deep_field"]
IMAGE_SIZES = (480, 640, 960, 1280, 1920)

Row = tuple[str, float, bool, float, float]     # label, sync z, called marked, scale, best wrong id z


def video_label(src: str, attack: str) -> str:
    return f"{Path(src).stem}/{attack}"


def video_key(label: str) -> bytes:
    """The wrong key for one video run. It depends on the label only, never on where the file sits, so a rerun on
    another machine (or of a marked copy in a fresh temporary directory) traces with the same key."""
    return WRONG_KEY + label.encode()


def image_jobs(names: list[str], key_repeats: int) -> list[tuple[str, int, int]]:
    jobs = [(n, s, i * 7 + j + KEY_STRIDE * r) for i, n in enumerate(names)
            for j, s in enumerate(IMAGE_SIZES) for r in range(key_repeats)]
    # The same image, size and key give the same numbers, so a repeated key would only count one run twice.
    assert len({seed for _, _, seed in jobs}) == len(jobs), "every image run needs its own wrong key"
    return jobs


def mark_job(args: tuple[str, str]) -> tuple[str, str]:
    """Mark a clip as bench/attacks.py does; returns the marked file and a provenance line."""
    src, work = args
    cal = calibrate.calibrate(src, MARK_KEY)
    out = Path(work) / f"{Path(src).stem}.marked.mp4"
    embed.embed_video(src, out, MARK_KEY, RECIPIENT, rms=cal.rms)
    return str(out), f"{Path(src).name} marked here with bench/attacks.py's key for {RECIPIENT}: {cal.summary()}"


def video_job(args: tuple[str, str, str]) -> Row:
    src, attack, work = args
    label = video_label(src, attack)
    leaked = Path(work) / f"{Path(src).stem}.{attack}.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", src, *ATTACKS[attack], "-an", str(leaked)], check=True)
    rep = detect.detect(leaked, video_key(label), CANDIDATES, sync_min_z=-1.0)
    return label, rep.sync_z, rep.marked, rep.scale, rep.matches[0].z


def image_job(args: tuple[str, int, int]) -> Row | str:
    """One image run, or the image's name when it cannot be loaded here (some need a download)."""
    name, size, key_seed = args
    repeat = key_seed // KEY_STRIDE
    label = f"{name}@{size}" + (f"/k{repeat + 1}" if repeat else "")   # one label per run, so none is counted twice
    from skimage import data

    try:
        img = getattr(data, name)()
    except Exception:
        return name
    img = np.asarray(img)
    if img.dtype == bool:
        img = img.astype(np.uint8) * 255
    elif img.dtype != np.uint8:
        lo, hi = float(img.min()), float(img.max())
        img = ((img - lo) / max(hi - lo, 1e-9) * 255).astype(np.uint8)
    if img.ndim == 2:
        img = np.stack([img] * 3, -1)
    img = img[..., :3]
    if img.ndim != 3 or min(img.shape[:2]) < 16:
        return name
    img = cv2.resize(img, None, fx=size / max(img.shape[:2]), fy=size / max(img.shape[:2]))
    gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY).astype(np.float32)
    key = WRONG_KEY + key_seed.to_bytes(2, "little")    # a different key each time: tiles are random, so detectability is too
    rep = detect.detect_frames([gray], key, CANDIDATES, sync_min_z=-1.0)
    return label, rep.sync_z, rep.marked, rep.scale, rep.matches[0].z


def format_row(row: Row) -> str:
    return f"{row[0]:34s} sync z {row[1]:5.2f}  best id z {row[4]:5.2f}  scale {row[3]:.3f}"


def summary(rows: list[Row]) -> list[str]:
    """The two summary lines, from the numbers as printed (two decimals), so anyone can recompute them from the file."""
    z = np.array([float(f"{r[1]:.2f}") for r in rows])
    ids = np.array([float(f"{r[4]:.2f}") for r in rows])
    id_thr = detect.id_threshold(len(CANDIDATES))
    return [
        f"{len(z)} runs. sync z: max {z.max():.2f}, mean {z.mean():.2f}, std {z.std():.2f}; "
        f"above {detect.SYNC_SURE}: {int((z >= detect.SYNC_SURE).sum())}",
        f"best id z of {len(CANDIDATES)} wrong candidates: max {ids.max():.2f}, mean {ids.mean():.2f}, "
        f"std {ids.std():.2f}; above {id_thr:.2f}: {int((ids >= id_thr).sum())}",
    ]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("videos", nargs="*", help="unmarked videos")
    ap.add_argument("--mark", nargs="*", default=[], help="videos to mark here, then trace with wrong keys")
    ap.add_argument("--marked", nargs="*", default=[], help="videos already marked elsewhere")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--key-repeats", type=int, default=2, help="wrong keys tried per image and size; 0 skips images")
    ap.add_argument("--out", default="", help="also write the whole report to this file")
    opts = ap.parse_args(argv)
    if not 0 <= opts.key_repeats <= 65:
        ap.error("--key-repeats must be between 0 and 65")
    work = tempfile.mkdtemp(prefix="invisimark-null-")
    lines: list[str] = []

    def say(line: str) -> None:
        lines.append(line)
        print(line, flush=True)

    with ProcessPoolExecutor(opts.workers) as pool:
        marked = list(pool.map(mark_job, [(v, work) for v in opts.mark]))
        sources = [*opts.videos, *(m for m, _ in marked), *opts.marked]
        jobs = [(v, a, work) for v in sources for a in ATTACK_SET]
        labels = [video_label(v, a) for v, a, _ in jobs]
        if len(set(labels)) != len(labels):
            ap.error("two videos share a file name, so their runs would share labels and keys")
        detail = (f"{opts.workers} workers; {len(CANDIDATES)} names never issued; "
                  f"{opts.key_repeats} wrong key{'s' if opts.key_repeats != 1 else ''} per image and size")
        for line in provenance("bench/null_study.py", detail):
            say(f"# {line}")
        for v in dict.fromkeys([*opts.videos, *opts.mark, *opts.marked]):     # a clip both unmarked and marked: once
            say(f"# {Path(v).name} sha256 `{sha256_of(Path(v))}`")
        for _, note in marked:
            say(f"# {note}")
        say("# Each run has a wrong key of its own: a video run's is fixed by its label (clip/attack), an image run's"
            " by image, size and repeat (/k2 is the second key).")
        say("# Summary: computed from the rows below as printed (two decimals).")
        rows: list[Row] = []
        for row in pool.map(video_job, jobs):
            rows.append(row)
            say(format_row(row))
        unloadable: list[str] = []
        for res in pool.map(image_job, image_jobs(IMAGES, opts.key_repeats)):
            if isinstance(res, str):
                unloadable += [res] if res not in unloadable else []
                continue
            rows.append(res)
            say(format_row(res))
    if not rows:
        ap.error("nothing ran: give videos, or keep the images with --key-repeats 1 or more")
    say("")
    if unloadable:
        say(f"Not run, as this machine could not load them: {', '.join(unloadable)}.")
    for line in summary(rows):
        say(line)
    if opts.out:
        Path(opts.out).write_text("\n".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
