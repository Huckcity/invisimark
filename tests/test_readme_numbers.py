"""The README's benchmark numbers must be the ones in bench/results/, never hand-copied."""

from __future__ import annotations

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


def test_null_study_reports_a_false_accusation_honestly(tree: tuple[Path, Path]) -> None:
    _, results = tree
    text = (results / "null_study.txt").read_text().replace("above 6.00: 0", "above 6.00: 1")
    out = rn.render_null_study(text)
    assert "Nobody was named" not in out
    assert "1 of 260 runs named a wrong recipient" in out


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
