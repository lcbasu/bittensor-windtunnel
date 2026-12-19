"""Stress-test real subnets' on-chain incentive parameters and write a report page.

For each imported snapshot:

1. **Replay.** The subnet's own weights and stake go through the Yuma port once; the computed
   incentive is compared with the incentive the chain reports (fidelity on live data).
2. **Attacks.** All six attacks run in a scenario built from the snapshot (real hyperparameters,
   real stake shares, real miner ranking) with the reward fixed at the reference validator, so
   the only thing that varies between subnets is the on-chain layer.
3. **Sweep.** The weight-copy attack is re-run with commit-reveal off and at several reveal
   periods, to show which setting brings the copier's edge inside the tolerance.

This models attacks under stated assumptions. It is not an audit of any subnet's validator code
and does not show that any subnet is exploitable in practice.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from html import escape
from pathlib import Path
from typing import Any

from windtunnel.attacks import ATTACKS, select
from windtunnel.chain import Scenario, replay
from windtunnel.mechanism import Mechanism
from windtunnel.scorecard import evaluate
from windtunnel.sim import SimConfig

PERIODS = (0, 1, 2, 4, 6, 8)


def stress_one(
    snap: dict[str, Any], mech: Mechanism, spec: str, cfg: SimConfig, periods: tuple[int, ...] = PERIODS
) -> dict[str, Any]:
    sc = Scenario.from_snapshot(snap)
    rep = evaluate(mech, spec, select(None), cfg, scenario=sc)
    rep.name = sc.label
    sweep = []
    for p in sorted(set(periods) | {sc.reveal_period}):
        r = evaluate(mech, spec, [ATTACKS["weight_copy"]], cfg, scenario=sc.with_reveal_period(p))
        a = r.attacks[0]
        sweep.append({"period": p, "gain": a.gain, "gain_stderr": a.gain_stderr, "verdict": a.verdict})
    safe = next((s["period"] for s in sweep if s["verdict"] == "PASS"), None)
    y = sc.chain.yuma
    return {
        "label": sc.label,
        "netuid": sc.netuid,
        "network": sc.network,
        "block": sc.block,
        "fetched_at": snap.get("fetched_at"),
        "source": snap.get("source"),
        "chain": sc.chain.describe(),
        "params": {
            "yuma_version": 3 if y.yuma3 else 2,
            "liquid_alpha": y.liquid_alpha,
            "kappa": y.kappa_u16,
            "bonds_moving_avg": y.bonds_moving_average,
            "commit_reveal": sc.chain.commit_reveal_weights,
            "reveal_period": sc.reveal_period,
            "max_validators": y.max_allowed_validators,
            "tempo": sc.notes.get("tempo"),
        },
        "notes": sc.notes,
        "attacker_stake": round(sc.attacker_stake, 4),
        "replay": asdict(replay(snap)),
        "report": {**asdict(rep), "ok": rep.ok},
        "sweep": sweep,
        "current_period": sc.reveal_period,
        "first_safe_period": safe,
    }


def stress(
    snaps: list[dict[str, Any]], mech: Mechanism, spec: str, cfg: SimConfig, version: str
) -> dict[str, Any]:
    return {
        "tool": "bittensor-windtunnel",
        "version": version,
        "kind": "subnet-stress",
        "mechanism": {"name": mech.name, "spec": spec, "description": mech.description},
        "config": asdict(cfg),
        "subnets": [stress_one(s, mech, spec, cfg) for s in snaps],
    }


def write_stress(data: dict[str, Any], out_dir: Path) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {"json": out_dir / "report.json", "html": out_dir / "index.html"}
    paths["json"].write_text(json.dumps(data, indent=1))
    paths["html"].write_text(stress_html(data))
    return paths


def _pct(g: float) -> str:
    return f"{g * 100:+.1f}%"


def _period(p: int) -> str:
    return "off" if p == 0 else f"{p} tempo{'s' if p != 1 else ''}"


def stress_html(data: dict[str, Any]) -> str:
    cfg = data["config"]
    tol = cfg["tolerance"]
    cards = []
    for s in data["subnets"]:
        rep, rp, n, pr = s["report"], s["replay"], s["notes"], s["params"]
        rows = []
        for a in rep["attacks"]:
            above = a["verdict"] == "FAIL"
            rows.append(
                f"<tr><td>{escape(a['title'])}<small>{a['side']}</small></td>"
                f'<td class="num {"hi" if above else "lo"}">{_pct(a["gain"])}'
                f"<small>± {a['gain_stderr'] * 100:.1f}</small></td>"
                f'<td><span class="tag {"hi" if above else "lo"}">'
                f"{'above tolerance' if above else 'within tolerance'}</span></td></tr>"
            )
        gmax = max(0.2, max(abs(x["gain"]) for x in s["sweep"]))
        bars = []
        for x in s["sweep"]:
            w = abs(x["gain"]) / gmax * 100
            cur = x["period"] == s["current_period"]
            above = x["verdict"] == "FAIL"
            bars.append(
                f'<div class="bar{" cur" if cur else ""}"><span class="k">{_period(x["period"])}'
                f'{" (current)" if cur else ""}</span><span class="track"><i class="{"hi" if above else "lo"}" '
                f'style="width:{w:.1f}%"></i></span><span class="v">{_pct(x["gain"])}</span></div>'
            )
        safe = s["first_safe_period"]
        if s["current_period"] and safe is not None and safe <= s["current_period"]:
            take = (
                f"At the current reveal period the modelled copier's edge is inside the "
                f"{tol * 100:.0f}% tolerance."
            )
        elif safe is not None:
            take = (
                f"In this model the copier's edge falls inside the {tol * 100:.0f}% tolerance at a "
                f"reveal period of {_period(safe)}."
            )
        else:
            take = f"No swept reveal period brought the modelled edge inside {tol * 100:.0f}%."
        cards.append(f"""
