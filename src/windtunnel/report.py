"""Outputs: report.json, scorecard.svg (README image) and a self-contained index.html viewer."""

from __future__ import annotations

import json
from html import escape
from pathlib import Path
from typing import Any

PASS_C, FAIL_C, INK, MUTED, LINE, BG = "#0f9d58", "#e5484d", "#0b1020", "#5b6478", "#e6e8ee", "#ffffff"


def _pct(g: float) -> str:
    return f"{g * 100:+.0f}%"


def scorecard_svg(data: dict[str, Any]) -> str:
    mechs = data["mechanisms"]
    attacks = [(a["id"], a["title"], a["side"]) for a in mechs[0]["attacks"]]
    col_w, row_h, left, top = 210, 46, 250, 128
    width = left + col_w * len(mechs) + 30
    height = top + row_h * len(attacks) + 70
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" font-family="Inter,Segoe UI,Helvetica,Arial,sans-serif">',
        f'<rect width="{width}" height="{height}" rx="18" fill="{BG}" stroke="{LINE}"/>',
        f'<text x="28" y="44" font-size="22" font-weight="700" fill="{INK}">Windtunnel scorecard</text>',
        f'<text x="28" y="70" font-size="13" fill="{MUTED}">Attacker profit vs an honest twin with the same '
        f"resources. PASS = the attack does not pay (gain ≤ {data['config']['tolerance'] * 100:.0f}%).</text>",
    ]
    for k, m in enumerate(mechs):
        x = left + k * col_w + col_w / 2
        ok = m["passed"] == m["total"]
        out.append(
            f'<text x="{x}" y="{top - 32}" font-size="14" font-weight="700" fill="{INK}" '
            f'text-anchor="middle">{escape(m["name"])}</text>'
        )
        out.append(
            f'<text x="{x}" y="{top - 13}" font-size="12" fill="{PASS_C if ok else FAIL_C}" '
            f'text-anchor="middle" font-weight="600">{m["passed"]}/{m["total"]} attacks blocked</text>'
        )
    for r, (aid, title, side) in enumerate(attacks):
        y = top + r * row_h
        out.append(
            f'<text x="28" y="{y + 28}" font-size="14" fill="{INK}" font-weight="600">{escape(title)}</text>'
        )
        out.append(
            f'<text x="{left - 16}" y="{y + 28}" font-size="11" fill="{MUTED}" '
            f'text-anchor="end">{side}</text>'
        )
        for k, m in enumerate(mechs):
            a = next(x for x in m["attacks"] if x["id"] == aid)
            ok = a["verdict"] == "PASS"
            c = PASS_C if ok else FAIL_C
            x0 = left + k * col_w + 10
            out.append(
                f'<rect x="{x0}" y="{y + 6}" width="{col_w - 20}" height="{row_h - 12}" rx="9" '
                f'fill="{c}" fill-opacity="0.12"/>'
            )
            out.append(
                f'<text x="{x0 + 14}" y="{y + 29}" font-size="13" font-weight="700" fill="{c}">'
                f"{'PASS' if ok else 'FAIL'}</text>"
            )
            out.append(
                f'<text x="{x0 + col_w - 34}" y="{y + 29}" font-size="13" fill="{INK}" '
                f'text-anchor="end" font-variant-numeric="tabular-nums">{_pct(a["gain"])}</text>'
            )
    fy = top + row_h * len(attacks) + 36
    cfg = data["config"]
    out.append(
        f'<text x="28" y="{fy}" font-size="11" fill="{MUTED}">Yuma Consensus: {escape(data["yuma_source"])}'
        f" · {cfg['seeds']} seeds × {cfg['epochs']} tempos · {cfg['validators']} validators, "
        f"{cfg['miners']} miners</text>"
    )
    out.append("</svg>")
    return "\n".join(out)


def write_outputs(data: dict[str, Any], out_dir: Path) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {
        "json": out_dir / "report.json",
        "svg": out_dir / "scorecard.svg",
        "html": out_dir / "index.html",
    }
    paths["json"].write_text(json.dumps(data, indent=1))
    paths["svg"].write_text(scorecard_svg(data))
    paths["html"].write_text(viewer_html(data))
    return paths


