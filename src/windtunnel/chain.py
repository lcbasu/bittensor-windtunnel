"""Real subnets as scenarios: read a live subnet (read-only), cache it, and simulate it.

``fetch_snapshot`` uses the public ``bittensor`` SDK (optional extra ``windtunnel[chain]``) to
read one subnet's hyperparameters, metagraph (stake, validator permits, incentive) and weight
matrix from a public RPC endpoint. No wallet, no keys, no signing: only chain reads.

The result is a plain JSON snapshot, so everything downstream (``Scenario``, tests, CI, the
report) runs offline from the cached file and never needs the SDK or the network.

How a snapshot becomes a scenario (``Scenario.from_snapshot``):

* **Chain.** Yuma version, liquid alpha and its bounds, kappa, the bonds moving average,
  commit-reveal and its reveal period, and ``max_validators`` come straight from the subnet's
  hyperparameters. They replace the mechanism's own ``ChainConfig``.
* **Validators.** The crowd validators are the subnet's real permitted validators that set
  weights inside the activity cutoff, with their real stake shares.
* **Attacker resources.** The attacker (and its honest twin) get the median stake share of
  those validators, so neither is a whale.
* **Miners.** The crowd miners are the uids the validators actually weight (the owner's own
  uid, which subnets commonly use to burn emission, is excluded). Miner quality follows the
  real consensus ranking: the most-weighted miner gets the sharpest model.

The subnet's own off-chain scoring code is not on chain, so it cannot be imported. A scenario
fixes the chain layer and the population; the reward logic comes from whichever ``Mechanism``
you run it with.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import numpy as np

from windtunnel.mechanism import ChainConfig
from windtunnel.sim import HONEST, V_HONEST, Population, SimConfig
from windtunnel.yuma import U16_MAX, YumaParams, YumaState, epoch

SCHEMA = "windtunnel.snapshot/1"

F = np.ndarray


class ChainUnavailable(RuntimeError):
    """The optional ``bittensor`` SDK is not installed or the endpoint cannot be reached."""


# ---------------------------------------------------------------------------------- fetching


def fetch_snapshot(netuid: int, network: str = "finney") -> dict[str, Any]:
    """Read one subnet from the chain. Read-only: no wallet, no keys, no extrinsics."""
    try:
        import bittensor as bt
    except ImportError as e:  # pragma: no cover - depends on the optional extra
        raise ChainUnavailable(
            "windtunnel import needs the optional bittensor SDK: "
            "pip install 'bittensor-windtunnel[chain]'  (or: uv sync --extra chain)"
        ) from e

    sub = bt.Subtensor(network)
    try:
        hp = sub.read("subnet_hyperparameters", netuid=netuid)
        if not hp:
            raise ChainUnavailable(f"subnet {netuid} does not exist on {network}")
        mg = sub.subnets.metagraph(netuid, commitments=False)
        if mg is None:
            raise ChainUnavailable(f"subnet {netuid} has no metagraph on {network}")
        weights = sub.read("weights", netuid=netuid)
    finally:
        close = getattr(sub, "close", None)
        if callable(close):
            close()

    owner_uid = next((n.uid for n in mg.neurons if n.hotkey == mg.owner_hotkey), None)
    return {
        "schema": SCHEMA,
        "network": network,
        "netuid": netuid,
        "name": mg.name,
        "block": int(mg.block),
        "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source": f"bittensor {getattr(bt, '__version__', '?')} (read-only RPC)",
        "tempo": int(mg.tempo),
        "owner_uid": owner_uid,
        "hyperparameters": {k: _jsonable(v) for k, v in hp.items()},
        "neurons": [
            {
                "uid": int(n.uid),
                "validator_permit": bool(n.validator_permit),
                "last_update": int(n.last_update),
                "stake": round(n.total_stake.rao / 1e9, 6),  # alpha + weighted root TAO, as the epoch sees it
                "incentive": round(float(n.incentive), 9),
                "dividends": round(float(n.dividends), 9),
                "consensus": round(float(n.consensus), 9),
            }
            for n in mg.neurons
        ],
        "weights": {
            str(v): {str(m): round(float(x), 9) for m, x in row.items() if x > 0}
            for v, row in weights.items()
            if row
        },
    }


def _jsonable(v: Any) -> Any:
    if isinstance(v, bool | int | float | str) or v is None:
        return v
    return str(v)


def save_snapshot(snap: dict[str, Any], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(snap, indent=1, sort_keys=False) + "\n")
    return path


def load_snapshot(path: str | Path) -> dict[str, Any]:
    snap: dict[str, Any] = json.loads(Path(path).read_text())
    if snap.get("schema") != SCHEMA:
        raise ValueError(f"{path}: not a windtunnel snapshot (schema {snap.get('schema')!r})")
    return snap


# ---------------------------------------------------------------------------------- scenario


def chain_config(hp: dict[str, Any]) -> ChainConfig:
    """Map raw on-chain hyperparameters onto the Yuma port's parameters."""
    base = YumaParams()
    yuma = replace(
        base,
        kappa_u16=int(hp.get("kappa", base.kappa_u16)),
        bonds_moving_average=int(hp.get("bonds_moving_avg", base.bonds_moving_average)),
        bonds_penalty_u16=int(hp.get("bonds_penalty", base.bonds_penalty_u16)),
        yuma3=int(hp.get("yuma_version", 2)) == 3,
        liquid_alpha=bool(hp.get("liquid_alpha_enabled", False)),
        alpha_low=int(hp.get("alpha_low", round(base.alpha_low * U16_MAX))) / U16_MAX,
        alpha_high=int(hp.get("alpha_high", round(base.alpha_high * U16_MAX))) / U16_MAX,
        alpha_sigmoid_steepness=float(hp.get("alpha_sigmoid_steepness", base.alpha_sigmoid_steepness)),
        max_allowed_validators=int(hp.get("max_validators", base.max_allowed_validators)),
    )
    return ChainConfig(
        yuma=yuma,
        commit_reveal_weights=bool(hp.get("commit_reveal_weights_enabled", False)),
        reveal_period_epochs=max(1, int(hp.get("commit_reveal_period", 1))),
    )


