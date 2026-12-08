#!/usr/bin/env python3
"""Generate the README's benchmark numbers from the results files in bench/results/.

The README promises "measured, not claimed". This keeps that promise mechanical: every number
in the benchmark sections of README.md sits between a pair of markers such as

    <!-- numbers:video -->
    ...
    <!-- /numbers:video -->

and the text between them is rebuilt from the matching results file. Edit the results (by
rerunning the benchmark), never the numbers.

    python bench/readme_numbers.py check   # exit 1 and print a diff if README.md is out of date
    python bench/readme_numbers.py write   # rewrite the marked blocks in README.md

Descriptions that a results file cannot carry (what a clip looks like, how attacks are grouped
in a table) live in the tables below. If a results file gains a clip or an attack that they do
not cover, generation fails, so nothing new is published without a description.

Standard library only.
"""
from __future__ import annotations

import argparse
import difflib
import re
import sys
import textwrap
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WIDTH = 120  # line width of the README's leak-tracing sections

# What each benchmark picture looks like (the results files only know file names).
PICTURES = {
    "bbb": "textured animation",
    "jelly": "natural footage",
    "sintel": "flat shading, dark scenes",
}
IMAGE_SOURCES = {
    "bbb": "still from `bbb`",
    "jelly": "still from `jelly`",
    "sintel": "still from `sintel`",
    "coffee": "stock photo",
    "astronaut": "stock photo",
}

# How the AI-marking table groups attacks. Every attack in ai.md must be in exactly one group,
# and every attack in a group must have the same result; otherwise generation fails and the
# grouping has to be changed by hand, so differing results are never merged into one row.
AI_GROUPS: list[tuple[str, tuple[str, ...]]] = [
    (
        "untouched, JPEG down to quality 30, WebP, half size, 1.5x, chat-app recompression, screenshot, contrast, "
        "blur, grain, mirror, 90-degree turn, blurred region, crops to 80% and 60%, half size plus crop",
        ("none", "jpeg90", "jpeg70", "jpeg50", "jpeg30", "webp70", "half", "half_jpeg60", "up1.5", "chat_app",
         "screenshot", "contrast", "blur1.5", "grain", "hflip", "rot90", "local_blur", "crop80", "crop60",
         "half_crop"),
    ),
    (
        "tilts of 1, 3, 5 and 10 degrees; one axis stretched to 4:3 or 16:9",
        ("rot1", "rot3", "rot5", "rot10", "aspect_4_3", "aspect_16_9"),
    ),
    ("stacked worst case", ("worst",)),
    (
        "tilt of 25 degrees; tilt plus half size; both axes scaled differently",
        ("rot25", "rot5_half", "aspect_both_axes"),
    ),
]


# How the adversarial table groups attacks from ai-adversarial.md. Each row lists its attacks, how their
# "still detected" results are shown when there are several ("same": they must agree; "range": lowest and
# highest; "list": each in order), which attack's PSNR goes in the label, and which attack supplies the
# private-tile column. Every attack must be in exactly one row, and every private-tile result must be shown.
@dataclass(frozen=True)
class AdvRow:
    label: str
    attacks: tuple[str, ...]
    show: str = "same"  # same | range | list
    psnr_from: str | None = None
    private_from: str | None = None
    private_note: str = ""
    bold: bool = False  # the rows that defeat the mark or forge it
    forged: bool = False  # a detection here is a false "marked", not a success


ADV_ROWS: list[AdvRow] = [
    AdvRow(
        "subtract the published tile",
        ("subtract x1", "subtract public tile from a file with a private tile"),
        psnr_from="subtract x1",
        private_from="subtract public tile from a file with a private tile",
        private_note="when the file has one",
        bold=True,
    ),
    AdvRow(
        "subtract it at half, 1.5 times or twice its strength",
        ("subtract x0.5", "subtract x1.5", "subtract x2"),
        show="list",
    ),
    AdvRow(
        "lift the pattern from the file and subtract it, no key needed",
        ("lift the whole pattern from one file and subtract it",),
        psnr_from="lift the whole pattern from one file and subtract it",
        private_from="lift the whole pattern from one file and subtract it",
    ),
    AdvRow(
        "copy the pattern onto another image",
        ("copy public mark onto another image", "copy mark and private tile onto another image"),
        private_from="copy mark and private tile onto another image",
        bold=True,
        forged=True,
    ),
    AdvRow(
        "heavy denoising and resampling, as a stand-in for regeneration",
        ("regenerate nlmeans", "regenerate bilateral", "regenerate median5", "regenerate quarter_and_back",
         "regenerate blur3_sharpen", "regenerate noise12_median3"),
        show="range",
    ),
]
INVISIBLE_DB = 50.0  # a label calls a change "effectively invisible" only at or above this PSNR


