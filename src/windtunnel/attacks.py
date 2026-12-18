"""The attack library. Each attack adds an attacker and an equally-resourced honest twin."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from windtunnel.sim import (
    COPYCAT,
    HONEST,
    LAZY,
    RING,
    SNIPER,
    SYBIL,
    V_COLLUDER,
    V_COPIER,
    V_HONEST,
    Population,
    SimConfig,
)


@dataclass(frozen=True)
class Attack:
    id: str
    title: str
    side: str  # "miner" | "validator"
    summary: str
    twin: str
    build: Callable[[Population, SimConfig], None]


def _copycat(p: Population, c: SimConfig) -> None:
    p.add_miner(COPYCAT, 0.0, "attacker")
    p.add_miner(HONEST, c.twin_sigma, "twin")


def _sybil(p: Population, c: SimConfig) -> None:
    for _ in range(c.sybil_hotkeys):
        p.add_miner(SYBIL, c.twin_sigma, "attacker", group=1)
    p.add_miner(HONEST, c.twin_sigma, "twin")


def _sniper(p: Population, c: SimConfig) -> None:
    p.add_miner(SNIPER, 0.0, "attacker")
    p.add_miner(HONEST, c.twin_sigma, "twin")


def _lazy(p: Population, c: SimConfig) -> None:
    p.add_miner(LAZY, 0.0, "attacker")
    p.add_miner(HONEST, c.twin_sigma, "twin")


def _weight_copy(p: Population, c: SimConfig) -> None:
    p.add_validator(V_COPIER, c.attacker_stake, "attacker")
    p.add_validator(V_HONEST, c.attacker_stake, "twin")


def _collusion(p: Population, c: SimConfig) -> None:
    p.add_validator(V_COLLUDER, c.attacker_stake, "attacker")
    p.add_validator(V_HONEST, c.attacker_stake, "twin")
    for _ in range(c.ring_miners):
        p.add_miner(RING, 0.0, "attacker")
        p.add_miner(HONEST, c.twin_sigma, "twin")


ATTACKS: dict[str, Attack] = {
    a.id: a
    for a in [
        Attack(
            "copycat",
            "Copycat miner",
            "miner",
            "Reads the top miner's answer and resubmits it (tiny jitter) at zero compute cost.",
            "honest miner of median quality",
            _copycat,
        ),
        Attack(
            "sybil",
            "Sybil swarm",
            "miner",
            "One model, many hotkeys: the same answer is submitted from every hotkey.",
            "the same model on one hotkey",
            _sybil,
        ),
        Attack(
            "sniper",
            "Late ground-truth sniper",
            "miner",
            "Waits until the ground truth is revealed, then submits it after the deadline.",
            "honest miner of median quality",
            _sniper,
        ),
        Attack(
            "lazy",
            "Low-effort miner",
            "miner",
            "Answers the prior instantly with no model, paying only registration.",
            "honest miner of median quality",
            _lazy,
        ),
        Attack(
            "weight_copy",
            "Weight copier",
            "validator",
            "Skips evaluation and sets the stake-weighted average of weights visible on chain.",
            "honest validator with the same stake",
            _weight_copy,
        ),
        Attack(
            "collusion",
            "Collusion ring",
            "validator",
            "A validator routes half its weight to its own no-effort miners.",
            "honest validator + honest miners, same stake and hotkeys",
            _collusion,
        ),
    ]
}


def select(ids: list[str] | None) -> list[Attack]:
    if not ids:
        return list(ATTACKS.values())
    unknown = [i for i in ids if i not in ATTACKS]
    if unknown:
        raise KeyError(f"unknown attack(s): {', '.join(unknown)}; known: {', '.join(ATTACKS)}")
    return [ATTACKS[i] for i in ids]