@dataclass(frozen=True)
class Replay:
    """The subnet's own weights and stake run through the Yuma port, against the chain."""

    miners: int
    correlation: float  # Pearson r, Windtunnel incentive vs on-chain incentive, over miner uids
    max_abs_diff: float
    top_match: bool  # same top-incentive uid


@dataclass(frozen=True)
class Scenario:
    name: str
    netuid: int
    network: str
    block: int
    chain: ChainConfig
    validator_stakes: tuple[float, ...]  # real stake shares of the active weight-setting validators
    miner_sigmas: tuple[float, ...]  # crowd miner noise, ordered by real consensus rank
    attacker_stake: float
    notes: dict[str, Any] = field(default_factory=dict)

    @property
    def label(self) -> str:
        return f"SN{self.netuid} {self.name}".strip()

    @classmethod
    def from_snapshot(cls, snap: dict[str, Any], max_miners: int = 64) -> Scenario:
        hp = snap["hyperparameters"]
        neurons = {int(n["uid"]): n for n in snap["neurons"]}
        weights = {int(v): {int(m): float(x) for m, x in row.items()} for v, row in snap["weights"].items()}
        validators = active_validators(snap)
        if not validators:
            raise ValueError(f"SN{snap['netuid']}: no permitted validator has set weights recently")
        stake = np.array([neurons[v]["stake"] for v in validators], dtype=float)
        shares = stake / stake.sum() if stake.sum() > 0 else np.full(len(stake), 1 / len(stake))

        # Real consensus ranking of miners: stake-weighted mean of the validators' weight rows.
        owner = snap.get("owner_uid")
        score: dict[int, float] = {}
        for s, v in zip(shares, validators, strict=True):
            for m, x in weights[v].items():
                if m in validators or m == owner:
                    continue
                score[m] = score.get(m, 0.0) + float(s) * x
        ranked = [m for m, x in sorted(score.items(), key=lambda kv: -kv[1]) if x > 0][:max_miners]
        burn = 0.0
        if owner is not None:
            burn = float(sum(s * weights[v].get(owner, 0.0) for s, v in zip(shares, validators, strict=True)))
        return cls(
            name=str(snap.get("name") or ""),
            netuid=int(snap["netuid"]),
            network=str(snap["network"]),
            block=int(snap["block"]),
            chain=chain_config(hp),
            validator_stakes=tuple(float(x) for x in shares),
            miner_sigmas=tuple(_rank_sigmas(len(ranked))),
            attacker_stake=float(np.median(shares)),
            notes={
                "validators_with_permit": sum(bool(n["validator_permit"]) for n in snap["neurons"]),
                "active_weight_setters": len(validators),
                "miners_weighted": len(score),
                "miners_simulated": len(ranked),
                "top_validator_share": round(float(shares.max()), 4),
                "owner_burn_share": round(burn, 4),
                "tempo": snap.get("tempo"),
            },
        )

    def population(self, cfg: SimConfig, rng: np.random.Generator) -> Population:
        """Honest crowd with the real stake shares and the real miner ranking."""
        del rng  # deterministic: the crowd is the real subnet
        pop = Population()
        room = 1.0 - 2 * cfg.attacker_stake
        for s in self.validator_stakes:
            pop.add_validator(V_HONEST, s * room, "crowd")
        for sig in self.miner_sigmas:
            pop.add_miner(HONEST, sig, "crowd", drifts=True)
        return pop

    def sim_config(self, cfg: SimConfig) -> SimConfig:
        """Fit ``cfg`` to the real subnet, keeping every cost at the same share of an honest
        participant's expected revenue as in ``cfg``'s synthetic world.

        Costs in ``cfg`` are shares of one tempo's emission, calibrated for ``cfg.miners``
        miners and an attacker with ``cfg.attacker_stake``. A real subnet has a different miner
        count and the attacker gets the median real stake, so miner costs scale with
        ``cfg.miners / miners`` and validator costs with ``attacker_stake / cfg.attacker_stake``.
        Without this, a subnet with many miners or small validators would look "gameable" only
        because honest work stops covering a fixed cost.
        """
        m, a = len(self.miner_sigmas), round(self.attacker_stake, 6)
        km = cfg.miners / max(1, m)
        kv = a / cfg.attacker_stake
        return replace(
            cfg,
            validators=len(self.validator_stakes),
            miners=m,
            attacker_stake=a,
            miner_cost=round(cfg.miner_cost * km, 8),
            registration_cost=round(cfg.registration_cost * km, 8),
            validator_cost=round(cfg.validator_cost * kv, 8),
        )

    def with_reveal_period(self, epochs: int) -> Scenario:
        """The same subnet with commit-reveal weights at ``epochs`` tempos (0 = off)."""
        chain = replace(self.chain, commit_reveal_weights=epochs > 0, reveal_period_epochs=max(1, epochs))
        return replace(self, chain=chain)

    @property
    def reveal_period(self) -> int:
        return self.chain.reveal_period_epochs if self.chain.commit_reveal_weights else 0

    def describe(self) -> str:
        n = self.notes
        return (
            f"{self.label} @ block {self.block:,} ({self.network}): "
            f"{n['active_weight_setters']} weight-setting validators "
            f"(largest {n['top_validator_share'] * 100:.0f}% of stake), "
            f"{n['miners_simulated']} miners; {self.chain.describe()}"
        )