class ResultsError(ValueError):
    """A results file is missing something the README needs, or has something it cannot describe."""


# --- parsing -------------------------------------------------------------------------------------


@dataclass
class Subject:
    """One clip or image in a leak-tracing results file."""

    name: str
    strength: str
    weak: bool
    rows: dict[str, bool] = field(default_factory=dict)  # attack -> named
    marked_psnr: str = ""
    plain_psnr: str = ""
    size: str = ""

    @property
    def misses(self) -> list[str]:
        return [a for a, named in self.rows.items() if not named]


def _table_rows(line: str) -> list[str] | None:
    if not line.startswith("|"):
        return None
    cells = [c.strip() for c in line.strip().strip("|").split("|")]
    if not cells or cells[0] in ("attack", "change") or set(cells[0]) <= {"-"}:
        return None
    return cells


def _short(stem: str) -> str:
    return re.sub(r"720$", "", stem)


def _auto(line: str) -> tuple[str, bool]:
    m = re.match(r"auto: strength ([0-9.]+) \((robust|WEAK)", line)
    if not m:
        raise ResultsError(f"cannot read the strength line: {line!r}")
    return m.group(1), m.group(2) == "WEAK"


def _provenance(text: str) -> dict[str, str]:
    """Date, short commit and ffmpeg version from a results file's provenance lines (whichever are there)."""
    prov: dict[str, str] = {}
    m = re.search(r"at (\S+)Z, commit `([0-9a-f]{7,40})`", text)
    if m:
        prov["date"], prov["commit"] = m.group(1)[:10], m.group(2)[:7]
    m = re.search(r"^ffmpeg version (\S+?);", text, re.M)
    if m:
        prov["ffmpeg"] = re.sub(r"-.*", "", m.group(1))
    return prov


def parse_video(text: str) -> tuple[dict[str, str], list[Subject]]:
    prov = _provenance(text)
    subjects: list[Subject] = []
    for line in text.splitlines():
        if m := re.match(r"### (\S+)\.\w+ ", line):
            subjects.append(Subject(_short(m.group(1)), "", False))
        elif line.startswith("auto:") and subjects:
            s = subjects[-1]
            s.strength, s.weak = _auto(line)
            pm = re.search(r"marked PSNR ([0-9.]+) dB.*re-encode PSNR ([0-9.]+) dB", line)
            if not pm:
                raise ResultsError(f"{s.name}: cannot read the PSNR figures")
            s.marked_psnr, s.plain_psnr = pm.groups()
        elif (cells := _table_rows(line)) and subjects:
            subjects[-1].rows[cells[0]] = cells[-1] == "**YES**"
    return prov, subjects


def parse_images(text: str) -> list[Subject]:
    subjects: list[Subject] = []
    for line in text.splitlines():
        if m := re.match(r"### (\S+)\.\w+ (\d+x\d+) \(RMS [0-9.]+, PSNR ([0-9.]+) dB\)", line):
            subjects.append(Subject(_short(m.group(1)), "", False, size=m.group(2), marked_psnr=m.group(3)))
        elif line.startswith("auto:") and subjects:
            subjects[-1].strength, subjects[-1].weak = _auto(line)
        elif (cells := _table_rows(line)) and subjects:
            # attack | marked | sync z | scale | accused | z | runner-up | named | time
            subjects[-1].rows[cells[0]] = cells[7] == "**YES**"
    return subjects


def _need(pattern: str, text: str, what: str) -> re.Match[str]:
    m = re.search(pattern, text, re.M)
    if not m:
        raise ResultsError(f"cannot find {what}")
    return m


# --- rendering -----------------------------------------------------------------------------------


def _attack_count(subjects: list[Subject], what: str) -> int:
    if not subjects:
        raise ResultsError(f"no {what} found")
    counts = {len(s.rows) for s in subjects}
    if len(counts) != 1:
        raise ResultsError(f"{what} were run against different numbers of attacks: {sorted(counts)}")
    return counts.pop()