def step_summary_markdown(data: dict[str, Any]) -> str:
    lines = ["## Windtunnel", ""]
    for m in data["mechanisms"]:
        lines.append(f"### `{m['name']}`: {m['passed']}/{m['total']} attacks blocked")
        lines.append("")
        lines.append("| Attack | Side | Gain vs honest twin | Verdict |")
        lines.append("|---|---|---:|---|")
        for a in m["attacks"]:
            mark = "PASS" if a["verdict"] == "PASS" else "**FAIL**"
            lines.append(
                f"| {a['title']} | {a['side']} | {_pct(a['gain'])} ± {a['gain_stderr'] * 100:.1f} | {mark} |"
            )
        lines.append("")
    return "\n".join(lines)


def viewer_html(data: dict[str, Any]) -> str:
    payload = json.dumps(data).replace("</", "<\\/")
    return _VIEWER.replace("__DATA__", payload)


_VIEWER = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Windtunnel · attack-test your Bittensor incentive mechanism</title>
<meta name="description" content="Offline wind tunnel for Bittensor subnet incentive mechanisms: a faithful Yuma Consensus port plus an attack library, with a CI gate.">
<style>
:root{--bg:#0a0e1a;--panel:#111729;--panel2:#0d1324;--ink:#eef1f8;--muted:#8d97ad;--line:#1f2840;
--pass:#2ad38b;--fail:#ff5c64;--acc:#7c9cff;--acc2:#ffb547}
*{box-sizing:border-box}html,body{margin:0;background:var(--bg);color:var(--ink);
font:15px/1.5 Inter,ui-sans-serif,system-ui,-apple-system,Segoe UI,Helvetica,Arial,sans-serif}
.wrap{max-width:1180px;margin:0 auto;padding:36px 28px 60px}
header{display:flex;align-items:flex-end;justify-content:space-between;gap:24px;flex-wrap:wrap}
.brand{display:flex;align-items:center;gap:14px}
.logo{width:44px;height:44px;border-radius:12px;background:linear-gradient(135deg,#7c9cff,#2ad38b);display:grid;place-items:center}
h1{font-size:30px;margin:0;letter-spacing:-.02em}
.sub{color:var(--muted);margin:4px 0 0}
.chips{display:flex;gap:8px;flex-wrap:wrap}
.chip{background:var(--panel);border:1px solid var(--line);border-radius:999px;padding:6px 12px;color:var(--muted);font-size:13px}
.chip b{color:var(--ink);font-weight:600}
.grid{display:grid;grid-template-columns:1.05fr 1fr;gap:22px;margin-top:28px}
@media (max-width:900px){.grid{grid-template-columns:1fr}}
.card{background:var(--panel);border:1px solid var(--line);border-radius:18px;padding:20px}
.card h2{font-size:15px;margin:0 0 14px;color:var(--muted);font-weight:600;letter-spacing:.01em}
table{width:100%;border-collapse:separate;border-spacing:0 8px}
th{font-size:12px;color:var(--muted);font-weight:600;text-align:center;padding:0 6px}
th:first-child{text-align:left}
td.att{font-weight:600;padding-right:8px}
td.att small{display:block;color:var(--muted);font-weight:400;font-size:12px}
.cell{display:flex;justify-content:space-between;align-items:center;border-radius:11px;padding:10px 12px;cursor:pointer;
border:1px solid transparent;transition:transform .12s, border-color .12s;font-variant-numeric:tabular-nums;min-width:120px}
.cell:hover{transform:translateY(-1px)}
.cell.pass{background:rgba(42,211,139,.12);color:var(--pass)}
.cell.fail{background:rgba(255,92,100,.13);color:var(--fail)}
.cell.sel{border-color:var(--ink)}
.cell b{font-size:12px;letter-spacing:.04em}
.cell span{color:var(--ink);font-weight:600}
.score{font-size:13px;font-weight:700}
.score.ok{color:var(--pass)}.score.bad{color:var(--fail)}
#detail h3{margin:0;font-size:20px}
#detail .meta{color:var(--muted);font-size:13px;margin:4px 0 12px}
.big{display:flex;gap:14px;margin:14px 0}
.kpi{flex:1;background:var(--panel2);border:1px solid var(--line);border-radius:14px;padding:12px 14px}
.kpi div{color:var(--muted);font-size:12px}.kpi strong{font-size:24px;font-variant-numeric:tabular-nums}
svg text{fill:var(--muted);font-size:11px}
.legend{display:flex;gap:16px;font-size:12px;color:var(--muted);margin-top:6px}
.legend i{display:inline-block;width:18px;height:3px;border-radius:2px;margin-right:6px;vertical-align:middle}
.mech{margin-top:22px;display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:16px}
.mech .card p{margin:6px 0 0;color:var(--muted);font-size:13px}
.mech code{word-break:break-all}
code{background:var(--panel2);border:1px solid var(--line);border-radius:7px;padding:1px 6px;font-size:12.5px}
pre{background:var(--panel2);border:1px solid var(--line);border-radius:12px;padding:14px;overflow:auto;font-size:13px;color:#cfe0ff}
footer{margin-top:30px;color:var(--muted);font-size:12.5px}
a{color:var(--acc)}
</style>
</head>
<body>
<div class="wrap">
<header>
  <div class="brand">
    <div class="logo"><svg width="26" height="26" viewBox="0 0 26 26" fill="none"><path d="M3 9h13a3 3 0 1 0-3-3M3 14h18a3 3 0 1 1-3 3M3 19h9" stroke="#0a0e1a" stroke-width="2.4" stroke-linecap="round"/></svg></div>
    <div><h1>Windtunnel</h1><p class="sub">Attack-test a Bittensor incentive mechanism before mainnet does.</p></div>
  </div>
  <div class="chips" id="chips"></div>
</header>
<div class="grid">
  <div class="card"><h2>Which attacks pay? (attacker profit vs an honest twin, click a cell)</h2><table id="matrix"></table></div>
  <div class="card" id="detail"></div>
</div>
<div class="mech" id="mechs"></div>
<div class="card" style="margin-top:22px"><h2>Run it on your subnet</h2>
<pre>uvx --from git+https://github.com/lcbasu/bittensor-windtunnel windtunnel run my_subnet.py:MyMechanism
windtunnel ci my_subnet.py:MyMechanism   # exit 1 if any attack out-earns honest work
windtunnel import --netuid 64            # read a live subnet (read-only), then: windtunnel run --scenario scenarios/sn64-finney.json</pre>
<p style="margin:10px 0 0;color:var(--muted);font-size:13.5px">New: <a href="subnets/">real subnets in the wind tunnel</a>, three live subnets imported read-only and stress-tested under the six modelled attacks.</p></div>
<footer id="foot"></footer>
</div>
<script>
const D = __DATA__;
const M = D.mechanisms, A = M[0].attacks.map(a => a.id);
const pct = g => (g >= 0 ? "+" : "") + (g * 100).toFixed(0) + "%";
const $ = s => document.querySelector(s);
const c = D.config;
$("#chips").innerHTML = [
  ["Yuma", "subtensor v508"], ["Seeds", c.seeds], ["Tempos", c.epochs], ["Neurons", (c.validators + c.miners) + "+"], ["Tolerance", (c.tolerance*100).toFixed(0) + "%"]
].map(([k, v]) => `<span class="chip">${k} <b>${v}</b></span>`).join("");
let html = "<tr><th>Attack</th>" + M.map(m => `<th>${m.name}<div class="score ${m.ok ? "ok" : "bad"}">${m.passed}/${m.total} blocked</div></th>`).join("") + "</tr>";
for (const id of A) {
  const a0 = M[0].attacks.find(a => a.id === id);
  html += `<tr><td class="att">${a0.title}<small>${a0.side}</small></td>`;
  M.forEach((m, k) => {
    const a = m.attacks.find(x => x.id === id), ok = a.verdict === "PASS";
    html += `<td><div class="cell ${ok ? "pass" : "fail"}" data-m="${k}" data-a="${id}"><b>${a.verdict}</b><span>${pct(a.gain)}</span></div></td>`;
  });
  html += "</tr>";
}
$("#matrix").innerHTML = html;
$("#mechs").innerHTML = M.map(m => `<div class="card"><h2>${m.name}</h2><div class="score ${m.ok ? "ok" : "bad"}">${m.passed}/${m.total} attacks blocked · ${m.seconds}s</div><p>${m.description}</p><p>Chain: ${m.chain}${m.commit_reveal_answers ? " · commit-reveal answers" : ""}</p><p><code>${m.spec}</code></p></div>`).join("");
$("#foot").innerHTML = `Yuma Consensus port: ${D.yuma_source}. Verified against subtensor's own epoch test vectors (<code>windtunnel verify</code>). ${D.tool} ${D.version} · <a href="https://github.com/lcbasu/bittensor-windtunnel">source</a>`;

function chart(series, colors, h = 170) {
  const w = 520, p = 30, all = series.flat().filter(v => v !== null);
  let lo = Math.min(0, ...all), hi = Math.max(...all); if (hi - lo < 1e-9) hi = lo + 1;
  const n = series[0].length, X = i => p + i * (w - p - 8) / (n - 1), Y = v => h - 20 - (v - lo) / (hi - lo) * (h - 34);
  let s = `<svg viewBox="0 0 ${w} ${h}" width="100%"><line x1="${p}" x2="${w-8}" y1="${Y(0)}" y2="${Y(0)}" stroke="#2a3452"/>`;
  s += `<line x1="${X(c.warmup)}" x2="${X(c.warmup)}" y1="8" y2="${h-20}" stroke="#2a3452" stroke-dasharray="3 4"/><text x="${X(c.warmup)+4}" y="16">warm-up ends</text>`;
  series.forEach((ys, k) => {
    const d = ys.map((v, i) => v === null ? "" : `${i ? "L" : "M"}${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join("");
    s += `<path d="${d}" fill="none" stroke="${colors[k]}" stroke-width="2.2" stroke-linejoin="round"/>`;
  });
  s += `<text x="${p}" y="${h-4}">tempo 0</text><text x="${w-8}" y="${h-4}" text-anchor="end">tempo ${n-1}</text>`;
  s += `<text x="2" y="${Y(hi)+4}">${hi.toFixed(3)}</text><text x="2" y="${Y(lo)}">${lo.toFixed(3)}</text></svg>`;
  return s;
}
function show(k, id) {
  document.querySelectorAll(".cell").forEach(e => e.classList.toggle("sel", e.dataset.m == k && e.dataset.a == id));
  const m = M[k], a = m.attacks.find(x => x.id === id), ok = a.verdict === "PASS";
  let h = `<h3>${a.title} vs ${m.name}</h3><div class="meta">${a.summary}<br>Twin: ${a.twin}.</div>`;
  h += `<div class="big"><div class="kpi"><div>Gain vs honest twin</div><strong style="color:var(--${ok ? "pass" : "fail"})">${pct(a.gain)}</strong></div>`;
  h += `<div class="kpi"><div>Verdict</div><strong style="color:var(--${ok ? "pass" : "fail"})">${ok ? "Does not pay" : "Pays"}</strong></div>`;
  h += `<div class="kpi"><div>Std. error (${a.seeds.length} seeds)</div><strong>±${(a.gain_stderr*100).toFixed(1)}%</strong></div></div>`;
  h += `<h2 style="margin:10px 0 0;font-size:13px;color:var(--muted)">Profit per tempo (emission share − operating cost)</h2>` + chart([a.attacker_profit, a.twin_profit], ["#ff5c64", "#2ad38b"]);
  h += `<div class="legend"><span><i style="background:#ff5c64"></i>attacker</span><span><i style="background:#2ad38b"></i>honest twin</span></div>`;
  if (a.attacker_vtrust) {
    h += `<h2 style="margin:14px 0 0;font-size:13px;color:var(--muted)">Validator trust (Yuma)</h2>` + chart([a.attacker_vtrust, a.twin_vtrust], ["#ff5c64", "#2ad38b"], 130);
  }
  $("#detail").innerHTML = h;
}
document.querySelectorAll(".cell").forEach(e => e.onclick = () => show(+e.dataset.m, e.dataset.a));
const firstFail = (() => { for (const id of A) { const a = M[0].attacks.find(x => x.id === id); if (a.verdict === "FAIL") return id; } return A[0]; })();
show(0, firstFail);
</script>
</body>
</html>
"""
