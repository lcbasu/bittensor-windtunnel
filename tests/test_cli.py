from __future__ import annotations

import json
from pathlib import Path

import pytest

from windtunnel.cli import main

ROOT = Path(__file__).resolve().parents[1]
NAIVE = f"{ROOT / 'examples/mechanisms/naive.py'}:NaiveOracle"
HARD = f"{ROOT / 'examples/mechanisms/hardened.py'}:HardenedOracle"


def test_verify_passes(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["verify"]) == 0
    assert "MATCH" in capsys.readouterr().out


def test_ci_gate_fails_on_vulnerable_mechanism(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    code = main(["ci", NAIVE, "--seeds", "2", "--epochs", "20", "-a", "sybil,sniper"])
    assert code == 1
    assert "**FAIL**" in summary.read_text()


def test_ci_gate_passes_on_hardened_mechanism() -> None:
    assert main(["ci", HARD, "--seeds", "2", "--epochs", "24", "-a", "sybil,sniper,copycat"]) == 0


def test_run_writes_outputs(tmp_path: Path) -> None:
    out = tmp_path / "out"
    assert main(["run", NAIVE, HARD, "--seeds", "2", "--epochs", "16", "-a", "lazy", "-o", str(out)]) == 0
    data = json.loads((out / "report.json").read_text())
    assert [m["name"] for m in data["mechanisms"]] == ["naive-oracle", "hardened-oracle"]
    assert (out / "scorecard.svg").read_text().startswith("<svg")
    assert "const D = {" in (out / "index.html").read_text()


def test_config_file(tmp_path: Path) -> None:
    cfg = tmp_path / "wt.toml"
    cfg.write_text(f'[sim]\nseeds = 2\nepochs = 12\nwarmup = 2\n\n[[mechanism]]\nspec = "{NAIVE}"\n')
    assert main(["run", "-c", str(cfg), "-a", "lazy"]) == 0


def test_config_rejects_unknown_keys(tmp_path: Path) -> None:
    cfg = tmp_path / "wt.toml"
    cfg.write_text("[sim]\nbogus = 1\n")
    with pytest.raises(SystemExit):
        main(["run", NAIVE, "-c", str(cfg)])


def test_attacks_lists_library(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["attacks"]) == 0
    assert "weight_copy" in capsys.readouterr().out
