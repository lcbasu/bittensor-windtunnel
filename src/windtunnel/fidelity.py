"""Fidelity checks: the Yuma port must reproduce subtensor's own epoch test vectors.

Vectors are copied from opentensor/subtensor tag v508 (commit 2ef149c),
``pallets/subtensor/src/tests/epoch.rs``: ``test_bonds`` (Yuma 2) and
``test_yuma_3_kappa_moves_first`` (Yuma 3 + liquid alpha). ``windtunnel verify`` runs them.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np

from windtunnel.yuma import U16_MAX, YumaParams, YumaState, epoch

SOURCE = "opentensor/subtensor v508 pallets/subtensor/src/tests/epoch.rs"


def _close(got: list[int], want: list[int], tol: int) -> bool:
    return all(abs(a - b) <= tol for a, b in zip(got, want, strict=True))


def check_test_bonds() -> int:
    """Returns the number of assertions checked; raises AssertionError on a mismatch."""
    n, checks = 8, 0
    stake = np.array([1, 2, 3, 4, 0, 0, 0, 0], dtype=float)
    p = YumaParams(bonds_penalty_u16=U16_MAX, max_allowed_validators=n)
    state = YumaState.empty(n)
    w = np.zeros((n, n))
    _, state = epoch(stake, w, state, p)
    row = [U16_MAX // 4, U16_MAX // 2, (U16_MAX // 4) * 3, U16_MAX]
    for v in range(4):
        w[v, 4:] = row
    res, state = epoch(stake, w, state, p)
    assert state.bonds_u16[:4, 4].tolist() == [16383, 32767, 49151, 65535]
    np.testing.assert_allclose(res.dividends[:4], [0.1, 0.2, 0.3, 0.4], atol=1e-6)
    np.testing.assert_allclose(
        res.server_emission[4:], [0.049998779, 0.1000006103, 0.1499963375, 0.2000042726], atol=1e-6
    )
    checks += 3
    for uid, col, want in [
        (0, 4, [14582, 32767, 49151, 65535]),
        (1, 4, [12603, 28321, 49151, 65535]),
        (2, 7, [12602, 28320, 49150, 65535]),
    ]:
        w[uid, :] = 0
        w[uid, uid] = U16_MAX
        res, state = epoch(stake, w, state, p)
        got = state.bonds_u16[:4, col].tolist()
        assert _close(got, want, 1), (got, want)
        checks += 1
    np.testing.assert_allclose(res.validator_emission[:4], [0.1, 0.2, 0.3, 0.4], atol=1e-6)
    checks += 1
    w[2, :] = 0
    w[2, 7] = U16_MAX
    for want in ([10951, 24609, 49150, 65535], [9559, 21482, 49150, 65535], [8376, 18824, 49150, 65535]):
        res, state = epoch(stake, w, state, p)
        got = state.bonds_u16[:4, 7].tolist()
        assert _close(got, want, 2), (got, want)
        np.testing.assert_allclose(res.incentive[7], 1.0, atol=1e-9)
        checks += 2
    np.testing.assert_allclose(
        res.dividends[:4], [0.0590361361, 0.1326722752, 0.3464062694, 0.4618853189], atol=2e-4
    )
    return checks + 1


def check_yuma3_kappa_moves_first() -> int:
    n = 5
    stake = np.array([8, 1, 1, 0, 0], dtype=float)
    p = YumaParams(
        yuma3=True,
        liquid_alpha=True,
        alpha_low=0.1,
        alpha_high=0.3,
        alpha_sigmoid_steepness=1000,
        bonds_penalty_u16=0,
        bonds_moving_average=975_000,
        kappa_u16=U16_MAX // 2,
        max_allowed_validators=3,
    )
    state = YumaState.empty(n)
    _, state = epoch(stake, np.zeros((n, n)), state, p)
    target_bonds = [
        [[0.1013, 0.0000], [0.1013, 0.0000], [0.1013, 0.0000]],
        [[0.0908, 0.1013], [0.3697, 0.0000], [0.3697, 0.0000]],
        [[0.0815, 0.1924], [0.3170, 0.1013], [0.5580, 0.0000]],
        [[0.0731, 0.2742], [0.2765, 0.1924], [0.4306, 0.1013]],
        [[0.0656, 0.3478], [0.2435, 0.2742], [0.3589, 0.1924]],
        [[0.0588, 0.4139], [0.2157, 0.3478], [0.3089, 0.2742]],
    ]
    target_div = [
        [0.8000, 0.1000, 0.1000],
        [1.0000, 0.0000, 0.0000],
        [0.9382, 0.0618, 0.0000],
        [0.8819, 0.0773, 0.0407],
        [0.8564, 0.0844, 0.0592],
        [0.8418, 0.0884, 0.0697],
    ]
    a, b = [U16_MAX, 0], [0, U16_MAX]
    plan = {0: [a, a, a], 1: [b, a, a], 2: [b, b, a], 3: [b, b, b]}
    w = np.zeros((n, n))
    checks = 0
    for e in range(6):
        for v, row in enumerate(plan.get(e, [])):
            w[v, 3:] = row
        res, state = epoch(stake, w, state, p)
        np.testing.assert_allclose(state.bonds_u16[:3, 3:] / U16_MAX, target_bonds[e], atol=1e-3)
        np.testing.assert_allclose(res.dividends[:3], target_div[e], atol=1e-3)
        checks += 2
    return checks


CHECKS: list[tuple[str, str, Callable[[], int]]] = [
    ("test_bonds", "Yuma 2, bonds penalty 1, 8 epochs", check_test_bonds),
    ("test_yuma_3_kappa_moves_first", "Yuma 3 + liquid alpha, 6 epochs", check_yuma3_kappa_moves_first),
]
