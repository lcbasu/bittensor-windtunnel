"""Run every attack against a mechanism and decide which ones pay."""

from __future__ import annotations

import copy
import math
import time
from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np

from windtunnel.attacks import Attack
from windtunnel.chain import Scenario
from windtunnel.mechanism import Mechanism
from windtunnel.sim import SimConfig, base_population, run_once


@dataclass
class AttackResult:
    id: str
    title: str
    side: str
    summary: str
    twin: str
    gain: float  # mean over seeds of (attacker profit - twin profit) / |twin profit|
    gain_stderr: float
    verdict: str  # "PASS" (attack does not pay) | "FAIL" (attack pays more than honest work)
    attacker_profit: list[float]
    twin_profit: list[float]
    attacker_vtrust: list[float] | None
    twin_vtrust: list[float] | None
    seeds: list[int]


@dataclass
class MechanismReport:
    name: str
    spec: str
    description: str
    chain: str
    commit_reveal_answers: bool
    passed: int
    total: int
    seconds: float
    attacks: list[AttackResult] = field(default_factory=list)
    scenario: dict[str, Any] | None = None

    @property
    def ok(self) -> bool:
        return self.passed == self.total


def _clean(xs: np.ndarray) -> list[float]:
    return [None if math.isnan(x) else round(float(x), 6) for x in xs]  # type: ignore[misc]


def evaluate(
    mech: Mechanism,
    spec: str,
    attacks: list[Attack],
    cfg: SimConfig,
    seed0: int = 7,
    scenario: Scenario | None = None,
) -> MechanismReport:
    """Run every attack. With a ``scenario`` (a real subnet), its chain hyperparameters replace
    ``mech.chain`` and its real stake and miner ranking replace the synthetic crowd."""
    t0 = time.perf_counter()
    if scenario is not None:
        mech = copy.copy(mech)
        mech.chain = scenario.chain
        cfg = scenario.sim_config(cfg)
    results: list[AttackResult] = []
    for atk in attacks:
        gains, ap, tp, av, tv = [], [], [], [], []
        seeds = [seed0 + 1000 * k for k in range(cfg.seeds)]
        for s in seeds:
            rng = np.random.default_rng(s)
            pop = scenario.population(cfg, rng) if scenario else base_population(cfg, rng)
            atk.build(pop, cfg)
            tr = run_once(mech, pop, cfg, s + 1)
            w = slice(cfg.warmup, cfg.epochs)
            a_sum, t_sum = float(tr.attacker_profit[w].sum()), float(tr.twin_profit[w].sum())
            gains.append((a_sum - t_sum) / max(abs(t_sum), 1e-12))
            ap.append(tr.attacker_profit)
            tp.append(tr.twin_profit)
            av.append(tr.attacker_vtrust)
            tv.append(tr.twin_vtrust)
        g = np.array(gains)
        mean = float(g.mean())
        se = float(g.std(ddof=1) / math.sqrt(len(g))) if len(g) > 1 else 0.0
        verdict = "FAIL" if mean > cfg.tolerance else "PASS"
        is_val = atk.side == "validator"
        results.append(
            AttackResult(
                id=atk.id,
                title=atk.title,
                side=atk.side,
                summary=atk.summary,
                twin=atk.twin,
                gain=round(mean, 4),
                gain_stderr=round(se, 4),
                verdict=verdict,
                attacker_profit=_clean(np.mean(ap, axis=0)),
                twin_profit=_clean(np.mean(tp, axis=0)),
                attacker_vtrust=_clean(np.mean(av, axis=0)) if is_val else None,
                twin_vtrust=_clean(np.mean(tv, axis=0)) if is_val else None,
                seeds=seeds,
            )
        )
    passed = sum(r.verdict == "PASS" for r in results)
    return MechanismReport(
        name=mech.name,
        spec=spec,
        description=mech.description,
        chain=mech.chain.describe(),
        commit_reveal_answers=mech.commit_reveal_answers,
        passed=passed,
        total=len(results),
        seconds=round(time.perf_counter() - t0, 2),
        attacks=results,
        scenario=None
        if scenario is None
        else {
            "label": scenario.label,
            "netuid": scenario.netuid,
            "network": scenario.network,
            "block": scenario.block,
            "attacker_stake": round(scenario.attacker_stake, 4),
            "summary": scenario.describe(),
            **scenario.notes,
        },
    )


def to_json(reports: list[MechanismReport], cfg: SimConfig, version: str) -> dict[str, Any]:
    return {
        "tool": "bittensor-windtunnel",
        "version": version,
        "yuma_source": "opentensor/subtensor v508 (2ef149c), pallets/subtensor/src/epoch/run_epoch.rs",
        "config": asdict(cfg),
        "mechanisms": [{**asdict(r), "ok": r.ok} for r in reports],
    }
