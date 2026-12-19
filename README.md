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
the [bittensor SDK](https://github.com/opentensor/bittensor) v10.5.0. The simulator does not depend
on the SDK or a chain: everything runs locally, offline, in seconds, with no wallet, TAO or API key.
Only the optional `windtunnel import` uses the SDK, read-only.

## Real subnets: `windtunnel import`

Read a live subnet into a scenario, then run your reward logic against its real chain settings,
stake distribution and miner set. Read-only: public RPC, no wallet, no keys, no signing.

```bash
uv sync --extra chain                         # optional extra: the bittensor SDK (~115 MB), core stays numpy-only
uv run windtunnel import --netuid 64          # [--network finney|test|ws://...]  -> scenarios/sn64-finney.json
uv run windtunnel run --scenario scenarios/sn64-finney.json my_subnet.py:MySubnet
uv run windtunnel verify --scenario scenarios/*.json    # Yuma port vs on-chain incentive, offline
uv run windtunnel stress scenarios/*.json -o site/subnets   # 6 attacks + commit-reveal sweep, report page
```

`import` pulls the subnet's hyperparameters (Yuma version, liquid alpha, kappa, bonds moving
average, commit-reveal and reveal period, max validators), the metagraph (stake, validator
permits, last update, incentive, dividends) and the weight matrix, and caches them as a JSON
snapshot. A cached snapshot is reused unless you pass `--refresh`, so tests and CI never touch
the network. The scenario replaces the mechanism's `ChainConfig` with the subnet's own, uses the
real stake shares of the validators that set weights inside the activity cutoff, gives the
attacker and its twin the median real stake, and orders miner quality by the real consensus
ranking (the owner's uid, commonly used to burn emission, is excluded).

**Live-data fidelity.** Incentive depends only on weights, stake, permits and kappa, so one epoch
of the port on a snapshot should reproduce what the chain reports. On the three committed
snapshots it does: Pearson r = 1.0000 (SN64, SN8) and 0.9999 (SN106) over every paid uid.

**Results** (live at **https://bittensor-windtunnel.pages.dev/subnets/**, snapshots from finney
block 9,755,127 on 19 Dec 2026, reward held at the hardened reference validator, 8 seeds):

| Subnet | Chain | Attacks within 5% | Weight copier edge: current → reveal period of 8 tempos |
|---|---|---|---|
| SN64 Chutes | Yuma 2, no commit-reveal | 5/6 | +17.1% → +4.5% |
| SN8 Vanta | Yuma 2, commit-reveal 1 tempo | 5/6 | +12.8% → +4.6% |
| SN106 Nodexo | Yuma 3 + liquid alpha, commit-reveal 1 tempo | 5/6 | +13.1% → +3.1% |

This is a stress test of on-chain incentive parameters under modelled attacks, not a finding
about any subnet's validator code (that runs off chain and is not imported). Costs and miner
churn are modelled assumptions, and a longer reveal period also delays honest weights, so the
sweep shows one side of a trade-off rather than a recommended setting.

## How Windtunnel relates to existing Yuma tools

| Tool | What it is best at | How Windtunnel differs |
|---|---|---|
| [subtensor epoch tests](https://github.com/opentensor/subtensor/tree/main/pallets/subtensor/src/tests) (Opentensor) | The ground truth: Rust unit tests of the real epoch. | Windtunnel replays two of them (`windtunnel verify`) and treats them as its oracle. |
| [yuma-simulation](https://github.com/bittensor-church/yuma-simulation) (Reef Technologies) | Comparing Yuma variants (Yuma 1, 2, 2B, 2C, 3, 3 + liquid alpha) side by side on synthetic cases and archived real metagraphs, with dividend charts and a "shifted validator" mode for delayed weight commits. Torch-based. | Windtunnel does not compare Yuma variants; it plugs *your* reward function into a population of adversarial miners and validators, compares each attacker with an honest twin, and fails CI when an attack pays. numpy-only core. |
| [bittensor SDK](https://github.com/opentensor/bittensor) (Opentensor) | Reading and writing the chain. | Windtunnel uses it, read-only, for `import`, and mirrors its weight u16 conversion. |

If you want to know how bonds and dividends behave under a Yuma variant, use yuma-simulation. If
you want to know whether a change to your validator code or chain settings lets an attack
out-earn honest work, before you merge it, use Windtunnel. They answer different questions and
work well together.

## Model and limits (read before trusting a PASS)

- The built-in world is a prediction task (scalar answer, truth revealed after the deadline).
  Your `reward` sees answers, submit times and the truth; richer task types are the next step.
- Floating point instead of I32F32; registration, deregistration, immunity, activity cutoff
  and the coinbase step (owner cut, childkeys, validator take) are not modelled.
- Commit-reveal is modelled as the copier seeing weights `reveal_period` tempos late.
- Costs are assumptions you set in `windtunnel.toml` (shares of one tempo's emission). A PASS
  means "does not pay under these assumptions", not "impossible".
- Real-subnet scenarios import chain parameters, stake and weights, not the subnet's reward code,
  and do not model miner churn from data (15% of miners change quality per tempo, as elsewhere).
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
src/windtunnel/chain.py       read-only subnet import, snapshots, scenarios, live-data replay
src/windtunnel/stress.py      real-subnet stress report (site/subnets)
src/windtunnel/reference.py   hardened reference reward used for real-subnet runs
scenarios/                    cached finney snapshots (SN8, SN64, SN106) used by tests and CI
examples/mechanisms/          naive, deadline, hardened
action.yml                    reusable GitHub Action
```

## Development

```bash
uv sync && uv run pytest && uv run ruff check . && uv run mypy
```

## Demo film

`film/` renders the demo video from HTML scenes: `film/capture.py` records the real CLI output,
`film/render.cjs` (Playwright's bundled headless Chromium + ffmpeg) captures every frame including
the live viewer, and `film/music.py` synthesizes the background score with numpy. Captions only,
no voice-over, no external services. The v2 cut (2:32) opens on the strongest result (Sybils +591%
on the naive example, blocked on the hardened one) and adds the real-subnet scene.

## Provenance

Built from scratch during the Bittensor Global Hackathon 2026 window (December 2026) by
Lokesh Basu ([@lcbasu](https://github.com/lcbasu)), Co-founder, Rivane, with Claude Code as a
pair programmer. MIT licensed.
