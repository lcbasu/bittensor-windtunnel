"""A deliberately vulnerable prediction subnet (do not ship this).

Validators score every answer they receive, whenever it arrives, by closeness to the
revealed truth, and each hotkey is rewarded on its own. Chain: Yuma 2 defaults.
"""

import numpy as np

from windtunnel import ChainConfig, Mechanism, Responses, Task


class NaiveOracle(Mechanism):
    name = "naive-oracle"
    description = "Soft closeness reward, no deadline check, no duplicate handling. Yuma 2 defaults."
    chain = ChainConfig()

    def reward(self, task: Task, responses: Responses) -> np.ndarray:
        err = np.abs(responses.values - task.truth)
        return 1.0 / (1.0 + err)
