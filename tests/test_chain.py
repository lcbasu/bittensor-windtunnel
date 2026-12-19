"""Real-subnet import: runs fully offline from the cached snapshots in scenarios/."""

from __future__ import annotations

import json
import sys
import types
from pathlib import Path
from typing import Any

import pytest

from windtunnel import chain
from windtunnel.attacks import select
from windtunnel.chain import Scenario, chain_config, load_snapshot, replay
from windtunnel.cli import main
from windtunnel.reference import ReferenceValidator
from windtunnel.scorecard import evaluate
from windtunnel.sim import SimConfig
from windtunnel.stress import stress_one, write_stress

ROOT = Path(__file__).resolve().parents[1]
SNAPS = sorted((ROOT / "scenarios").glob("sn*-finney.json"))
FAST = SimConfig(epochs=20, warmup=4, seeds=2)


def snap(netuid: int) -> dict[str, Any]:
    return load_snapshot(ROOT / "scenarios" / f"sn{netuid}-finney.json")


def test_fixtures_present() -> None:
    assert {p.name for p in SNAPS} >= {"sn8-finney.json", "sn64-finney.json", "sn106-finney.json"}


@pytest.mark.parametrize("path", SNAPS, ids=lambda p: p.stem)
def test_yuma_port_reproduces_onchain_incentive(path: Path) -> None:
    r = replay(load_snapshot(path))
    assert r.correlation > 0.999 and r.top_match and r.max_abs_diff < 0.01


def test_chain_config_maps_hyperparameters() -> None:
    c = chain_config(
        {
            "yuma_version": 3,
            "liquid_alpha_enabled": True,
            "kappa": 30000,
            "bonds_moving_avg": 500000,
            "commit_reveal_weights_enabled": True,
            "commit_reveal_period": 4,
            "alpha_low": 40000,
            "alpha_high": 60000,
            "max_validators": 64,
        }
    )
    assert c.yuma.yuma3 and c.yuma.liquid_alpha and c.yuma.kappa_u16 == 30000
    assert c.yuma.bonds_moving_average == 500000 and c.yuma.max_allowed_validators == 64
    assert c.commit_reveal_weights and c.reveal_period_epochs == 4
    assert c.yuma.alpha_low == pytest.approx(40000 / 65535)


def test_scenario_uses_real_stake_and_ranking() -> None:
    s = snap(106)
    sc = Scenario.from_snapshot(s)
    assert sc.chain.yuma.yuma3 and sc.chain.commit_reveal_weights
    assert sum(sc.validator_stakes) == pytest.approx(1.0)
    assert len(sc.validator_stakes) == len(chain.active_validators(s))
    assert list(sc.miner_sigmas) == sorted(sc.miner_sigmas)  # best real miner gets the sharpest model
    cfg = sc.sim_config(SimConfig())
    assert cfg.miners == len(sc.miner_sigmas) and cfg.attacker_stake == pytest.approx(sc.attacker_stake, 1e-5)
    off = sc.with_reveal_period(0)
    assert not off.chain.commit_reveal_weights and off.reveal_period == 0


def test_scenario_run_isolates_the_chain_layer() -> None:
    sc = Scenario.from_snapshot(snap(64))  # no commit-reveal on chain
    rep = evaluate(ReferenceValidator(), "ref", select(["sniper", "weight_copy"]), FAST, scenario=sc)
    v = {a.id: a.verdict for a in rep.attacks}
    assert v["sniper"] == "PASS"  # reward-layer defence holds on a real chain config
    assert v["weight_copy"] == "FAIL"  # no commit-reveal: copying visible weights pays in the model
    assert rep.scenario is not None and rep.scenario["netuid"] == 64


def test_stress_writes_report(tmp_path: Path) -> None:
    s = stress_one(snap(106), ReferenceValidator(), "ref", FAST, periods=(0, 6))
    assert [x["period"] for x in s["sweep"]] == [0, 1, 6]
    assert s["sweep"][0]["gain"] > s["sweep"][-1]["gain"]  # longer reveal, smaller copier edge
    data = {"version": "t", "mechanism": {"name": "r", "spec": "r", "description": "d"}}
    data |= {"config": FAST.__dict__, "subnets": [s]}
    paths = write_stress(data, tmp_path)
    html = paths["html"].read_text()
    assert "SN106" in html and "not findings about any subnet" in html


