"""A float64 port of Bittensor's Yuma Consensus epoch.

Source of truth: opentensor/subtensor tag ``v508`` (commit 2ef149c0960e9e5495af2833b35574cb4e69ee8a),
``pallets/subtensor/src/epoch/run_epoch.rs::epoch_dense_mechanism`` and ``epoch/math.rs``.
Both bond paths are ported:

* Yuma 2 ("original Yuma", ``Yuma3On = false``): bonds are a stake-weighted EMA of
  ``ΔB = W ∘ S`` (column normalised), dividends ``d_i = Σ_j B_ij I_j``.
* Yuma 3 (``Yuma3On = true``): bonds are a per-validator EMA of weights, optionally with
  Liquid Alpha (a sigmoid-chosen EMA rate per validator-miner pair), dividends
  ``d_i = S_i Σ_j B̂_ij I_j``.

What is deliberately *not* modelled (documented in the README): I32F32 fixed-point rounding
(we use float64; storage is still quantised to u16 like the chain), registration/outdated-weight
masks (the simulated population never re-registers), the activity cutoff, the minimum
stake threshold (0 by default) and the coinbase step after the epoch (owner cut, childkeys,
validator take). Outputs are the epoch's ``server_emission`` and ``validator_emission``.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Literal

import numpy as np
from numpy.typing import NDArray

U16_MAX = 65535
F = NDArray[np.float64]
B = NDArray[np.bool_]
I = NDArray[np.int64]  # noqa: E741


@dataclass(frozen=True)
class YumaParams:
    """Subnet hyperparameters that the epoch reads. Defaults are the chain defaults at v508."""

    kappa_u16: int = 32_767  # runtime SubtensorInitialKappa (0.5)
    bonds_moving_average: int = 900_000  # runtime SubtensorInitialBondsMovingAverage -> alpha 0.1
    bonds_penalty_u16: int = U16_MAX  # runtime SubtensorInitialBondsPenalty
    yuma3: bool = False  # DefaultYuma3
    liquid_alpha: bool = False  # DefaultLiquidAlpha
    alpha_low: float = 45_875 / U16_MAX  # DefaultAlphaValues (u16 pair)
    alpha_high: float = 58_982 / U16_MAX
    alpha_sigmoid_steepness: float = 1000.0  # SubtensorInitialAlphaSigmoidSteepness
    consensus_mode: Literal["auto", "current", "previous"] = "auto"  # DefaultConsensusMode
    max_allowed_validators: int = 128  # SubtensorInitialMaxAllowedValidators

    @property
    def kappa(self) -> float:
        return self.kappa_u16 / U16_MAX

    @property
    def bonds_penalty(self) -> float:
        return self.bonds_penalty_u16 / U16_MAX

    def with_(self, **kw: object) -> YumaParams:
        return replace(self, **kw)  # type: ignore[arg-type]


@dataclass
class YumaState:
    """What the chain carries between epochs for one subnet."""

    n: int
    bonds_u16: I = field(default_factory=lambda: np.zeros((0, 0), dtype=np.int64))
    permits: B = field(default_factory=lambda: np.zeros(0, dtype=np.bool_))
    consensus_u16: I = field(default_factory=lambda: np.zeros(0, dtype=np.int64))

    @classmethod
    def empty(cls, n: int) -> YumaState:
        return cls(
            n=n,
            bonds_u16=np.zeros((n, n), dtype=np.int64),
            permits=np.zeros(n, dtype=np.bool_),
            consensus_u16=np.zeros(0, dtype=np.int64),
        )


@dataclass(frozen=True)
class EpochResult:
    stake: F
    active_stake: F
    weights: F
    consensus: F
    clipped_weights: F
    validator_trust: F
    incentive: F
    dividends: F
    ema_bonds: F
    server_emission: F
    validator_emission: F
    new_permits: B


# ---------------------------------------------------------------------------- math.rs helpers


def normalize(x: F) -> F:
    s = float(x.sum())
    return x / s if s != 0.0 else x.copy()


def col_normalize(m: F) -> F:
    s = m.sum(axis=0)
    out = m.copy()
    nz = s != 0.0
    out[:, nz] = m[:, nz] / s[nz]
    return out


def row_normalize(m: F) -> F:
    s = m.sum(axis=1)
    out = m.copy()
    nz = s != 0.0
    out[nz, :] = m[nz, :] / s[nz, None]
    return out


def col_max_upscale(m: F) -> F:
    mx = m.max(axis=0) if m.size else np.zeros(0)
    out = m.copy()
    nz = mx != 0.0
    out[:, nz] = m[:, nz] / mx[nz]
    return out


def is_topk_nonzero(v: F, k: int) -> B:
    """math.rs::is_topk_nonzero: stable ascending sort, drop the lowest n-k, never permit 0."""
    n = len(v)
    result: B = np.asarray(v != 0.0, dtype=np.bool_)
    if n < k:
        return result
    order = np.argsort(v, kind="stable")
    result[order[: max(0, n - k)]] = False
    return result


def weighted_median(stake: list[float], score: list[float], minority: float, lo: float, hi: float) -> float:
    """Line-for-line port of math.rs::weighted_median (pivot = middle of the current partition)."""
    cur = list(range(len(stake)))
    limit = len(cur)
    it = 0
    while True:
        n = len(cur)
        if n == 0:
            return 0.0
        if n == 1:
            return score[cur[0]]
        pivot = score[cur[n // 2]]
        lower: list[int] = []
        upper: list[int] = []
        lo_s = 0.0
        hi_s = 0.0
        for i in cur:
            s = score[i]
            if s == pivot:
                continue
            if s < pivot:
                lo_s += stake[i]
                lower.append(i)
            else:
                hi_s += stake[i]
                upper.append(i)
        if minority < lo + lo_s and lower:
            cur = lower
            hi = lo + lo_s
        elif hi - hi_s <= minority and upper:
            cur = upper
            lo = hi - hi_s
        else:
            return pivot
        it += 1
        if it > limit:
            return 0.0


def weighted_median_col(stake: F, score: F, majority: float) -> F:
    """math.rs::weighted_median_col: stake-weighted kappa-quantile of each column."""
    rows = np.flatnonzero(stake > 0.0)
    cols = score.shape[1]
    out = np.zeros(cols)
    if len(rows) == 0:
        return out
    use_stake = normalize(stake[rows].astype(np.float64))
    stake_list = use_stake.tolist()
    stake_sum = float(use_stake.sum())
    minority = stake_sum - majority
    sub = score[rows, :]
    for c in range(cols):
        col = sub[:, c]
        if not col.any():
            continue  # all-zero column: the median is exactly 0
        out[c] = weighted_median(stake_list, col.tolist(), minority, 0.0, stake_sum)
    return out


def alpha_sigmoid(
    consensus: F, weight: F, bond: F, alpha_low: float, alpha_high: float, steepness: float
) -> F:
    """run_epoch.rs::alpha_sigmoid, broadcast over a matrix."""
    diff_buy = np.clip(weight - consensus, 0.0, 1.0)
    diff_sell = np.clip(bond - weight, 0.0, 1.0)
    combined = np.where(weight >= bond, diff_buy, diff_sell)
    sig = 1.0 / (1.0 + np.exp((steepness / -100.0) * (combined - 0.5)))
    alpha = alpha_low + sig * (alpha_high - alpha_low)
    return np.clip(alpha, alpha_low, alpha_high)


def to_u16_floor(x: F) -> I:
    """math.rs::fixed_proportion_to_u16 (I32F32 -> u16 truncates toward zero, saturating)."""
    return np.clip(np.floor(x * U16_MAX + 1e-9), 0, U16_MAX).astype(np.int64)


# ---------------------------------------------------------------------------- the epoch


def epoch(
    stake_raw: F,
    weights_raw: F,
    state: YumaState,
    params: YumaParams,
    *,
    active: B | None = None,
    emission: float = 1.0,
) -> tuple[EpochResult, YumaState]:
    """Run one Yuma epoch.

    ``weights_raw[i, j]`` is what validator ``i`` last set for uid ``j`` (any non-negative scale,
    typically u16 as stored on chain). Rows are normalised inside, exactly as the chain does.
    Returns the epoch outputs and the next chain state (bonds, permits, consensus).
    """
    n = len(stake_raw)
    assert weights_raw.shape == (n, n), "weights must be n x n"
    active_mask = np.ones(n, dtype=np.bool_) if active is None else active

    # == Stake ==
    stake = normalize(np.asarray(stake_raw, dtype=np.float64))

    # == Validator permits == (this epoch uses the permits stored by the previous one)
    permits = state.permits if len(state.permits) == n else np.zeros(n, dtype=np.bool_)
    new_permits = is_topk_nonzero(stake, params.max_allowed_validators)

    # == Active stake ==
    active_stake = stake.copy()
    active_stake[~active_mask] = 0.0
    active_stake[~permits] = 0.0
    active_stake = normalize(active_stake)

    # == Weights ==
    w = np.asarray(weights_raw, dtype=np.float64).copy()
    w[~permits, :] = 0.0
    np.fill_diagonal(w, 0.0)  # run_epoch.rs masks the diagonal unconditionally after the owner pass
    w = row_normalize(w)

    # == Consensus, validator trust ==
    consensus = weighted_median_col(active_stake, w, params.kappa)
    clipped = np.minimum(w, consensus[None, :])
    validator_trust = clipped.sum(axis=1)

    # == Ranks, incentive ==
    ranks = clipped.T @ active_stake
    incentive = normalize(ranks)

    # == Bonds and dividends ==
    pen = params.bonds_penalty
    if pen == 0.0:
        w_bonds = w
    elif pen == 1.0:
        w_bonds = clipped
    else:
        w_bonds = w + pen * (clipped - w)

    bonds_prev = state.bonds_u16.astype(np.float64)
    if bonds_prev.shape != (n, n):
        bonds_prev = np.zeros((n, n))
    bma_alpha = 1.0 - params.bonds_moving_average / 1_000_000

    if params.yuma3:
        bonds = bonds_prev / U16_MAX  # get_bonds_fixed_proportion
        ema_bonds: F | None = None
        if params.liquid_alpha:
            use_prev = {
                "current": False,
                "previous": True,
                "auto": params.bonds_penalty_u16 == U16_MAX,
            }[params.consensus_mode]
            selected = consensus
            if use_prev and len(state.consensus_u16) > 0:
                prev = state.consensus_u16.astype(np.float64) / U16_MAX
                selected = np.zeros(n)
                k = min(n, len(prev))
                selected[:k] = prev[:k]
            if selected.any():
                alphas = alpha_sigmoid(
                    selected[None, :],
                    w_bonds,
                    bonds,
                    params.alpha_low,
                    params.alpha_high,
                    params.alpha_sigmoid_steepness,
                )
                ema_bonds = np.minimum((1.0 - alphas) * bonds + np.maximum(alphas * w_bonds, 0.0), 1.0)
        if ema_bonds is None:
            ema_bonds = bma_alpha * w_bonds + (1.0 - bma_alpha) * bonds
        ema_norm = col_normalize(ema_bonds)
        total_bonds_per_validator = (ema_norm * incentive[None, :]).sum(axis=1)
        dividends = normalize(total_bonds_per_validator * active_stake)
        stored = ema_bonds
    else:
        bonds = col_normalize(bonds_prev)
        delta = col_normalize(w_bonds * active_stake[:, None])
        ema_bonds = col_normalize(bma_alpha * delta + (1.0 - bma_alpha) * bonds)
        dividends = normalize(ema_bonds @ incentive)
        stored = col_max_upscale(ema_bonds)

    # == Emission ==
    combined = incentive + dividends
    total = float(combined.sum())
    if total != 0.0:
        server = incentive / total
        validator = dividends / total
    else:
        server = np.zeros(n)
        validator = stake.copy() if not active_stake.any() else active_stake.copy()

    # == Storage ==
    new_bonds = state.bonds_u16.copy() if state.bonds_u16.shape == (n, n) else np.zeros((n, n), np.int64)
    stored_u16 = to_u16_floor(stored)
    for i in range(n):
        if new_permits[i]:
            new_bonds[i, :] = stored_u16[i, :]
        elif permits[i]:
            new_bonds[i, :] = 0
    next_state = YumaState(
        n=n, bonds_u16=new_bonds, permits=new_permits.copy(), consensus_u16=to_u16_floor(consensus)
    )
    result = EpochResult(
        stake=stake,
        active_stake=active_stake,
        weights=w,
        consensus=consensus,
        clipped_weights=clipped,
        validator_trust=validator_trust,
        incentive=incentive,
        dividends=dividends,
        ema_bonds=ema_bonds,
        server_emission=server * emission,
        validator_emission=validator * emission,
        new_permits=new_permits,
    )
    return result, next_state
