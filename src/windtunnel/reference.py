"""The reference validator used when a real subnet is simulated without its own reward code.

A subnet's scoring code runs off chain, so ``windtunnel import`` cannot read it. To isolate the
on-chain layer (Yuma version, commit-reveal, bonds, stake distribution), real-subnet runs hold
the reward fixed at this hardened reference: commit-reveal answers, a deadline, a sharp
reward, and identical answers sharing one reward. It is the same logic as
``examples/mechanisms/hardened.py``. Pass your own mechanism to replace it.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

from windtunnel.mechanism import Mechanism, Responses, Task

SCALE = 0.25


class ReferenceValidator(Mechanism):
    name = "reference-validator"
    description = (
        "Hardened reference reward (commit-reveal answers, deadline, sharp reward, duplicates "
        "share one reward). Chain comes from the scenario."
    )
    commit_reveal_answers = True

    def reward(self, task: Task, responses: Responses) -> NDArray[np.float64]:
        v = responses.values
        err = np.abs(v - task.truth)
        r = np.exp(-0.5 * (err / SCALE) ** 2)
        r[responses.submitted_at > task.deadline] = 0.0
        r[~np.isfinite(v)] = 0.0
        _, inverse, counts = np.unique(np.round(v, 9), return_inverse=True, return_counts=True)
        out: NDArray[np.float64] = r / counts[inverse]
        return out


REFERENCE_SPEC = "windtunnel.reference:ReferenceValidator"
