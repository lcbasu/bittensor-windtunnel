"""``windtunnel`` command line: run, ci, verify, attacks, import, stress."""

from __future__ import annotations

import argparse
import dataclasses
import os
import re
import sys
import time
import tomllib
from pathlib import Path
from typing import Any

from windtunnel import __version__
from windtunnel.attacks import ATTACKS, select
from windtunnel.chain import ChainUnavailable, Scenario, fetch_snapshot, load_snapshot, replay, save_snapshot
from windtunnel.fidelity import CHECKS, SOURCE
from windtunnel.mechanism import load_mechanism
from windtunnel.reference import REFERENCE_SPEC
from windtunnel.report import step_summary_markdown, write_outputs
from windtunnel.scorecard import MechanismReport, evaluate, to_json
from windtunnel.sim import SimConfig
from windtunnel.stress import stress, write_stress

_COLOR = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None or os.environ.get("FORCE_COLOR") == "1"


def _c(code: str, s: str) -> str:
    return f"\033[{code}m{s}\033[0m" if _COLOR else s


def green(s: str) -> str:
    return _c("1;32", s)


def red(s: str) -> str:
    return _c("1;31", s)


def dim(s: str) -> str:
    return _c("2", s)


def bold(s: str) -> str:
    return _c("1", s)


def cyan(s: str) -> str:
    return _c("1;36", s)


def _load_config(path: str | None, overrides: dict[str, Any]) -> tuple[SimConfig, list[str]]:
    data: dict[str, Any] = {}
    specs: list[str] = []
    if path:
        with open(path, "rb") as f:
            raw = tomllib.load(f)
        data = dict(raw.get("sim", {}))
        base = Path(path).parent
        for m in raw.get("mechanism", []):
            spec = m["spec"]
            file, _, cls = spec.rpartition(":")
            if file.endswith(".py") and not Path(file).is_absolute():
                spec = f"{(base / file).as_posix()}:{cls}"
            specs.append(spec)
    known = {f.name for f in dataclasses.fields(SimConfig)}
    bad = set(data) - known
    if bad:
        raise SystemExit(f"unknown [sim] keys: {', '.join(sorted(bad))}")
    data.update({k: v for k, v in overrides.items() if v is not None})
    return SimConfig(**data), specs


def _bar(g: float, width: int = 18) -> str:
    n = min(width, int(round(abs(g) * width / 2)))
    return ("█" * n).ljust(width)


def _print_report(rep: MechanismReport, tol: float) -> None:
    head = f"{rep.passed}/{rep.total} attacks blocked"
    print()
    print(bold(f"  {rep.name}") + "  " + (green(head) if rep.ok else red(head)) + dim(f"   {rep.seconds}s"))
    print(dim(f"  {rep.chain}{' · commit-reveal answers' if rep.commit_reveal_answers else ''}"))
    print(dim("  ─" * 1 + "─" * 74))
    for a in rep.attacks:
        ok = a.verdict == "PASS"
        verdict = green(" PASS ") if ok else red(" FAIL ")
        gain = f"{a.gain * 100:+6.1f}%"
        bar = _bar(a.gain)
        bar_c = green(bar) if ok else red(bar)
        err = f"{dim('±')}{a.gain_stderr * 100:4.1f}"
        print(f"  {verdict} {a.title:<26} {dim(a.side):<18} {gain} {err}  {bar_c}")
    print(
        dim(f"  gain = attacker profit vs an honest twin with the same resources; FAIL if > {tol * 100:.0f}%")
    )