def test_cli_import_uses_cache_without_network(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def boom(*_: object) -> None:
        raise AssertionError("must not touch the network when a snapshot is cached")

    monkeypatch.setattr("windtunnel.cli.fetch_snapshot", boom)
    out = tmp_path / "sn64.json"
    out.write_text((ROOT / "scenarios" / "sn64-finney.json").read_text())
    assert main(["import", "--netuid", "64", "-o", str(out)]) == 0
    assert "cached snapshot" in capsys.readouterr().out


def test_cli_run_and_verify_with_scenario() -> None:
    p = str(ROOT / "scenarios" / "sn8-finney.json")
    assert main(["verify", "--scenario", p]) == 0
    assert main(["ci", "--scenario", p, "--seeds", "2", "--epochs", "16", "-a", "sniper,lazy"]) == 0


class _Bal:
    def __init__(self, rao: int) -> None:
        self.rao = rao


def _fake_bittensor() -> types.ModuleType:
    """A stand-in for the SDK surface fetch_snapshot reads, so the read path is tested offline."""
    n = types.SimpleNamespace
    neurons = [
        n(uid=0, hotkey="owner", validator_permit=False, last_update=90, total_stake=_Bal(0),
          incentive=0.0, dividends=0.0, consensus=0.0),
        n(uid=1, hotkey="v1", validator_permit=True, last_update=95, total_stake=_Bal(3 * 10**9),
          incentive=0.0, dividends=0.6, consensus=0.0),
        n(uid=2, hotkey="v2", validator_permit=True, last_update=96, total_stake=_Bal(10**9),
          incentive=0.0, dividends=0.4, consensus=0.0),
        n(uid=3, hotkey="m3", validator_permit=False, last_update=50, total_stake=_Bal(0),
          incentive=0.75, dividends=0.0, consensus=0.75),
        n(uid=4, hotkey="m4", validator_permit=False, last_update=50, total_stake=_Bal(0),
          incentive=0.25, dividends=0.0, consensus=0.25),
    ]  # fmt: skip
    mg = n(name="Fake", block=100, tempo=360, owner_hotkey="owner", neurons=neurons)
    reads = {
        "subnet_hyperparameters": {"kappa": 32767, "yuma_version": 2, "activity_cutoff": 5000},
        "weights": {1: {3: 0.75, 4: 0.25}, 2: {3: 0.75, 4: 0.25}},
    }

    class Subtensor:
        def __init__(self, network: str) -> None:
            assert network == "finney"
            self.subnets = n(metagraph=lambda netuid, commitments: mg)

        def read(self, name: str, **_: object) -> object:
            return reads[name]

    mod = types.ModuleType("bittensor")
    mod.Subtensor = Subtensor  # type: ignore[attr-defined]
    mod.__version__ = "fake"  # type: ignore[attr-defined]
    return mod


def test_fetch_snapshot_reads_only(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setitem(sys.modules, "bittensor", _fake_bittensor())
    s = chain.fetch_snapshot(7)
    assert s["schema"] == chain.SCHEMA and s["owner_uid"] == 0 and s["netuid"] == 7
    assert s["weights"] == {"1": {"3": 0.75, "4": 0.25}, "2": {"3": 0.75, "4": 0.25}}
    assert "hotkey" not in json.dumps(s["neurons"])
    p = chain.save_snapshot(s, tmp_path / "s.json")
    r = replay(load_snapshot(p))
    assert r.correlation == pytest.approx(1.0) and r.top_match


def test_load_snapshot_rejects_other_json(tmp_path: Path) -> None:
    p = tmp_path / "x.json"
    p.write_text("{}")
    with pytest.raises(ValueError):
        load_snapshot(p)
