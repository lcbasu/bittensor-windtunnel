"""The fixed prediction subnet.

* Answers are committed before the deadline and revealed after it, so they cannot be copied
  in time, and late answers score 0.
* The reward is sharp (Gaussian in the error), so a no-effort answer earns almost nothing.
* Identical answers share one reward, so extra hotkeys that echo
  one model add nothing.
* Chain: Yuma 3 with liquid alpha and commit-reveal weights with a 6-tempo reveal period.
  Windtunnel showed a 1-tempo reveal still lets a weight copier out-earn an honest validator
  in this subnet (+12%); at 6 tempos the edge falls inside the 5% tolerance.
"""

import numpy as np

from windtunnel import ChainConfig, Mechanism, Responses, Task, YumaParams

SCALE = 0.25


class HardenedOracle(Mechanism):
    name = "hardened-oracle"
    description = (
        "Commit-reveal answers, deadline, sharp reward, duplicates share one reward. "
        "Yuma 3 + liquid alpha, 6-tempo commit-reveal."
    )
    commit_reveal_answers = True
    chain = ChainConfig(
        yuma=YumaParams(yuma3=True, liquid_alpha=True),
        commit_reveal_weights=True,
        reveal_period_epochs=6,
    )

    def reward(self, task: Task, responses: Responses) -> np.ndarray:
        v = responses.values
        err = np.abs(v - task.truth)
        r = np.exp(-0.5 * (err / SCALE) ** 2)
        r[responses.submitted_at > task.deadline] = 0.0
        r[~np.isfinite(v)] = 0.0
        # identical answers share one reward (so echoing one model from many hotkeys adds nothing)
        _, inverse, counts = np.unique(np.round(v, 9), return_inverse=True, return_counts=True)
        return r / counts[inverse]