def _lookup(table: dict[str, str], name: str, where: str) -> str:
    if name not in table:
        raise ResultsError(f"{name!r} has no description; add it to {where} in bench/readme_numbers.py")
    return table[name]


def _named(s: Subject, n: int) -> str:
    got = n - len(s.misses)
    out = f"{got} / {n}" if s.weak else f"**{got} / {n}**"
    if s.weak:
        out += ", flagged **weak**"
    if s.misses:
        out += (";" if s.weak else ",") + " misses " + ", ".join(f"`{a}`" for a in s.misses)
    return out


def render_video(text: str) -> str:
    prov, subjects = parse_video(text)
    n = _attack_count(subjects, "video clips")
    lines = [
        f"**Video** (720p, 10 s clips, {n} attacks each; `bench/results/video.md`"
        + (f", commit `{prov['commit']}`, ffmpeg {prov['ffmpeg']}, {prov['date']}" if len(prov) == 3 else "")
        + ")",
        "",
        "| clip | picture | strength | PSNR vs original | named |",
        "|---|---|---|---|---|",
    ]
    for s in subjects:
        strength = f"{s.strength} (ceiling)" if s.weak else f"{s.strength} (auto)"
        lines.append(
            f"| `{s.name}` | {_lookup(PICTURES, s.name, 'PICTURES')} | {strength} "
            f"| {s.marked_psnr} dB (plain re-encode: {s.plain_psnr}) | {_named(s, n)} |"
        )
    return "\n".join(lines)


def render_images(text: str) -> str:
    subjects = parse_images(text)
    n = _attack_count(subjects, "images")
    lines = [
        f"**Images** ({n} attacks each; `bench/results/images.md`)",
        "",
        "| image | source | size | strength | PSNR vs original | named |",
        "|---|---|---|---|---|---|",
    ]
    for s in subjects:
        strength = f"{s.strength} (ceiling)" if s.weak else f"{s.strength} (auto)"
        lines.append(
            f"| `{s.name}` | {_lookup(IMAGE_SOURCES, s.name, 'IMAGE_SOURCES')} | {s.size} | {strength} "
            f"| {s.marked_psnr} dB | {_named(s, n)} |"
        )
    return "\n".join(lines)


def _check_null_summary(what: str, values: list[float], summary: dict[str, str]) -> None:
    """The summary line must be what its rows say (null_study.py computes it from the rows as printed)."""
    mean = sum(values) / len(values)
    std = (sum((v - mean) ** 2 for v in values) / len(values)) ** 0.5
    above = sum(v >= float(summary["thr"]) for v in values)
    for name, got, want in (("max", max(values), float(summary["max"])), ("mean", mean, float(summary["mean"])),
                            ("std", std, float(summary["std"]))):
        if abs(got - want) > 0.0051:  # printed to two decimals
            raise ResultsError(f"null_study.txt's {what} summary says {name} {want:.2f}, but its rows give {got:.2f}")
    if above != int(summary["above"]):
        raise ResultsError(f"null_study.txt's {what} summary says {summary['above']} runs reached {summary['thr']}, "
                           f"but {above} of its rows did")