<section class="card">
  <div class="head"><div><h2>{escape(s["label"])}</h2>
  <p class="meta">{escape(s["network"])} · block {s["block"]:,} · read {escape(str(s["fetched_at"]))}</p></div>
  <div class="fid"><b>r = {rp["correlation"]:.3f}</b><span>Yuma port vs on-chain incentive<br>
  {rp["miners"]} uids · max diff {rp["max_abs_diff"]:.4f}</span></div></div>
  <div class="chips">
    <span>Yuma {pr["yuma_version"]}{" + liquid alpha" if pr["liquid_alpha"] else ""}</span>
    <span>commit-reveal {_period(pr["reveal_period"])}</span>
    <span>kappa {pr["kappa"]:,}</span><span>bonds MA {pr["bonds_moving_avg"]:,}</span>
    <span>{n["active_weight_setters"]} weight-setting validators</span>
    <span>largest {n["top_validator_share"] * 100:.0f}% of stake</span>
    <span>{n["miners_simulated"]} miners simulated</span>
  </div>
  <div class="cols">
    <div><h3>Six modelled attacks (edge over an honest twin)</h3><table>{"".join(rows)}</table></div>
    <div><h3>Weight copier vs commit-reveal period</h3>{"".join(bars)}
    <p class="take">{escape(take)}</p></div>
  </div>