def _run(args: argparse.Namespace, gate: bool) -> int:
    overrides = {"seeds": args.seeds, "epochs": args.epochs, "tolerance": args.tolerance}
    cfg, cfg_specs = _load_config(args.config, overrides)
    specs = list(args.mechanisms) or cfg_specs
    scenarios = [Scenario.from_snapshot(load_snapshot(p)) for p in args.scenario or []]
    if scenarios and not specs:
        specs = [REFERENCE_SPEC]
    if not specs:
        print(
            "give at least one mechanism (file.py:ClassName) or a --config with [[mechanism]]",
            file=sys.stderr,
        )
        return 2
    attacks = select(args.attacks.split(",") if args.attacks else None)
    print(
        cyan("  windtunnel")
        + dim(
            f" {__version__} · Yuma Consensus port of subtensor v508 · "
            f"{len(attacks)} attacks × {cfg.seeds} seeds × {cfg.epochs} tempos"
        )
    )
    t0 = time.perf_counter()
    reports = []
    for spec in specs:
        mech = load_mechanism(spec)
        runs: list[Scenario | None] = list(scenarios) or [None]
        for sc in runs:
            if sc is not None:
                print(dim(f"  scenario: {sc.describe()}"))
            rep = evaluate(mech, spec, attacks, cfg, scenario=sc)
            if sc is not None:
                rep.name = sc.label if len(specs) == 1 else f"{sc.label} · {mech.name}"
            reports.append(rep)
            _print_report(rep, cfg.tolerance)
    data = to_json(reports, cfg, __version__)
    print()
    if args.out:
        paths = write_outputs(data, Path(args.out))
        print(dim(f"  wrote {paths['json']}, {paths['svg']}, {paths['html']}"))
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if gate and summary:
        with open(summary, "a") as f:
            f.write(step_summary_markdown(data) + "\n")
    failed = [(r.name, a.title) for r in reports for a in r.attacks if a.verdict == "FAIL"]
    print(dim(f"  done in {time.perf_counter() - t0:.1f}s"))
    if gate:
        if failed:
            print(red(f"  ✗ gate failed: {len(failed)} attack(s) out-earn honest work"))
            for name, title in failed:
                print(red(f"      {name}: {title}"))
            return 1
        print(green("  ✓ gate passed: no attack out-earns honest work"))
    return 0


def _verify(args: argparse.Namespace) -> int:
    print(cyan("  windtunnel verify") + dim(f" · replaying {SOURCE}"))
    ok = True
    for name, what, fn in CHECKS:
        try:
            n = fn()
            print(f"  {green(' MATCH ')} {name:<32} {dim(what)}  {dim(f'{n} assertions')}")
        except AssertionError as e:
            ok = False
            print(f"  {red(' DIFF ')} {name:<32} {e}")
    print(green("  ✓ Yuma port reproduces subtensor's epoch test vectors") if ok else red("  ✗ mismatch"))
    if args.scenario:
        print(cyan("  live data") + dim(" · on-chain weights + stake through the port vs on-chain incentive"))
        for path in args.scenario:
            snap = load_snapshot(path)
            r = replay(snap)
            good = r.correlation >= args.min_r
            ok = ok and good
            tag = green(" MATCH ") if good else red(" DIFF ")
            label = f"SN{snap['netuid']} {snap.get('name') or ''} @ {snap['block']:,}"
            print(
                f"  {tag} {label:<32} r = {r.correlation:.4f}, max |Δ| = {r.max_abs_diff:.4f}, "
                f"{r.miners} uids{dim(' (top uid matches)' if r.top_match else ' (top uid differs)')}"
            )
    return 0 if ok else 1


def _import(args: argparse.Namespace) -> int:
    tag = re.sub(r"[^a-z0-9]+", "-", args.network.lower()).strip("-")
    path = Path(args.out or f"scenarios/sn{args.netuid}-{tag}.json")
    if path.exists() and not args.refresh:
        snap = load_snapshot(path)
        print(dim(f"  cached snapshot {path} (block {snap['block']:,}); --refresh to read the chain again"))
    else:
        print(
            cyan("  windtunnel import") + dim(f" · SN{args.netuid} on {args.network}, read-only (no wallet)"),
            flush=True,
        )
        try:
            snap = fetch_snapshot(args.netuid, args.network)
        except ChainUnavailable as e:
            print(red(f"  {e}"), file=sys.stderr)
            return 2
        save_snapshot(snap, path)
        print(dim(f"  wrote {path}"))
    sc = Scenario.from_snapshot(snap)
    r = replay(snap)
    print(f"  {bold(sc.label)}  {dim(sc.describe().split(': ', 1)[-1])}")
    print(
        f"  Yuma port vs on-chain incentive: r = {r.correlation:.4f}, max |Δ| = {r.max_abs_diff:.4f} "
        f"over {r.miners} uids"
    )
    print(dim(f"  next: windtunnel run --scenario {path}   (or: windtunnel stress {path} -o out)"))
    return 0


