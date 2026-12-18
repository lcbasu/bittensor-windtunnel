"""The interface a subnet team implements: how a validator turns miner answers into rewards.

A ``Mechanism`` is the reward half of a validator's ``forward()`` loop plus the chain
hyperparameters the subnet runs with. Windtunnel calls ``reward`` once per validator task,
keeps a moving average of rewards per miner exactly like the subnet template
(``moving_average_alpha = 0.1``), sets weights from it every tempo, and runs Yuma.
"""

from __future__ import annotations

import importlib
import importlib.util
import sys
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from windtunnel.yuma import YumaParams


@dataclass(frozen=True)
class Task:
    """One validator query. Times are in units of the answer deadline (deadline = 1.0)."""

    validator: int
    round: int
    truth: float  # revealed at ``reveal_time``; the validator scores after reveal
    deadline: float = 1.0
    reveal_time: float = 2.0


@dataclass(frozen=True)
class Responses:
    """All answers to one task, one entry per miner uid (NaN value = no answer)."""

    uids: NDArray[np.int64]
    values: NDArray[np.float64]
    submitted_at: NDArray[np.float64]


@dataclass(frozen=True)
class ChainConfig:
    """Hyperparameters and chain features the subnet owner picks."""

    yuma: YumaParams = field(default_factory=YumaParams)
    commit_reveal_weights: bool = False
    reveal_period_epochs: int = 1

    def describe(self) -> str:
        y = self.yuma
        parts = ["Yuma 3" if y.yuma3 else "Yuma 2"]
        if y.yuma3 and y.liquid_alpha:
            parts.append("liquid alpha")
        parts.append(f"bonds MA {y.bonds_moving_average:,}")
        rp = self.reveal_period_epochs
        parts.append(
            f"commit-reveal {rp} tempo{'s' if rp != 1 else ''}"
            if self.commit_reveal_weights
            else "no commit-reveal"
        )
        return ", ".join(parts)


class Mechanism(ABC):
    """Subclass this. ``reward`` must return one non-negative float per response."""

    name: str = "unnamed"
    description: str = ""
    #: If True, miners commit answers before the deadline and reveal after it, so nobody can
    #: read a peer's answer in time to copy it (the world enforces this, not ``reward``).
    commit_reveal_answers: bool = False
    chain: ChainConfig = ChainConfig()
    #: Override the validator's score moving average (subnet template default 0.1 per task).
    moving_average_alpha: float | None = None

    @abstractmethod
    def reward(self, task: Task, responses: Responses) -> NDArray[np.float64]: ...


def load_mechanism(spec: str) -> Mechanism:
    """Load ``path/to/file.py:ClassName`` or ``package.module:ClassName``."""
    if ":" not in spec:
        raise ValueError(f"mechanism spec must look like file.py:ClassName, got {spec!r}")
    target, cls_name = spec.rsplit(":", 1)
    if target.endswith(".py"):
        path = Path(target).resolve()
        if not path.exists():
            raise FileNotFoundError(path)
        mod_name = f"windtunnel_user_{path.stem}_{abs(hash(str(path)))}"
        loader_spec = importlib.util.spec_from_file_location(mod_name, path)
        if loader_spec is None or loader_spec.loader is None:
            raise ImportError(f"cannot load {path}")
        module = importlib.util.module_from_spec(loader_spec)
        sys.modules[mod_name] = module
        loader_spec.loader.exec_module(module)
    else:
        module = importlib.import_module(target)
    cls = getattr(module, cls_name)
    obj = cls()
    if not isinstance(obj, Mechanism):
        raise TypeError(f"{spec} is not a windtunnel.Mechanism subclass")
    return obj