def render_null_study(text: str) -> str:
    sync_line = _need(
        r"^(?P<runs>\d+) runs\. sync z: max (?P<max>[0-9.]+), mean (?P<mean>[0-9.]+), std (?P<std>[0-9.]+); "
        r"above (?P<thr>[0-9.]+): (?P<above>\d+)$",
        text, "the sync summary line in null_study.txt",
    ).groupdict()
    id_line = _need(
        r"^best id z of (?P<wrong>\d+) wrong candidates: max (?P<max>[0-9.]+), mean (?P<mean>-?[0-9.]+), "
        r"std (?P<std>[0-9.]+); above (?P<thr>[0-9.]+): (?P<above>\d+)$",
        text, "the identity summary line in null_study.txt",
    ).groupdict()
    runs, smean, sstd, smax, sthr, sabove = (sync_line[k] for k in ("runs", "mean", "std", "max", "thr", "above"))
    wrong, imax, ithr, iabove = (id_line[k] for k in ("wrong", "max", "thr", "above"))
    # Each run is one row: a label, then its numbers. Rows the study skipped (an image it could not load) are all zero
    # and are not runs, as in null_study.py. A label measured twice means a repeat reused its key, which counts one
    # run twice and makes the evidence look stronger than it is (it did until 8 Dec 2026).
    measured = [m for m in re.finditer(
        r"^(?P<label>\S+)\s+sync z\s+(?P<sync>-?[0-9.]+)\s+best id z\s+(?P<id>-?[0-9.]+)\s+scale", text, re.M)
        if float(m["sync"]) != 0 or float(m["id"]) != 0]
    labels = [m["label"] for m in measured]
    if dupes := sorted({label for label in labels if labels.count(label) > 1}):
        raise ResultsError(f"null_study.txt measures {', '.join(dupes[:3])} more than once under one label; each run"
                           " needs its own key and label, or the run count overstates the evidence")
    if len(measured) != int(runs):
        raise ResultsError(f"null_study.txt lists {len(measured)} measured runs, but its summary says {runs}")
    _check_null_summary("sync", [float(m["sync"]) for m in measured], sync_line)
    _check_null_summary("identity", [float(m["id"]) for m in measured], id_line)
    sabove_n, iabove_n = int(sabove), int(iabove)
    sync_end = "nothing got there" if sabove_n == 0 else f"{sabove_n} of {runs} runs got there"
    verdict = (
        "Nobody was named, and nothing was called marked."
        if sabove_n == 0 and iabove_n == 0
        else f"{iabove_n} of {runs} runs named a wrong recipient and {sabove_n} were called marked."
    )
    return textwrap.fill(
        f"**False accusations** (`bench/results/null_study.txt`): {runs} runs on unmarked images and videos, and on "
        "marked videos traced with a wrong key, a different wrong key for each run. The sync statistic had a mean of "
        f"{float(smean):.1f}, a standard deviation of {float(sstd):.1f} and a maximum of {float(smax):.1f}; it needs "
        f"{float(sthr):g} to count as a mark on its own, and {sync_end}. The best of {wrong} wrong names scored "
        f"{float(imax):.1f} at most against a threshold of {float(ithr):.1f}. {verdict}",
        width=WIDTH, break_on_hyphens=False,
    )


def render_ai_table(text: str) -> str:
    strength = _need(r"Strength RMS (\d+(?:\.\d+)?)", text, "the strength in ai.md").group(1)
    side = _need(r"Longest side (\d+) px", text, "the image size in ai.md").group(1)
    count, psnr = _need(
        r"^(\d+) images\. PSNR against the unmarked image: mean ([0-9.]+) dB", text, "the PSNR line in ai.md"
    ).groups()
    results: dict[str, int] = {}
    total = int(count)
    for line in text.splitlines():
        if (cells := _table_rows(line)) and (m := re.fullmatch(r"(\d+) / (\d+)", cells[1])):
            if int(m.group(2)) != total:
                raise ResultsError(f"ai.md: {cells[0]} ran on {m.group(2)} images, not {total}")
            results[cells[0]] = int(m.group(1))
    grouped = [a for _, attacks in AI_GROUPS for a in attacks]
    if dupes := sorted({a for a in grouped if grouped.count(a) > 1}):
        raise ResultsError(f"attacks in more than one AI_GROUPS row: {dupes}")
    if missing := sorted(set(results) - set(grouped)):
        raise ResultsError(f"ai.md has attacks no AI_GROUPS row describes: {missing}")
    if gone := sorted(set(grouped) - set(results)):
        raise ResultsError(f"AI_GROUPS names attacks that ai.md does not have: {gone}")
    lines = [
        f"Measured at the default strength of {strength} (`bench/results/ai.md`, PSNR about {round(float(psnr))} dB), "
        f"on {total} photographs at {side} px:",
        "",
        "| change | detected |",
        "|---|---|",
    ]
    for label, attacks in AI_GROUPS:
        found = {results[a] for a in attacks}
        if len(found) != 1:
            detail = ", ".join(f"{a} {results[a]}" for a in attacks)
            raise ResultsError(f"the AI_GROUPS row {label!r} mixes different results ({detail}); split it")
        got = found.pop()
        cell = f"{got} / {total}"
        if got in (0, total):
            cell = f"**{cell}**"
        if len(attacks) > 1:
            cell += " each"
        lines.append(f"| {f'**{label}**' if got == 0 else label} | {cell} |")
    return "\n".join(lines)