def _stress(args: argparse.Namespace) -> int:
    overrides = {"seeds": args.seeds, "epochs": args.epochs, "tolerance": args.tolerance}
    cfg, _ = _load_config(args.config, overrides)
    spec = args.mechanism or REFERENCE_SPEC
    mech = load_mechanism(spec)
    snaps = [load_snapshot(p) for p in args.snapshots]
    print(cyan("  windtunnel stress") + dim(f" · {len(snaps)} subnet(s) · reward: {mech.name}"))
    t0 = time.perf_counter()
    data = stress(snaps, mech, spec, cfg, __version__)
    for s in data["subnets"]:
        rep = s["report"]
        print()
        print(f"  {bold(s['label'])}  {dim(s['chain'])}")
        print(dim(f"  replay r = {s['replay']['correlation']:.4f}"))
        for a in rep["attacks"]:
            v = green(" within ") if a["verdict"] == "PASS" else red(" above  ")
            print(f"  {v} {a['title']:<26} {a['gain'] * 100:+6.1f}% ± {a['gain_stderr'] * 100:.1f}")
        sweep = ", ".join(f"{x['period']}: {x['gain'] * 100:+.1f}%" for x in s["sweep"])
        print(dim(f"  weight copier by reveal period (tempos) -> {sweep}"))
    if args.out:
        paths = write_stress(data, Path(args.out))
        print(dim(f"\n  wrote {paths['json']}, {paths['html']}"))
    print(dim(f"  done in {time.perf_counter() - t0:.1f}s"))
    return 0


def _attacks(_: argparse.Namespace) -> int:
    for a in ATTACKS.values():
        print(f"  {bold(a.id):<24} {a.side:<10} {a.summary}")
        print(dim(f"  {'':<16} twin: {a.twin}"))
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="windtunnel", description=__doc__)
    p.add_argument("--version", action="version", version=f"windtunnel {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, help_ in (
        ("run", "run every attack and print the scorecard"),
        ("ci", "like run, but exit 1 if any attack pays (merge gate)"),
    ):
        s = sub.add_parser(name, help=help_)
        s.add_argument("mechanisms", nargs="*", help="file.py:ClassName or module:ClassName")
        s.add_argument("-c", "--config", help="windtunnel.toml with [sim] and [[mechanism]]")
        s.add_argument("-a", "--attacks", help=f"comma list (default all): {','.join(ATTACKS)}")
        s.add_argument("-o", "--out", help="write report.json, scorecard.svg and index.html here")
        s.add_argument("--seeds", type=int)
        s.add_argument("--epochs", type=int)
        s.add_argument("--tolerance", type=float, help="max allowed gain over the honest twin (0.05 = 5%%)")
        s.add_argument(
            "-s",
            "--scenario",
            action="append",
            help="snapshot from `windtunnel import`: real chain params + stake replace the synthetic world",
        )
    v = sub.add_parser("verify", help="replay subtensor's epoch test vectors against the Yuma port")
    v.add_argument(
        "-s", "--scenario", nargs="*", help="also replay these snapshots' on-chain weights + stake"
    )
    v.add_argument("--min-r", type=float, default=0.99, help="min correlation with on-chain incentive")
    sub.add_parser("attacks", help="list the attack library")
    im = sub.add_parser("import", help="read a real subnet (read-only, no wallet) into a scenario snapshot")
    im.add_argument("--netuid", type=int, required=True)
    im.add_argument("--network", default="finney", help="finney (default), test, archive, or a ws(s):// URL")
    im.add_argument("-o", "--out", help="snapshot path (default scenarios/sn<N>-<network>.json)")
    im.add_argument("--refresh", action="store_true", help="read the chain even if a cached snapshot exists")
    st = sub.add_parser("stress", help="stress-test imported subnets' on-chain parameters, write a report")
    st.add_argument("snapshots", nargs="+", help="snapshot files from `windtunnel import`")
    st.add_argument("-m", "--mechanism", help=f"reward logic (default {REFERENCE_SPEC})")
    st.add_argument("-c", "--config", help="windtunnel.toml for [sim]")
    st.add_argument("-o", "--out", help="write report.json and index.html here")
    st.add_argument("--seeds", type=int)
    st.add_argument("--epochs", type=int)
    st.add_argument("--tolerance", type=float)
    args = p.parse_args(argv)
    if args.cmd == "run":
        return _run(args, gate=False)
    if args.cmd == "ci":
        return _run(args, gate=True)
    if args.cmd == "verify":
        return _verify(args)
    if args.cmd == "import":
        return _import(args)
    if args.cmd == "stress":
        return _stress(args)
    return _attacks(args)


if __name__ == "__main__":
    raise SystemExit(main())
