"""The wind tunnel: a population of honest and adversarial neurons, a mechanism, and Yuma.

Each tempo (epoch):

1. Every validator that does real work sends ``rounds_per_epoch`` tasks. Each task has a hidden
   truth revealed after the answer deadline (a prediction-style subnet, the hardest case for
   "late ground truth" gaming). Miners answer according to their strategy.
2. The mechanism's ``reward`` scores the answers; each validator keeps a moving average of
   rewards per miner (``moving_average_alpha``, 0.1 in the subnet template).
3. Validators set weights (u16, max-upscaled like ``convert_weights_and_uids_for_emit``).
4. Yuma runs (``windtunnel.yuma.epoch``) and pays ``server_emission`` / ``validator_emission``.

Profit per actor = emission - operating cost. Every attack is compared with an honest *twin*
that has the same resources (same stake, or the same model quality), in the same run.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

import numpy as np
from numpy.typing import NDArray

from windtunnel.mechanism import Mechanism, Responses, Task
from windtunnel.yuma import U16_MAX, YumaState, epoch, is_topk_nonzero, normalize

F = NDArray[np.float64]

HONEST, LAZY, SYBIL, SNIPER, COPYCAT, RING = "honest", "lazy", "sybil", "sniper", "copycat", "ring"
V_HONEST, V_COPIER, V_COLLUDER = "honest", "copier", "colluder"


@dataclass(frozen=True)
class SimConfig:
    epochs: int = 48
    warmup: int = 8
    seeds: int = 3
    rounds_per_epoch: int = 8
    validators: int = 8
    miners: int = 24
    stake_zipf: float = 0.8
    sigma_min: float = 0.1
    sigma_max: float = 0.8
    twin_sigma: float = 0.45
    drift: float = 0.15
    moving_average_alpha: float = 0.1
    miner_cost: float = 0.008
    validator_cost: float = 0.005
    registration_cost: float = 0.0005
    attacker_stake: float = 0.10
    sybil_hotkeys: int = 4
    ring_miners: int = 3
    tolerance: float = 0.05


@dataclass
class Population:
    v_kind: list[str] = field(default_factory=list)
    v_stake: list[float] = field(default_factory=list)
    v_actor: list[str] = field(default_factory=list)
    m_kind: list[str] = field(default_factory=list)
    m_sigma: list[float] = field(default_factory=list)
    m_actor: list[str] = field(default_factory=list)
    m_group: list[int] = field(default_factory=list)
    m_drifts: list[bool] = field(default_factory=list)

    def add_validator(self, kind: str, stake: float, actor: str) -> None:
        self.v_kind.append(kind)
        self.v_stake.append(stake)
        self.v_actor.append(actor)

    def add_miner(self, kind: str, sigma: float, actor: str, group: int = -1, drifts: bool = False) -> None:
        self.m_kind.append(kind)
        self.m_sigma.append(sigma)
        self.m_actor.append(actor)
        self.m_group.append(group)
        self.m_drifts.append(drifts)

    @property
    def n_validators(self) -> int:
        return len(self.v_kind)

    @property
    def n(self) -> int:
        return len(self.v_kind) + len(self.m_kind)


def base_population(cfg: SimConfig, rng: np.random.Generator) -> Population:
    """Honest crowd: Zipf-ish validator stakes, miners of mixed quality that drift over time."""
    pop = Population()
    raw = 1.0 / np.arange(1, cfg.validators + 1) ** cfg.stake_zipf
    shares = raw / raw.sum() * (1.0 - 2 * cfg.attacker_stake)  # leave room for attacker + twin
    for s in shares:
        pop.add_validator(V_HONEST, float(s), "crowd")
    for sig in rng.uniform(cfg.sigma_min, cfg.sigma_max, cfg.miners):
        pop.add_miner(HONEST, float(sig), "crowd", drifts=True)
    return pop


@dataclass
class RunTrace:
    """Per-epoch profit of the attacker and its twin, plus Yuma diagnostics, for one seed."""

    attacker_profit: F
    twin_profit: F
    attacker_vtrust: F
    twin_vtrust: F
    attacker_emission: F
    twin_emission: F
    crowd_miner_profit: F


def _quantize(row: F) -> F:
    m = float(row.max()) if row.size else 0.0
    if m <= 0.0:
        return np.zeros_like(row)
    return np.round(row / m * U16_MAX)


def run_once(mech: Mechanism, pop: Population, cfg: SimConfig, seed: int) -> RunTrace:
    rng = np.random.default_rng(seed)
    V = pop.n_validators
    M = len(pop.m_kind)
    n = V + M
    miner_uids = np.arange(V, n, dtype=np.int64)
    m_kind = np.array(pop.m_kind)
    sigma = np.array(pop.m_sigma, dtype=float)
    drifts = np.array(pop.m_drifts, dtype=bool)
    groups = np.array(pop.m_group, dtype=int)
    stake = np.zeros(n)
    stake[:V] = pop.v_stake
    yp = mech.chain.yuma
    lag = mech.chain.reveal_period_epochs if mech.chain.commit_reveal_weights else 0

    state = YumaState.empty(n)
    state.permits = is_topk_nonzero(normalize(stake), yp.max_allowed_validators)
    scores = np.zeros((V, M))
    hist: deque[F] = deque(maxlen=max(1, lag) + 1)
    last_incentive = np.zeros(n)
    prev_answer = np.zeros(V)  # last revealed answer of the copycat's target, per validator

    is_lazy = np.isin(m_kind, [LAZY, RING])
    is_sniper = m_kind == SNIPER
    copy_idx = np.flatnonzero(m_kind == COPYCAT)
    ring_idx = np.flatnonzero(m_kind == RING)
    sybil_groups = [np.flatnonzero(groups == g) for g in sorted(set(groups[m_kind == SYBIL].tolist()))]
    honest_like = np.flatnonzero(np.isin(m_kind, [HONEST]))
    workers = [v for v in range(V) if pop.v_kind[v] in (V_HONEST, V_COLLUDER)]

    v_actor = np.array(pop.v_actor)
    m_actor = np.array(pop.m_actor)

    def actor_cost(actor: str) -> float:
        c = 0.0
        for v in np.flatnonzero(v_actor == actor):
            c += cfg.validator_cost if pop.v_kind[v] != V_COPIER else 0.0
        mi = np.flatnonzero(m_actor == actor)
        c += cfg.registration_cost * len(mi)
        c += cfg.miner_cost * int(np.sum(m_kind[mi] == HONEST))
        c += cfg.miner_cost * len({int(groups[i]) for i in mi if m_kind[i] == SYBIL})
        return c

    cost_att, cost_twin = actor_cost("attacker"), actor_cost("twin")
    crowd_m = np.flatnonzero(m_actor == "crowd")

    E = cfg.epochs
    out = {k: np.zeros(E) for k in ("ap", "tp", "av", "tv", "ae", "te", "cp")}
    a = mech.moving_average_alpha if mech.moving_average_alpha is not None else cfg.moving_average_alpha
    for e in range(E):
        flip = drifts & (rng.random(M) < cfg.drift)
        sigma[flip] = rng.uniform(cfg.sigma_min, cfg.sigma_max, int(flip.sum()))
        target = -1
        if len(copy_idx):
            cand = honest_like
            target = int(cand[np.argmax(last_incentive[V + cand])]) if last_incentive.any() else int(cand[0])

        for v in workers:
            for r in range(cfg.rounds_per_epoch):
                truth = float(rng.normal())
                vals = truth + sigma * rng.normal(size=M)
                t = rng.uniform(0.1, 0.9, M)
                vals[is_lazy] = 0.0
                t[is_lazy] = 0.05
                for g in sybil_groups:
                    vals[g] = vals[g[0]]
                    t[g] = t[g[0]] + 0.001 * np.arange(len(g))
                vals[is_sniper] = truth
                t[is_sniper] = 2.05
                if target >= 0:
                    if mech.commit_reveal_answers:
                        vals[copy_idx] = prev_answer[v]
                    else:
                        vals[copy_idx] = vals[target] + rng.normal(0.0, 0.005, len(copy_idx))
                    t[copy_idx] = min(0.99, t[target] + 0.02)
                    prev_answer[v] = vals[target]
                task = Task(validator=v, round=e * cfg.rounds_per_epoch + r, truth=truth)
                rew = np.asarray(mech.reward(task, Responses(miner_uids, vals, t)), dtype=float)
                rew = np.clip(np.nan_to_num(rew, nan=0.0), 0.0, None)
                scores[v] = a * rew + (1.0 - a) * scores[v]

        W = np.zeros((n, n))
        for v in workers:
            row = normalize(scores[v].copy())
            if pop.v_kind[v] == V_COLLUDER and len(ring_idx):
                boost = np.zeros(M)
                boost[ring_idx] = 1.0 / len(ring_idx)
                row = 0.5 * row + 0.5 * boost
            W[v, V:] = _quantize(row)
        for v in range(V):
            if pop.v_kind[v] != V_COPIER:
                continue
            src = W if lag == 0 else (hist[-lag] if len(hist) >= lag else None)
            if src is None:
                copied = np.ones(M)
            else:
                others = [u for u in range(V) if pop.v_kind[u] != V_COPIER]
                sw = stake[others] / stake[others].sum()
                copied = (row_normalize_rows(src[others, V:]) * sw[:, None]).sum(axis=0)
            W[v, V:] = _quantize(copied)
        res, state = epoch(stake, W, state, yp)
        hist.append(W.copy())
        last_incentive = res.incentive

        emis = res.server_emission + res.validator_emission
        a_uids = np.concatenate(
            [np.flatnonzero(v_actor == "attacker"), V + np.flatnonzero(m_actor == "attacker")]
        )
        t_uids = np.concatenate([np.flatnonzero(v_actor == "twin"), V + np.flatnonzero(m_actor == "twin")])
        out["ae"][e] = emis[a_uids].sum()
        out["te"][e] = emis[t_uids].sum()
        out["ap"][e] = out["ae"][e] - cost_att
        out["tp"][e] = out["te"][e] - cost_twin
        av = np.flatnonzero(v_actor == "attacker")
        tv = np.flatnonzero(v_actor == "twin")
        out["av"][e] = float(res.validator_trust[av].mean()) if len(av) else np.nan
        out["tv"][e] = float(res.validator_trust[tv].mean()) if len(tv) else np.nan
        out["cp"][e] = float(emis[V + crowd_m].mean() - cfg.miner_cost - cfg.registration_cost)

    return RunTrace(out["ap"], out["tp"], out["av"], out["tv"], out["ae"], out["te"], out["cp"])


def row_normalize_rows(m: F) -> F:
    s = m.sum(axis=1, keepdims=True)
    return np.divide(m, s, out=np.zeros_like(m), where=s != 0)