</section>""")
    subs = data["subnets"]
    rmin = min(x["replay"]["correlation"] for x in subs)
    within = [f"{x['label']}: {x['report']['passed']}/{x['report']['total']}" for x in subs]
    above = sorted({a["title"] for x in subs for a in x["report"]["attacks"] if a["verdict"] == "FAIL"})
    summary = (
        f'<div class="kpis"><div><b>{len(subs)}</b><span>live subnets imported read-only</span></div>'
        f"<div><b>r &ge; {rmin:.4f}</b><span>Yuma port vs on-chain incentive, from on-chain weights</span></div>"
        f"<div><b>{escape(', '.join(within))}</b><span>modelled attacks within tolerance</span></div>"
        f"<div><b>{escape(', '.join(above) or 'none')}</b><span>above tolerance; edge shrinks as the "
        f"commit-reveal period grows</span></div></div>"
    )
    m = data["mechanism"]
    return (
        _PAGE.replace("__CARDS__", summary + "".join(cards))
        .replace("__TOL__", f"{tol * 100:.0f}")
        .replace("__SEEDS__", str(cfg["seeds"]))
        .replace("__EPOCHS__", str(cfg["epochs"]))
        .replace("__MECH__", escape(m["description"]))
        .replace("__VERSION__", escape(data["version"]))
    )


_PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Windtunnel · real subnets, stress-tested</title>
<meta name="description" content="Windtunnel imports live Bittensor subnets read-only and stress-tests their on-chain incentive parameters under six modelled attacks.">
<style>
:root{--bg:#0a0e1a;--panel:#111729;--panel2:#0d1324;--ink:#eef1f8;--muted:#8d97ad;--line:#1f2840;
--lo:#2ad38b;--hi:#ffb547;--acc:#7c9cff}
*{box-sizing:border-box}html,body{margin:0;background:var(--bg);color:var(--ink);
font:15px/1.55 Inter,ui-sans-serif,system-ui,-apple-system,Segoe UI,Helvetica,Arial,sans-serif}
.wrap{max-width:1120px;margin:0 auto;padding:36px 28px 60px}
a{color:var(--acc)}h1{font-size:30px;margin:0;letter-spacing:-.02em}
.sub{color:var(--muted);margin:6px 0 0;max-width:780px}
.note{background:var(--panel2);border:1px solid var(--line);border-radius:14px;padding:14px 18px;margin:22px 0;color:var(--muted);font-size:14px}
.note b{color:var(--ink)}
.kpis{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}@media(max-width:860px){.kpis{grid-template-columns:1fr 1fr}}
.kpis div{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:12px 14px}
.kpis b{display:block;font-size:15px}.kpis span{color:var(--muted);font-size:12.5px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:18px;padding:22px;margin-top:22px}
.head{display:flex;justify-content:space-between;gap:20px;flex-wrap:wrap;align-items:flex-start}
h2{margin:0;font-size:22px}h3{font-size:13px;color:var(--muted);font-weight:600;margin:0 0 10px}
.meta{color:var(--muted);font-size:13px;margin:2px 0 0}
.fid{display:flex;gap:10px;align-items:center;background:var(--panel2);border:1px solid var(--line);border-radius:12px;padding:8px 12px}
.fid b{color:var(--lo);font-size:18px;font-variant-numeric:tabular-nums}.fid span{color:var(--muted);font-size:12px;line-height:1.35}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin:14px 0 18px}
.chips span{background:var(--panel2);border:1px solid var(--line);border-radius:999px;padding:4px 11px;font-size:12.5px;color:var(--muted)}
.cols{display:grid;grid-template-columns:1.1fr 1fr;gap:26px}@media(max-width:860px){.cols{grid-template-columns:1fr}}
table{width:100%;border-collapse:collapse}td{padding:7px 4px;border-top:1px solid var(--line);font-size:14px}
td small{display:block;color:var(--muted);font-size:11.5px}
td.num{text-align:right;font-variant-numeric:tabular-nums;font-weight:600}
.lo{color:var(--lo)}.hi{color:var(--hi)}
.tag{font-size:11.5px;border-radius:999px;padding:2px 9px;white-space:nowrap}
.tag.lo{background:rgba(42,211,139,.12)}.tag.hi{background:rgba(255,181,71,.13)}
.bar{display:grid;grid-template-columns:130px 1fr 64px;gap:10px;align-items:center;font-size:13px;padding:4px 0}
.bar .k{color:var(--muted)}.bar.cur .k{color:var(--ink);font-weight:600}
.track{background:var(--panel2);border-radius:6px;height:12px;overflow:hidden}
.track i{display:block;height:100%;border-radius:6px}.track i.lo{background:var(--lo)}.track i.hi{background:var(--hi)}
.bar .v{text-align:right;font-variant-numeric:tabular-nums}
.take{color:var(--muted);font-size:13px;margin:12px 0 0}
.method{margin-top:26px}.method li{margin:5px 0;color:var(--muted);font-size:14px}.method li b{color:var(--ink)}
pre{background:var(--panel2);border:1px solid var(--line);border-radius:12px;padding:14px;overflow:auto;font-size:13px;color:#cfe0ff}
footer{margin-top:30px;color:var(--muted);font-size:12.5px}
</style>
</head>
<body>
<div class="wrap">
<p><a href="../">&larr; Windtunnel results viewer</a></p>
<h1>Real subnets in the wind tunnel</h1>
<p class="sub">Windtunnel read three live Bittensor subnets from the public chain (read-only, no wallet, no keys),
rebuilt each one as a scenario, and ran the six attacks against its on-chain incentive parameters.</p>
<div class="note"><b>What this is, and what it is not.</b> A stress test of on-chain incentive parameters under modelled
attacks. Every subnet's real reward code runs off chain and is not tested here: the reward is held fixed at Windtunnel's
hardened reference validator so that only the chain layer (Yuma version, commit-reveal, bonds, stake distribution) differs.
Results depend on modelled costs and miner churn. They are not findings about any subnet's validator code, and they do not
show that any subnet can be exploited in practice. "Above tolerance" means the modelled attacker's edge over an honest twin
with the same resources exceeds __TOL__%.</div>
__CARDS__
<section class="card method"><h3>Method</h3><ul>
<li><b>Fidelity first.</b> Each subnet's on-chain weights and stake are replayed through Windtunnel's Yuma port (subtensor v508)
and the computed incentive is compared with what the chain reports (r = Pearson correlation over every uid either side pays).</li>
<li><b>Scenario.</b> Hyperparameters, permitted validators that set weights inside the activity cutoff (with their real stake
shares) and the weighted miners (owner uid excluded, quality ordered by the real consensus ranking) come from the snapshot.</li>
<li><b>Attacker resources.</b> The attacker and its honest twin each get the median stake share of the real validators.
Operating costs keep the same share of an honest participant's revenue as in Windtunnel's synthetic baseline.</li>
<li><b>Runs.</b> __SEEDS__ seeds × __EPOCHS__ tempos per attack; 15% of miners change quality each tempo. Reference reward: __MECH__</li>
<li><b>Why the weight copier stands out.</b> Copying the stake-weighted consensus saves the evaluation cost while keeping most of
the validator trust. Commit-reveal delays what a copier can see; the longer the delay, the more stale its copy. This is the
reason subtensor ships commit-reveal weights. A longer period also delays honest weights reaching consensus, so the sweep
shows one side of a trade-off for each subnet's own stake and miner set, not a recommended setting.</li>
</ul>
<pre>uv sync --extra chain
uv run windtunnel import --netuid 64 --network finney      # read-only, cached to scenarios/sn64-finney.json
uv run windtunnel stress scenarios/sn*-finney.json -o site/subnets</pre></section>
<footer>bittensor-windtunnel __VERSION__ · <a href="https://github.com/lcbasu/bittensor-windtunnel">source</a> · snapshots in
<a href="https://github.com/lcbasu/bittensor-windtunnel/tree/main/scenarios">scenarios/</a></footer>
</div>
</body>
</html>
"""