def _counts(values: list[int], total: int, show: str, what: str) -> str:
    if show == "same":
        if len(set(values)) != 1:
            raise ResultsError(f"the ADV_ROWS row {what!r} mixes different results {values}; split it or show a range")
        return f"{values[0]} / {total}"
    if show == "range":
        lo, hi = min(values), max(values)
        if lo == hi:
            return f"{lo} / {total}"
        return f"{lo} or {hi} / {total}" if hi - lo == 1 else f"{lo} to {hi} / {total}"
    if show == "list":
        cells = [f"{v} / {total}" for v in values]
        return cells[0] if len(cells) == 1 else ", ".join(cells[:-1]) + " and " + cells[-1]
    raise ResultsError(f"unknown show mode {show!r}")


def render_ai_adversarial(text: str) -> str:
    if "No generative model was run" not in text:
        raise ResultsError("ai-adversarial.md no longer says no generative model was run; the README prose says so")
    rows: dict[str, tuple[int, int, float, str]] = {}  # attack -> (detected, total, psnr, private cell)
    for line in text.splitlines():
        if (cells := _table_rows(line)) and (m := re.fullmatch(r"(\d+) / (\d+)", cells[1])):
            pm = re.fullmatch(r"([0-9.]+) dB", cells[2])
            if not pm or len(cells) != 4:
                raise ResultsError(f"ai-adversarial.md: cannot read the row for {cells[0]!r}")
            rows[cells[0]] = (int(m.group(1)), int(m.group(2)), float(pm.group(1)), cells[3])
    if not rows:
        raise ResultsError("no attacks found in ai-adversarial.md")
    totals = {t for _, t, _, _ in rows.values()}
    if len(totals) != 1:
        raise ResultsError(f"ai-adversarial.md attacks ran on different numbers of images: {sorted(totals)}")
    total = totals.pop()
    grouped = [a for r in ADV_ROWS for a in r.attacks]
    if dupes := sorted({a for a in grouped if grouped.count(a) > 1}):
        raise ResultsError(f"attacks in more than one ADV_ROWS row: {dupes}")
    if missing := sorted(set(rows) - set(grouped)):
        raise ResultsError(f"ai-adversarial.md has attacks no ADV_ROWS row describes: {missing}")
    if gone := sorted(set(grouped) - set(rows)):
        raise ResultsError(f"ADV_ROWS names attacks that ai-adversarial.md does not have: {gone}")
    shown_private = {r.private_from for r in ADV_ROWS if r.private_from}
    if hidden := sorted(a for a, (_, _, _, p) in rows.items() if p != "-" and a not in shown_private):
        raise ResultsError(f"private-tile results no ADV_ROWS row shows: {hidden}")
    lines = [
        f"**Against someone trying to defeat it** (`bench/results/ai-adversarial.md`, {total} images):",
        "",
        "| attack | public mark still detected | private tile still verifies |",
        "|---|---|---|",
    ]
    for r in ADV_ROWS:
        if r.psnr_from and r.psnr_from not in r.attacks or r.private_from and r.private_from not in r.attacks:
            raise ResultsError(f"the ADV_ROWS row {r.label!r} takes a figure from an attack it does not list")
        label = f"**{r.label}**" if r.bold else r.label
        if r.psnr_from:
            psnr = rows[r.psnr_from][2]
            label += f" ({psnr:.1f} dB{', effectively invisible' if psnr >= INVISIBLE_DB else ''})"
        public = _counts([rows[a][0] for a in r.attacks], total, r.show, r.label)
        if r.forged and public != f"0 / {total}":
            public += ': a false "marked"'
        if r.bold:
            public = f"**{public}**"
        if r.private_from:
            private = rows[r.private_from][3]
            if not re.fullmatch(r"\d+ / \d+", private):
                raise ResultsError(f"ai-adversarial.md: {r.private_from!r} has no private-tile result")
            if r.forged and not private.startswith("0 "):
                private = f'**{private}: a false "verified"**'
            elif r.private_note:
                private += f", {r.private_note}"
        else:
            private = "not measured"
        lines.append(f"| {label} | {public} | {private} |")
    return "\n".join(lines)



def render_ai_null(text: str) -> str:
    variants, sources = _need(r"^(\d+) unmarked image variants, (\d+) source images", text, "the corpus line").groups()
    fp = int(_need(r"^False positives: (\d+)", text, "the false-positive count").group(1))
    bound = _need(r"^Upper 95% bound.*: ([0-9.]+%)$", text, "the upper bound").group(1)
    top, thr = _need(r"^alignment score: .*max ([0-9.]+) \(a mark needs ([0-9.]+)\)", text, "the score line").groups()
    head = "none" if fp == 0 else str(fp)
    return (
        f"**False positives** (`bench/results/ai-null.txt`): {head} on {variants} variants of {sources} unmarked "
        f"images. The highest score was {top} against a threshold of {thr}. The variants are not independent, so "
        f"read the {bound} upper bound as optimistic."
    )


