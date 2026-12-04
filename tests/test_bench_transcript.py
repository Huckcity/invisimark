"""bench/transcript.py shows the scratch home as `~` and nothing else is rewritten."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bench"))
import transcript  # noqa: E402


def test_scratch_home_reads_as_tilde(tmp_path: Path) -> None:
    home = tmp_path / "home"
    out = f"wrote {home}/.config/invisimark/key (mode 600).\nalice: master.alice.mp4\n"
    assert transcript.clean(out, home) == "wrote ~/.config/invisimark/key (mode 600).\nalice: master.alice.mp4\n"


def test_the_leak_recipe_is_a_real_attack() -> None:
    assert transcript.ATTACK in transcript.ATTACKS
    assert transcript.LEAKER in transcript.RECIPIENTS
