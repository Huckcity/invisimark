"""The README's benchmark numbers must be the ones in bench/results/, never hand-copied."""

from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bench"))
import readme_numbers as rn  # noqa: E402


@pytest.fixture
def tree(tmp_path: Path) -> tuple[Path, Path]:
    """A copy of the README and the results, safe to edit."""
    results = tmp_path / "results"
    shutil.copytree(ROOT / "bench" / "results", results)
    readme = tmp_path / "README.md"
    shutil.copy(ROOT / "README.md", readme)
    return readme, results


def _edit(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    assert old in text, f"fixture drifted: {old!r} not in {path.name}"
    path.write_text(text.replace(old, new, 1))


def test_readme_matches_committed_results() -> None:
    assert rn.main(["check"]) == 0


def test_a_changed_result_is_caught_and_written(tree: tuple[Path, Path], capsys: pytest.CaptureFixture[str]) -> None:
    readme, results = tree
    # bbb's crf34 row stops naming alice.
    _edit(results / "video.md", "| crf34 | yes | 17.2 | 1.006 | alice | 20.3 | 3.3 | **YES** |",
          "| crf34 | yes | 17.2 | 1.006 | - | 0.0 | 0.0 | no |")
    args = ["--readme", str(readme), "--results", str(results)]
    assert rn.main(["check", *args]) == 1
    assert "+| `bbb` | textured animation | 2.1 (auto) | 40.8 dB (plain re-encode: 43.6) | **26 / 27**, misses `crf34` |" in (
        capsys.readouterr().out
    )
    assert rn.main(["write", *args]) == 0
    assert "**26 / 27**, misses `crf34`" in readme.read_text()
    assert rn.main(["check", *args]) == 0


def test_new_clip_without_a_description_fails(tree: tuple[Path, Path]) -> None:
    _, results = tree
    _edit(results / "video.md", "### jelly720.mp4", "### river720.mp4")
    with pytest.raises(rn.ResultsError, match="'river' has no description"):
        rn.render_video((results / "video.md").read_text())


def test_unequal_attack_counts_fail(tree: tuple[Path, Path]) -> None:
    _, results = tree
    text = (results / "video.md").read_text().replace("| hflip | yes | 19.6 | 1.001 | alice | 27.8 | 3.3 | **YES** |\n", "", 1)
    with pytest.raises(rn.ResultsError, match="different numbers of attacks"):
        rn.render_video(text)


ROW = re.compile(r"^(?P<label>\S+)\s+sync z\s+(?P<sync>-?[0-9.]+)\s+best id z\s+(?P<id>-?[0-9.]+)\s+scale", re.M)


def _resummarise(text: str) -> str:
    """Recompute both summary lines from the rows, as bench/null_study.py does."""
    rows = [(float(m["sync"]), float(m["id"])) for m in ROW.finditer(text) if m["sync"] != "0.00" or m["id"] != "0.00"]

    def stats(values: list[float]) -> str:
        mean = sum(values) / len(values)
        std = (sum((v - mean) ** 2 for v in values) / len(values)) ** 0.5
        return f"max {max(values):.2f}, mean {mean:.2f}, std {std:.2f}"

    syncs, ids = [r[0] for r in rows], [r[1] for r in rows]
    text = re.sub(r"^\d+ runs\. sync z: max [^;]+; above 7\.5: \d+$",
                  f"{len(rows)} runs. sync z: {stats(syncs)}; above 7.5: {sum(v >= 7.5 for v in syncs)}", text, flags=re.M)
    return re.sub(r"^best id z of 200 wrong candidates: max [^;]+; above 6\.00: \d+$",
                  f"best id z of 200 wrong candidates: {stats(ids)}; above 6.00: {sum(v >= 6.0 for v in ids)}", text,
                  flags=re.M)


def _first_image_row(text: str) -> str:
    return next(line for line in text.splitlines() if re.match(r"^\S+@\d+\s+sync z\s+[1-9]", line))


def _with_row(text: str, row: str, sync: float, idz: float) -> str:
    m = ROW.match(row)
    new = row.replace(f"sync z {m['sync']:>5}", f"sync z {sync:5.2f}").replace(f"best id z {m['id']:>5}",
                                                                              f"best id z {idz:5.2f}")
    assert new != row
    return text.replace(row, new, 1)


def test_resummarise_reproduces_the_committed_summary(tree: tuple[Path, Path]) -> None:
    _, results = tree
    text = (results / "null_study.txt").read_text()
    assert _resummarise(text) == text


def test_null_study_reports_a_false_accusation_honestly(tree: tuple[Path, Path]) -> None:
    _, results = tree
    text = (results / "null_study.txt").read_text()
    runs = re.search(r"^(\d+) runs\.", text, re.M).group(1)
    accused = _resummarise(_with_row(text, _first_image_row(text), 4.0, 6.3))
    out = rn.render_null_study(accused)
    assert "Nobody was named" not in out
    assert f"1 of {runs} runs named a wrong recipient" in out


def test_null_study_summary_must_match_its_rows(tree: tuple[Path, Path]) -> None:
    """The README quotes the summary, so a summary its rows do not support must fail, whichever number is off."""
    _, results = tree
    text = (results / "null_study.txt").read_text()
    with pytest.raises(rn.ResultsError, match=r"identity summary says max [0-9.]+, but its rows give 6.30"):
        rn.render_null_study(_with_row(text, _first_image_row(text), 4.0, 6.3))     # a row nobody resummarised
    with pytest.raises(rn.ResultsError, match="identity summary says 1 runs reached 6.00, but 0 of its rows did"):
        rn.render_null_study(text.replace("above 6.00: 0", "above 6.00: 1"))      # the old test's shortcut
    with pytest.raises(rn.ResultsError, match="sync summary says (max|mean)"):
        rn.render_null_study(_with_row(text, _first_image_row(text), 7.2, 1.0))
    sync = re.search(r"^\d+ runs\. sync z: .*$", text, re.M).group(0)
    lowered = re.sub(r"std [0-9.]+", "std 0.10", sync)
    with pytest.raises(rn.ResultsError, match="sync summary says std 0.10"):
        rn.render_null_study(text.replace(sync, lowered))


def test_null_study_run_counted_twice_fails(tree: tuple[Path, Path]) -> None:
    """A repeat that reuses its key prints the same label twice; that run must not count twice (the 260-run bug)."""
    _, results = tree
    text = (results / "null_study.txt").read_text()
    row = _first_image_row(text)
    runs = int(re.search(r"^(\d+) runs\.", text, re.M).group(1))
    doubled = text.replace(row, f"{row}\n{row}", 1).replace(f"{runs} runs.", f"{runs + 1} runs.")
    with pytest.raises(rn.ResultsError, match="more than once under one label"):
        rn.render_null_study(doubled)


def test_null_study_summary_must_count_its_rows(tree: tuple[Path, Path]) -> None:
    _, results = tree
    text = (results / "null_study.txt").read_text()
    dropped = text.replace(_first_image_row(text) + "\n", "", 1)
    with pytest.raises(rn.ResultsError, match="but its summary says"):
        rn.render_null_study(dropped)
    skipped = text.replace(_first_image_row(text), "notanimage@480                     sync z  0.00  best id z  0.00"
                           "  scale 1.000", 1)
    with pytest.raises(rn.ResultsError, match="but its summary says"):  # a skipped image is not a run
        rn.render_null_study(skipped)


def test_ai_rows_with_different_results_are_never_merged(tree: tuple[Path, Path]) -> None:
    _, results = tree
    text = (results / "ai.md").read_text().replace("| rot10 | 12 / 12 |", "| rot10 | 10 / 12 |")
    with pytest.raises(rn.ResultsError, match="mixes different results"):
        rn.render_ai_table(text)


def test_ai_attack_without_a_row_fails(tree: tuple[Path, Path]) -> None:
    _, results = tree
    text = (results / "ai.md").read_text() + "| rot45 | 0 / 12 | 4.0 | all |\n"
    with pytest.raises(rn.ResultsError, match=r"no AI_GROUPS row describes: \['rot45'\]"):
        rn.render_ai_table(text)


def test_ai_null_reports_false_positives(tree: tuple[Path, Path]) -> None:
    _, results = tree
    text = (results / "ai-null.txt").read_text().replace("False positives: 0 []", "False positives: 2 [a, b]")
    assert rn.render_ai_null(text).startswith("**False positives** (`bench/results/ai-null.txt`): 2 on 768 variants")


def test_missing_block_fails(tree: tuple[Path, Path]) -> None:
    readme, results = tree
    _edit(readme, "<!-- numbers:ai-null -->\n", "")
    assert rn.main(["check", "--readme", str(readme), "--results", str(results)]) == 2


def test_adversarial_rows_with_different_results_are_never_merged(tree: tuple[Path, Path]) -> None:
    _, results = tree
    text = (results / "ai-adversarial.md").read_text().replace(
        "| subtract x1 | 0 / 12 | 53.9 dB | - |", "| subtract x1 | 3 / 12 | 53.9 dB | - |"
    )
    with pytest.raises(rn.ResultsError, match="mixes different results"):
        rn.render_ai_adversarial(text)


def test_adversarial_attack_without_a_row_fails(tree: tuple[Path, Path]) -> None:
    _, results = tree
    text = (results / "ai-adversarial.md").read_text() + "| regenerate diffusion | 2 / 12 | 30.1 dB | - |\n"
    with pytest.raises(rn.ResultsError, match=r"no ADV_ROWS row describes: \['regenerate diffusion'\]"):
        rn.render_ai_adversarial(text)


def test_adversarial_private_result_is_never_hidden(tree: tuple[Path, Path]) -> None:
    _, results = tree
    text = (results / "ai-adversarial.md").read_text().replace(
        "| subtract x2 | 8 / 12 | 42.9 dB | - |", "| subtract x2 | 8 / 12 | 42.9 dB | 5 / 12 |"
    )
    with pytest.raises(rn.ResultsError, match=r"private-tile results no ADV_ROWS row shows: \['subtract x2'\]"):
        rn.render_ai_adversarial(text)


def test_adversarial_forgery_that_stops_working_is_not_called_false(tree: tuple[Path, Path]) -> None:
    _, results = tree
    text = (results / "ai-adversarial.md").read_text()
    for attack in ("copy public mark onto another image", "copy mark and private tile onto another image"):
        text = text.replace(f"| {attack} | 11 / 12 |", f"| {attack} | 0 / 12 |")
    text = text.replace("| 40.6 dB | 12 / 12 |", "| 40.6 dB | 0 / 12 |")
    out = rn.render_ai_adversarial(text)
    assert "| **copy the pattern onto another image** | **0 / 12** | 0 / 12 |" in out
    assert "false" not in out


def test_adversarial_range_and_invisibility_follow_the_results(tree: tuple[Path, Path]) -> None:
    _, results = tree
    text = (results / "ai-adversarial.md").read_text()
    text = text.replace("| regenerate nlmeans | 11 / 12 |", "| regenerate nlmeans | 6 / 12 |")
    text = text.replace("| subtract x1 | 0 / 12 | 53.9 dB |", "| subtract x1 | 0 / 12 | 44.0 dB |")
    out = rn.render_ai_adversarial(text)
    assert "| 6 to 12 / 12 | not measured |" in out
    assert "(44.0 dB)" in out and "effectively invisible" not in out


def test_transcript_is_the_recorded_session(tree: tuple[Path, Path]) -> None:
    _, results = tree
    text = (results / "transcript.md").read_text()
    out = rn.render_transcript(text)
    session = text.split("```\n", 1)[1].split("\n```", 1)[0]
    assert out.startswith("```\n" + session + "\n```\n")
    assert "`bench/results/transcript.md`" in out and "did not name" not in out


def test_transcript_that_misses_the_leaker_says_so(tree: tuple[Path, Path]) -> None:
    _, results = tree
    text = (results / "transcript.md").read_text().replace(
        "=> traced to: bob", "=> marked, but no candidate stands out; do not accuse anyone on this evidence."
    )
    assert "In this run, trace did not name bob." in rn.render_transcript(text)


def test_transcript_without_a_trace_fails(tree: tuple[Path, Path]) -> None:
    _, results = tree
    text = (results / "transcript.md").read_text().replace("$ invisimark trace", "$ invisimark inspect")
    with pytest.raises(rn.ResultsError, match="no `invisimark trace`"):
        rn.render_transcript(text)