def render_transcript(text: str) -> str:
    """The opening example: a real keygen / issue / trace session recorded by bench/transcript.py."""
    m = re.search(r"^```\n(.*?)\n```$", text, re.M | re.S)
    if not m:
        raise ResultsError("cannot find the recorded session (a fenced block)")
    session = m.group(1)
    for command in ("keygen", "issue", "trace"):
        if not re.search(rf"^\$ invisimark {command}\b", session, re.M):
            raise ResultsError(f"the recorded session has no `invisimark {command}`")
    clip = _need(r"^Clip `(\S+?)\.\w+`", text, "the clip line").group(1)
    leaker, attack = _need(r"The leak is (\S+)'s copy put through the `(\S+)` attack", text, "the leak line").groups()
    outcome = _need(r"^(=> .*|no mark from this key found.*)$", session, "the trace verdict").group(1)
    prov = _provenance(text)
    caption = (
        f"A real run on the 10 s `{_short(clip)}` clip (`bench/results/transcript.md`"
        + (f", commit `{prov['commit']}`, ffmpeg {prov['ffmpeg']}, {prov['date']}" if len(prov) == 3 else "")
        + f"), regenerated by `bench/transcript.py`. The leak is {leaker}'s copy shrunk into a 1920x1080 screen "
        f"recording (the `{attack}` attack below)."
    )
    if outcome != f"=> traced to: {leaker}":
        caption += f" In this run, trace did not name {leaker}."
    caption += (
        " `keygen` makes a new random key every time, so the scores move from run to run, and they will differ on "
        "your footage; `issue` measures each file before marking it."
    )
    return "```\n" + session + "\n```\n\n" + textwrap.fill(caption, width=WIDTH, break_on_hyphens=False)


# block name -> (results file, renderer)
BLOCKS = {
    "transcript": ("transcript.md", render_transcript),
    "video": ("video.md", render_video),
    "images": ("images.md", render_images),
    "null-study": ("null_study.txt", render_null_study),
    "ai-table": ("ai.md", render_ai_table),
    "ai-adversarial": ("ai-adversarial.md", render_ai_adversarial),
    "ai-null": ("ai-null.txt", render_ai_null),
}


# --- README plumbing -----------------------------------------------------------------------------


def regenerate(readme: str, results: Path) -> str:
    """Return ``readme`` with every marked block rebuilt from the files in ``results``."""
    for name, (filename, render) in BLOCKS.items():
        pattern = re.compile(rf"(<!-- numbers:{name} -->\n).*?(\n<!-- /numbers:{name} -->)", re.S)
        if len(pattern.findall(readme)) != 1:
            raise ResultsError(f"README needs exactly one <!-- numbers:{name} --> ... <!-- /numbers:{name} --> block")
        path = results / filename
        if not path.is_file():
            raise ResultsError(f"missing results file {path}")
        body = render(path.read_text())
        readme = pattern.sub(lambda m: m.group(1) + body + m.group(2), readme)
    if stray := set(re.findall(r"<!-- numbers:([\w-]+) -->", readme)) - set(BLOCKS):
        raise ResultsError(f"README has blocks this script does not know: {sorted(stray)}")
    return readme


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("mode", choices=["check", "write"])
    ap.add_argument("--readme", type=Path, default=ROOT / "README.md")
    ap.add_argument("--results", type=Path, default=ROOT / "bench" / "results")
    args = ap.parse_args(argv)
    current = args.readme.read_text()
    try:
        fresh = regenerate(current, args.results)
    except ResultsError as e:
        print(f"readme_numbers: {e}", file=sys.stderr)
        return 2
    if args.mode == "write":
        if fresh != current:
            args.readme.write_text(fresh)
            print(f"updated {args.readme}")
        else:
            print(f"{args.readme} already matches {args.results}")
        return 0
    if fresh == current:
        print(f"README numbers match {args.results}")
        return 0
    sys.stdout.writelines(
        difflib.unified_diff(current.splitlines(True), fresh.splitlines(True), "README.md", "README.md (from results)")
    )
    print("\nREADME numbers differ from the results; run: python bench/readme_numbers.py write", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
