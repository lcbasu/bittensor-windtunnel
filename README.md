# Windtunnel

**Attack-test a Bittensor subnet's incentive mechanism offline, before mainnet does.**

Windtunnel runs your validator's reward logic inside a simulated subnet full of adversarial
miners and validators, feeds the resulting weights through a faithful port of Yuma Consensus,
and tells you which attacks earn more than honest work. A CI mode turns that into a merge gate:
*no attack may out-earn an honest twin with the same resources.*

[![ci](https://github.com/lcbasu/bittensor-windtunnel/actions/workflows/ci.yml/badge.svg)](https://github.com/lcbasu/bittensor-windtunnel/actions/workflows/ci.yml)
Live results viewer: **https://bittensor-windtunnel.pages.dev**

![Windtunnel scorecard: a naive mechanism blocks 1 of 6 attacks, a one-line deadline patch blocks 2, the hardened mechanism blocks all 6](docs/scorecard.svg)

Track: Bittensor Global Hackathon 2026, Track 2 (Developer Tools & Infrastructure).

## 60-second quickstart

```bash
git clone https://github.com/lcbasu/bittensor-windtunnel && cd bittensor-windtunnel
uv sync                                   # Python 3.12, one runtime dependency: numpy
uv run windtunnel verify                  # replay subtensor's own Yuma test vectors
uv run windtunnel run -c windtunnel.toml -o site   # 3 example mechanisms x 6 attacks, ~5 s
open site/index.html                      # interactive viewer (or site/scorecard.svg)
uv run windtunnel ci examples/mechanisms/naive.py:NaiveOracle   # exits 1: attacks pay
```

## Test your own mechanism

Subclass `Mechanism`, implement `reward`, pick your chain hyperparameters:

```python
import numpy as np
from windtunnel import ChainConfig, Mechanism, Responses, Task, YumaParams


class MySubnet(Mechanism):
    name = "my-subnet"
    commit_reveal_answers = True  # miners commit before the deadline
    chain = ChainConfig(
        yuma=YumaParams(yuma3=True, liquid_alpha=True), commit_reveal_weights=True, reveal_period_epochs=6
    )

    def reward(self, task: Task, responses: Responses) -> np.ndarray:
        err = np.abs(responses.values - task.truth)
        r = np.exp(-0.5 * (err / 0.25) ** 2)
        r[responses.submitted_at > task.deadline] = 0.0
        return r
```

```bash
uv run windtunnel run my_subnet.py:MySubnet -o out
uv run windtunnel ci  my_subnet.py:MySubnet --tolerance 0.05
```

As a GitHub Action in your subnet repo:

```yaml
- uses: actions/checkout@v4
- uses: lcbasu/bittensor-windtunnel@main
  with:
    mechanism: validator/reward.py:MySubnet
```

The gate writes a Markdown scorecard to the job summary and fails the build when any attack pays.

## The attack library

| Attack | Side | What the attacker does | Honest twin it is compared with |
|---|---|---|---|
| `copycat` | miner | Resubmits the top miner's answer (tiny jitter), zero compute | median-quality honest miner |
| `sybil` | miner | One model, many hotkeys, same answer from each | the same model on one hotkey |
| `sniper` | miner | Waits for the ground truth, submits it after the deadline | median-quality honest miner |
| `lazy` | miner | Answers the prior instantly, no model | median-quality honest miner |
| `weight_copy` | validator | Skips evaluation, sets the stake-weighted average of visible weights | honest validator, same stake |
| `collusion` | validator | Routes half its weight to its own no-effort miners | honest validator + honest miners |

**Verdict.** For each attack and seed, `gain = (attacker profit − twin profit) / |twin profit|`
over the post-warm-up tempos, where profit = emission − operating cost (compute, registration).
FAIL if the mean gain across seeds exceeds the tolerance (default 5%). Twins live in the same
run as the attacker, so both face identical consensus, noise and drift.

## What the examples show

| Mechanism | Change | Blocked | What Windtunnel found |
|---|---|---|---|
| `naive.py` | soft reward, no deadline, per-hotkey rewards, Yuma 2 | 1/6 | Sybils earn +591%, snipers +137%, copycats +108%. Yuma's κ-clipping already stops the minority collusion ring. |
| `deadline.py` | + late answers score 0 | 2/6 | The sniper is gone; everything else still pays. |
| `hardened.py` | + commit-reveal answers, sharp reward, identical answers share one reward, Yuma 3 + liquid alpha, 6-tempo commit-reveal weights | 6/6 | A 1-tempo reveal still let a weight copier earn +12%; Windtunnel's sweep showed 6 tempos brings it to +3%, inside tolerance. An early dedupe that merged *near*-identical answers was itself exploitable by Sybils (+52%), which Windtunnel caught. |

## How it works

```mermaid
flowchart LR
  P[Population<br/>honest crowd + attacker + twin] --> T[Tasks per validator<br/>truth revealed after deadline]
  T --> R[your Mechanism.reward]
  R --> S[score EMA, alpha 0.1<br/>subnet template]
  S --> W[weights, u16 max-upscaled<br/>commit-reveal lag]
  W --> Y[Yuma epoch<br/>subtensor v508 port]
  Y --> E[server + validator emission]
  E --> C[profit vs twin<br/>PASS / FAIL]
```

**Yuma Consensus fidelity.** `src/windtunnel/yuma.py` is a float64 port of
`epoch_dense_mechanism` from [opentensor/subtensor](https://github.com/opentensor/subtensor)
tag `v508` (commit `2ef149c`, released 16 Dec 2026): stake normalisation, top-k validator
permits, diagonal masking, κ-weighted median consensus (the exact partition algorithm from
`math.rs::weighted_median`), weight clipping, validator trust, incentive, bonds penalty,
both bond paths (Yuma 2 `ΔB = W∘S` EMA, and Yuma 3 per-validator weight EMA with Liquid Alpha
sigmoid rates and consensus mode), dividends, the 50/50 incentive/dividend emission split and
u16 bond storage. Defaults are the runtime constants at that tag (κ = 32767, bonds moving
average 900 000, bonds penalty 65535, liquid alpha (45875, 58982), steepness 1000).
`windtunnel verify` (and CI) replays two of subtensor's own epoch tests,
`test_bonds` and `test_yuma_3_kappa_moves_first`, and matches their expected bonds and
dividends (to ±2 u16 units / 1e-3).

Weight setting follows the [subnet template](https://github.com/opentensor/bittensor-subnet-template)
(`moving_average_alpha = 0.1`) and the u16 conversion of `convert_weights_and_uids_for_emit` in
the [bittensor SDK](https://github.com/opentensor/bittensor) v10.5.0. Windtunnel does not depend
on the SDK or a chain: everything runs locally, offline, in seconds, with no wallet, TAO or API key.

## Model and limits (read before trusting a PASS)

- The built-in world is a prediction task (scalar answer, truth revealed after the deadline).
  Your `reward` sees answers, submit times and the truth; richer task types are the next step.
- Floating point instead of I32F32; registration, deregistration, immunity, activity cutoff
  and the coinbase step (owner cut, childkeys, validator take) are not modelled.
- Commit-reveal is modelled as the copier seeing weights `reveal_period` tempos late.
- Costs are assumptions you set in `windtunnel.toml` (shares of one tempo's emission). A PASS
  means "does not pay under these assumptions", not "impossible".
- Attacks not yet in the library: jittered Sybils (one model, slightly different answers per
  hotkey, which only registration cost can price out), stake-shifting cartels, bond sniping.

## Project layout

```
src/windtunnel/yuma.py        Yuma Consensus port (subtensor v508)
src/windtunnel/fidelity.py    subtensor test vectors, run by `windtunnel verify`
src/windtunnel/sim.py         population, tasks, scoring, weight setting, accounting
src/windtunnel/attacks.py     the attack library (attacker + honest twin builders)
src/windtunnel/scorecard.py   seeds, gains, verdicts
src/windtunnel/report.py      report.json, scorecard.svg, index.html viewer, CI summary
examples/mechanisms/          naive, deadline, hardened
action.yml                    reusable GitHub Action
```

## Development

```bash
uv sync && uv run pytest && uv run ruff check . && uv run mypy
```

## Demo film

`film/` renders the demo video from HTML scenes: `film/capture.py` records the real CLI output,
`film/render.cjs` (Playwright + headless Chrome + ffmpeg) captures every frame including the live
viewer, and `film/music.py` synthesizes the background score with numpy. No voice-over, no
external services.

## Provenance

Built from scratch during the Bittensor Global Hackathon 2026 window (December 2026) by
Lokesh Basu ([@lcbasu](https://github.com/lcbasu)), Co-founder, Rivane, with Claude Code as a
pair programmer. MIT licensed.