def _rank_sigmas(k: int, lo: float = 0.1, hi: float = 0.8) -> list[float]:
    if k <= 0:
        return []
    if k == 1:
        return [lo]
    return [round(lo + (hi - lo) * i / (k - 1), 6) for i in range(k)]


def active_validators(snap: dict[str, Any]) -> list[int]:
    """Permitted validators with a weight row set within the activity cutoff (sorted by uid)."""
    hp = snap["hyperparameters"]
    cutoff = int(hp.get("activity_cutoff", 5000))
    block = int(snap["block"])
    neurons = {int(n["uid"]): n for n in snap["neurons"]}
    out = []
    for v, row in snap["weights"].items():
        n = neurons.get(int(v))
        if n is None or not n["validator_permit"] or not row or n["stake"] <= 0:
            continue
        if block - int(n["last_update"]) > cutoff:
            continue
        out.append(int(v))
    return sorted(out)


def replay(snap: dict[str, Any]) -> Replay:
    """Run the subnet's on-chain weights and stake through ``yuma.epoch`` once.

    Incentive depends only on weights, stake, permits and kappa (not on bonds), so a single
    epoch reproduces it from a snapshot. Agreement is limited by weights that changed after the
    last epoch step, multiple incentive mechanisms per subnet, and chain masks the port does
    not model (outdated weights, registration).
    """
    n = len(snap["neurons"])
    neurons = sorted(snap["neurons"], key=lambda x: int(x["uid"]))
    stake = np.array([x["stake"] for x in neurons], dtype=float)
    permits = np.array([bool(x["validator_permit"]) for x in neurons])
    hp = snap["hyperparameters"]
    cutoff = int(hp.get("activity_cutoff", 5000))
    active = np.array([int(snap["block"]) - int(x["last_update"]) <= cutoff for x in neurons])
    W = np.zeros((n, n))
    for v, row in snap["weights"].items():
        for m, x in row.items():
            if int(m) < n:
                W[int(v), int(m)] = x
    params = chain_config(hp).yuma
    state = YumaState.empty(n)
    state.permits = permits
    res, _ = epoch(stake, W, state, params, active=active)
    chain_inc = np.array([x["incentive"] for x in neurons], dtype=float)
    mask = (chain_inc > 0) | (res.incentive > 0)  # uids either side pays
    a, b = res.incentive[mask], normalize_vec(chain_inc[mask])
    r = float(np.corrcoef(a, b)[0, 1]) if a.std() > 0 and b.std() > 0 else float("nan")
    return Replay(
        miners=int(mask.sum()),
        correlation=round(r, 4),
        max_abs_diff=round(float(np.abs(a - b).max()) if a.size else 0.0, 4),
        top_match=bool(a.size and int(np.argmax(a)) == int(np.argmax(b))),
    )


def normalize_vec(x: F) -> F:
    s = float(x.sum())
    return x / s if s else x
