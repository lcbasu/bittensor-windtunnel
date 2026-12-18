from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from windtunnel import ChainConfig, Mechanism, Responses, Task, load_mechanism
from windtunnel.attacks import ATTACKS, select
from windtunnel.scorecard import evaluate
from windtunnel.sim import SimConfig, base_population, run_once

ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples" / "mechanisms"
FAST = SimConfig(epochs=24, warmup=4, seeds=2)


def mech(name: str) -> Mechanism:
    cls = {"naive": "NaiveOracle", "deadline": "DeadlineOracle", "hardened": "HardenedOracle"}[name]
    return load_mechanism(f"{EX / (name + '.py')}:{cls}")


def verdicts(m: Mechanism, cfg: SimConfig = FAST) -> dict[str, str]:
    rep = evaluate(m, "test", select(None), cfg)
    return {a.id: a.verdict for a in rep.attacks}


def test_naive_mechanism_is_caught() -> None:
    v = verdicts(mech("naive"))
    for attack in ("copycat", "sybil", "sniper", "lazy", "weight_copy"):
        assert v[attack] == "FAIL", attack
    assert v["collusion"] == "PASS"  # Yuma's kappa clipping already neutralises a minority ring


def test_deadline_patch_only_fixes_sniping() -> None:
    v = verdicts(mech("deadline"))
    assert v["sniper"] == "PASS"
    assert v["copycat"] == "FAIL" and v["sybil"] == "FAIL"


def test_hardened_mechanism_blocks_everything() -> None:
    v = verdicts(mech("hardened"), SimConfig(seeds=3))
    assert set(v.values()) == {"PASS"}, v


def test_runs_are_deterministic() -> None:
    m = mech("naive")
    cfg = SimConfig(epochs=6, warmup=1)
    pop1 = base_population(cfg, np.random.default_rng(3))
    ATTACKS["sybil"].build(pop1, cfg)
    pop2 = base_population(cfg, np.random.default_rng(3))
    ATTACKS["sybil"].build(pop2, cfg)
    a = run_once(m, pop1, cfg, 11)
    b = run_once(m, pop2, cfg, 11)
    np.testing.assert_array_equal(a.attacker_profit, b.attacker_profit)


def test_emission_is_conserved_per_epoch() -> None:
    """Attacker + twin emission never exceeds the epoch's total emission (1.0)."""
    m = mech("hardened")
    cfg = SimConfig(epochs=6, warmup=1)
    pop = base_population(cfg, np.random.default_rng(1))
    ATTACKS["collusion"].build(pop, cfg)
    tr = run_once(m, pop, cfg, 2)
    assert np.all(tr.attacker_emission + tr.twin_emission <= 1.0 + 1e-9)
    assert np.all(tr.attacker_emission >= 0)


def test_twin_population_is_symmetric() -> None:
    cfg = SimConfig()
    for atk in ATTACKS.values():
        pop = base_population(cfg, np.random.default_rng(0))
        atk.build(pop, cfg)
        assert "attacker" in pop.v_actor + pop.m_actor
        assert "twin" in pop.v_actor + pop.m_actor


class Echo(Mechanism):
    """Rewards everyone equally; every no-cost attack should then pay."""

    name = "echo"
    chain = ChainConfig()

    def reward(self, task: Task, responses: Responses) -> np.ndarray:
        return np.ones(len(responses.values))


def test_custom_mechanism_subclass_works() -> None:
    v = verdicts(Echo(), SimConfig(epochs=16, warmup=4, seeds=2))
    assert v["lazy"] == "FAIL" and v["sybil"] == "FAIL"


def test_unknown_attack_rejected() -> None:
    with pytest.raises(KeyError):
        select(["nope"])


def test_bad_spec_rejected() -> None:
    with pytest.raises(ValueError):
        load_mechanism("no_colon_here")
