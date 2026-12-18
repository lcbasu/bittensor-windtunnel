"""First patch: enforce the answer deadline. Everything else is unchanged."""

import numpy as np

from windtunnel import ChainConfig, Mechanism, Responses, Task


class DeadlineOracle(Mechanism):
    name = "deadline-oracle"
    description = "Naive oracle + answers after the deadline score 0. Yuma 2 defaults."
    chain = ChainConfig()

    def reward(self, task: Task, responses: Responses) -> np.ndarray:
        err = np.abs(responses.values - task.truth)
        on_time = responses.submitted_at <= task.deadline
        return np.where(on_time, 1.0 / (1.0 + err), 0.0)
