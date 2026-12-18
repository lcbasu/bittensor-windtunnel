"""Our Yuma port must reproduce subtensor's own epoch test vectors (see windtunnel.fidelity)."""

from __future__ import annotations

import numpy as np
import pytest

from windtunnel.fidelity import check_test_bonds, check_yuma3_kappa_moves_first
from windtunnel.yuma import YumaParams, YumaState, epoch, is_topk_nonzero, weighted_median_col


def test_bonds_yuma2_matches_subtensor() -> None:
    assert check_test_bonds() > 10


def test_yuma3_liquid_alpha_matches_subtensor() -> None:
    assert check_yuma3_kappa_moves_first() == 12


@pytest.mark.parametrize(
    ("stake", "col", "want"),
    [
        ([0.6, 0.4], [1.0, 0.0], 1.0),  # majority sets 1 -> consensus 1
        ([0.4, 0.6], [1.0, 0.0], 0.0),  # a minority alone cannot lift consensus
        ([0.3, 0.3, 0.4], [0.2, 0.5, 0.9], 0.5),
        ([1.0, 0.0], [0.7, 0.1], 0.7),  # zero-stake rows are ignored
    ],
)
def test_weighted_median_col(stake: list[float], col: list[float], want: float) -> None:
    out = weighted_median_col(np.array(stake), np.array(col)[:, None], 0.5)
    assert out[0] == pytest.approx(want)


def test_topk_never_permits_zero_stake() -> None:
    got = is_topk_nonzero(np.array([0.5, 0.0, 0.3, 0.2]), 3)
    assert got.tolist() == [True, False, True, True]
    got = is_topk_nonzero(np.array([0.5, 0.1, 0.3, 0.2]), 2)
    assert got.tolist() == [True, False, True, False]


def test_emission_split_is_half_half_when_weights_exist() -> None:
    n = 4
    stake = np.array([3, 1, 0, 0], dtype=float)
    p = YumaParams(max_allowed_validators=n)
    state = YumaState.empty(n)
    w = np.zeros((n, n))
    _, state = epoch(stake, w, state, p)
    w[0, 2:] = [1, 3]
    w[1, 2:] = [1, 3]
    res, _ = epoch(stake, w, state, p)
    assert res.server_emission.sum() == pytest.approx(0.5)
    assert res.validator_emission.sum() == pytest.approx(0.5)
    np.testing.assert_allclose(res.server_emission[2:], [0.125, 0.375])


def test_no_weights_pays_validators_by_stake() -> None:
    n = 3
    stake = np.array([1, 3, 0], dtype=float)
    p = YumaParams(max_allowed_validators=n)
    state = YumaState.empty(n)
    _, state = epoch(stake, np.zeros((n, n)), state, p)
    res, _ = epoch(stake, np.zeros((n, n)), state, p)
    np.testing.assert_allclose(res.validator_emission, [0.25, 0.75, 0.0])
    assert res.server_emission.sum() == 0.0


def test_minority_cannot_capture_incentive() -> None:
    """A 40%-stake validator voting for its own miner is clipped to the majority's consensus (0)."""
    n = 4
    stake = np.array([6, 4, 0, 0], dtype=float)
    p = YumaParams(max_allowed_validators=n)
    state = YumaState.empty(n)
    _, state = epoch(stake, np.zeros((n, n)), state, p)
    w = np.zeros((n, n))
    w[0, 2] = 1.0  # majority -> miner 2
    w[1, 3] = 1.0  # minority -> miner 3
    res, _ = epoch(stake, w, state, p)
    assert res.incentive[3] == 0.0
    assert res.incentive[2] == pytest.approx(1.0)
    assert res.validator_trust[1] == 0.0
