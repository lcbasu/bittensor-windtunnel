// Every frame is a pure function of t (seconds): window.seek(t) sets the whole stage.
// Terminal text is the real, captured CLI output (film/terminal.json -> terminal.js).
(function () {
  const $ = (id) => document.getElementById(id);
  const clamp = (x, a = 0, b = 1) => Math.max(a, Math.min(b, x));
  const ease = (x) => { x = clamp(x); return x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2; };
  const css = (el, o) => { for (const k in o) el.style[k] = o[k]; };
  const rise = (el, t, a, dur = 0.7, dy = 26) => { const p = ease((t - a) / dur); css(el, { opacity: p, transform: `translateY(${(1 - p) * dy}px)` }); };

  const S = {
    hook: [0, 8.5], attacks: [8.5, 19.5], how: [19.5, 31], verify: [31, 42], naive: [42, 62],
    viewer: [62, 87], fix: [87, 103], ci: [103, 119], close: [119, 129],
  };
  // v2 re-cut: a new 9.75 s hook leads with the strongest number, the original scenes follow
  // 1.5 s later than in v1, and a new real-subnet scene sits before the close.
  const SHIFT = 1.5, HOOK_END = 9.75, REAL = [120.5, 142.5], CLOSE_SHIFT = 23.5;
  const TOTAL = 152.5;
  window.TIMELINE = { total: TOTAL, scenes: S, shift: SHIFT, real: REAL };
  const CAPS2 = [
    [0.9, 4.9, "One model on four hotkeys earns <b>+591%</b> more than honest work."],
    [5.1, 9.5, "Windtunnel catches it offline. The hardened subnet <b>blocks it</b>."],
    [121.6, 127.4, "New: <b>windtunnel import</b> reads a live subnet. Read-only: no wallet, no keys."],
    [127.4, 132.4, "From on-chain weights, the Yuma port reproduces on-chain incentive: <b>r = 1.000</b>."],
    [132.8, 137.4, "Three live subnets: the weight copier's edge shrinks as the reveal period grows."],
    [137.7, 142.2, "A stress test of chain parameters under modelled attacks, not a verdict on any subnet."],
  ];

  const CAPS = [
    [10.3, 19.1, "Copycats, Sybil swarms, snipers and weight copiers drain honest emission."],
    [21.2, 30.6, "Windtunnel runs your reward logic against them, through Yuma Consensus."],
    [32.6, 41.6, "Fidelity first: it replays subtensor's own epoch tests, and <b>matches</b>."],
    [44.2, 52.2, "A naive prediction subnet: <b>5 of 6 attacks pay</b>."],
    [52.6, 61.6, "One model on four hotkeys earns <b>+591%</b> over the same model on one."],
    [63.2, 71.2, "Every result opens in the viewer: attacker vs honest twin, tempo by tempo."],
    [71.6, 79.2, "A weight copier skips the work and still earns <b>+13%</b> under Yuma 2 defaults."],
    [79.6, 86.6, "A collusion ring gets clipped by Yuma's κ-median and <b>loses 57%</b>."],
    [88.2, 95.0, "One line, a deadline, stops the sniper: <b>2 of 6</b> blocked."],
    [95.4, 102.6, "Commit-reveal, shared duplicate rewards, Yuma 3, 6-tempo reveal: <b>6 of 6</b>."],
    [104.2, 111.0, "Gate every merge: a change that lets an attack pay fails CI."],
    [111.4, 118.6, "Fix it and the gate goes green. No chain, no TAO, no API keys."],
  ];

  // ---------- wind streams + glows ----------
  const STREAMS = [];
  { let s = 7; const r = () => ((s = (s * 16807) % 2147483647) / 2147483647);
    for (let i = 0; i < 28; i++) { const el = document.createElement("i"); $("streams").appendChild(el);
      STREAMS.push({ el, y: r() * 1080, w: 160 + r() * 420, v: 90 + r() * 260, x0: r() * 2400, o: 0.15 + r() * 0.45 }); } }

  // ---------- attack cards ----------
  const ICON = {
    copy: '<rect x="8" y="8" width="22" height="26" rx="4" stroke="#ff5c64" stroke-width="3"/><rect x="18" y="16" width="22" height="26" rx="4" fill="#0f1528" stroke="#ff5c64" stroke-width="3"/>',
    sybil: '<circle cx="14" cy="16" r="6" stroke="#ff5c64" stroke-width="3"/><circle cx="34" cy="16" r="6" stroke="#ff5c64" stroke-width="3"/><circle cx="14" cy="34" r="6" stroke="#ff5c64" stroke-width="3"/><circle cx="34" cy="34" r="6" stroke="#ff5c64" stroke-width="3"/>',
    snipe: '<circle cx="24" cy="24" r="14" stroke="#ff5c64" stroke-width="3"/><path d="M24 4v10M24 34v10M4 24h10M34 24h10" stroke="#ff5c64" stroke-width="3" stroke-linecap="round"/>',
    lazy: '<path d="M10 34h28M14 26h20M18 18h12" stroke="#ff5c64" stroke-width="3" stroke-linecap="round"/>',
    weights: '<path d="M8 38V24M18 38V14M28 38V20M38 38V10" stroke="#ff5c64" stroke-width="4" stroke-linecap="round"/>',
    ring: '<circle cx="24" cy="24" r="15" stroke="#ff5c64" stroke-width="3" stroke-dasharray="6 5"/><circle cx="24" cy="9" r="4" fill="#ff5c64"/><circle cx="37" cy="31" r="4" fill="#ff5c64"/><circle cx="11" cy="31" r="4" fill="#ff5c64"/>',
  };
  const CARDS = [
    ["copy", "Copycat miner", "resubmits the top answer"], ["sybil", "Sybil swarm", "one model, many hotkeys"],
    ["snipe", "Late-truth sniper", "answers after the reveal"], ["lazy", "Low-effort miner", "no model at all"],
    ["weights", "Weight copier", "validates nothing"], ["ring", "Collusion ring", "votes for its own miners"],
  ];
  $("att-cards").innerHTML = CARDS.map(([ic, b, s]) => `<div class="acard"><div class="ic"><svg width="48" height="48" viewBox="0 0 48 48" fill="none">${ICON[ic]}</svg></div><div><b>${b}</b><span>${s}</span></div></div>`).join("");
  const cardEls = [...document.querySelectorAll(".acard")];
  const flowEls = [...$("how-flow").children];

  // ---------- terminals ----------
  const T = window.TERM;
  const PROMPT = '<span class="prompt">$</span> ';
  function term(el, sess, t0, t, opt = {}) {
    const cps = opt.cps || 26, delay = opt.delay || 0.7, step = opt.step || 0.085;
    const dt = t - t0;
    const cmd = sess.cmd;
    const typed = Math.max(0, Math.min(cmd.length, Math.floor(dt * cps)));
    const cmdDone = cmd.length / cps;
    let out = PROMPT + cmd.slice(0, typed);
    const blink = Math.floor(t * 2) % 2 === 0;
    if (dt < cmdDone + 0.25) { el.innerHTML = out + (blink || typed < cmd.length ? '<span class="cursor"></span>' : ""); return; }
    const n = Math.max(0, Math.floor((dt - cmdDone - delay) / step) + 1);
    const lines = sess.lines.slice(0, Math.min(sess.lines.length, dt - cmdDone < delay ? 0 : n));
    out += "\n" + lines.join("\n");
    if (lines.length === sess.lines.length) out += "\n" + PROMPT + (blink ? '<span class="cursor"></span>' : "");
    el.innerHTML = out;
  }

  // ---------- viewer clicks ----------
  const CLICKS = [[64.2, 0, "sybil"], [72.4, 0, "weight_copy"], [80.4, 2, "collusion"]];
  const BX = 110, BY = 70 + 56, SC = 1.18;
  let lastSel = "";
  function cellPos(k, id) {
    const w = $("viewer").contentWindow; if (!w || !w.document) return [960, 540];
    const el = w.document.querySelector(`.cell[data-m="${k}"][data-a="${id}"]`); if (!el) return [960, 540];
    const r = el.getBoundingClientRect();
    return [BX + (r.left + r.width * 0.62) * SC, BY + (r.top + r.height * 0.55) * SC];
  }
  function viewer(t) {
    const w = $("viewer").contentWindow;
    let sel = null;
    for (const c of CLICKS) if (t >= c[0]) sel = c;
    const key = sel ? sel[1] + ":" + sel[2] : "init";
    if (w && w.show && key !== lastSel) { if (sel) w.show(sel[1], sel[2]); else w.show(0, "copycat"); lastSel = key; }
    // mouse path: rest -> each target, arriving 0.15 s before the click
    let from = [1500, 900], to = from, p = 1;
    for (let i = 0; i < CLICKS.length; i++) {
      const [tc, k, id] = CLICKS[i];
      const tgt = cellPos(k, id);
      const start = tc - 1.1, end = tc - 0.15;
      if (t < start) { to = from; p = 1; break; }
      if (t <= end) { to = tgt; p = ease((t - start) / (end - start)); break; }
      from = tgt; to = tgt; p = 1;
    }
    const x = from[0] + (to[0] - from[0]) * p, y = from[1] + (to[1] - from[1]) * p;
    let press = 1;
    for (const c of CLICKS) { const d = t - c[0]; if (d > -0.12 && d < 0.12) press = 0.82; }
    css($("mouse"), { opacity: clamp((t - 62.6) / 0.4) * clamp((86.6 - t) / 0.4), left: x + "px", top: y + "px", transform: `scale(${press})` });
  }

  // ---------- seek ----------
  function seekOld(t, tb) {
    // background
    css($("glow1"), { left: 900 + Math.sin(tb * 0.13) * 260 - 550 + "px", top: 200 + Math.cos(tb * 0.11) * 160 - 550 + "px" });
    css($("glow2"), { left: 1300 + Math.cos(tb * 0.09) * 300 - 450 + "px", top: 700 + Math.sin(tb * 0.12) * 140 - 450 + "px" });
    const sOp = t < S.verify[0] || t > S.close[0] ? 1 : 0.35;
    for (const s of STREAMS) { const x = ((s.x0 + s.v * tb) % 2600) - 400; css(s.el, { left: x + "px", top: s.y + "px", width: s.w + "px", opacity: s.o * sOp }); }

    for (const id in S) {
      const [a, b] = S[id];
      const op = clamp((t - a + 0.25) / 0.5) * clamp((b + 0.25 - t) / 0.5);
      const el = $("s-" + id); el.style.opacity = id === "hook" ? clamp((b + 0.25 - t) / 0.5) * clamp(t / 0.5) : op;
      el.style.visibility = op > 0 || (id === "hook" && t < b + 0.3) ? "visible" : "hidden";
    }
    // hook
    rise($("hook-k"), t, 0.3); rise($("hook-a"), t, 0.8, 0.9, 40); rise($("hook-b"), t, 2.6);
    // attacks
    rise($("att-t"), t, S.attacks[0] + 0.2);
    cardEls.forEach((el, i) => rise(el, t, S.attacks[0] + 0.9 + i * 0.35, 0.6, 30));
    // how
    rise($("how-t"), t, S.how[0] + 0.2);
    flowEls.forEach((el, i) => rise(el, t, S.how[0] + 1.0 + i * 0.55, 0.6, 20));
    // terminals
    if (t > S.verify[0] - 0.3 && t < S.verify[1] + 0.3) term($("t-verify"), T.verify, S.verify[0] + 0.6, t, { step: 0.35, delay: 0.9 });
    if (t > S.naive[0] - 0.3 && t < S.naive[1] + 0.3) term($("t-naive"), T.naive, S.naive[0] + 0.6, t, { delay: 1.1, step: 0.11 });
    { const on = clamp((t - 52.6) / 0.3) * clamp((61.6 - t) / 0.3);
      css($("hl-naive"), { left: "176px", top: 120 + 52 + 26 + 36 * 7 - 3 + "px", width: "1568px", height: "42px", opacity: on }); }
    // viewer
    if (t > S.viewer[0] - 0.5 && t < S.viewer[1] + 0.5) viewer(t);
    else css($("mouse"), { opacity: 0 });
    // fix: highlight deadline column, then hardened column (scorecard.svg geometry x1.617)
    { const k = t < 95.2 ? 1 : 2, sc = 1400 / 910;
      const on = t < 95.2 ? clamp((t - 88.2) / 0.3) * clamp((95.0 - t) / 0.3) : clamp((t - 95.4) / 0.3) * clamp((102.6 - t) / 0.3);
      css($("colhl"), { left: (250 + 210 * k + 3) * sc + "px", top: 66 * sc + "px", width: 204 * sc + "px", height: 346 * sc + "px", opacity: on }); }
    // ci
    if (t > S.ci[0] - 0.3 && t < S.ci[1] + 0.3) {
      if (t < 111.2) term($("t-ci"), T.ci_naive, S.ci[0] + 0.5, t, { delay: 0.9, step: 0.09, cps: 30 });
      else term($("t-ci"), T.ci_hard, 111.3, t, { delay: 1.2, step: 0.09, cps: 30 });
      const fail = t < 111.2;
      const shown = fail ? t > 108.0 : t > 115.0;
      $("badge").innerHTML = fail ? "✗ Windtunnel gate failed" : "✓ Windtunnel gate passed";
      css($("badge"), { opacity: shown ? 1 : 0, background: fail ? "rgba(255,92,100,.16)" : "rgba(42,211,139,.16)", color: fail ? "#ff5c64" : "#2ad38b" });
      rise($("yaml"), t, S.ci[0] + 0.4, 0.7, 20);
    }
    // close
    rise($("close-a"), t, S.close[0] + 0.3); rise($("close-b"), t, S.close[0] + 0.9);
    rise($("close-c"), t, S.close[0] + 1.6); rise($("close-d"), t, S.close[0] + 2.3);
    // captions
    let cap = null;
    for (const c of CAPS) if (t >= c[0] - 0.25 && t <= c[1] + 0.25) cap = c;
    if (cap) { $("capt").innerHTML = cap[2]; const o = clamp((t - cap[0] + 0.25) / 0.3) * clamp((cap[1] + 0.25 - t) / 0.3);
      css($("cap"), { opacity: o, transform: `translateY(${(1 - o) * 12}px)` }); }
    else css($("cap"), { opacity: 0 });
  }

  function sceneOp(t, a, b) { return clamp((t - a + 0.25) / 0.5) * clamp((b + 0.25 - t) / 0.5); }
  function show(el, op) { el.style.opacity = op; el.style.visibility = op > 0 ? "visible" : "hidden"; }
  let lastScroll = -1;
  window.seek = function (t) {
    // map film time to the v1 timeline the original scenes were authored against
    let u;
    if (t < HOOK_END) u = -10;
    else if (t < REAL[0]) u = t - SHIFT;
    else if (t < REAL[1]) u = 1000;  // every v1 scene hidden
    else u = t - CLOSE_SHIFT;
    seekOld(u, t);
    // hook v2
    const hop = clamp(t / 0.3) * clamp((HOOK_END + 0.2 - t) / 0.45);
    show($("s-hook2"), hop);
    rise($("h2-k"), t, 0.05, 0.5, 16); rise($("h2-a"), t, 0.35, 0.55, 40); rise($("h2-b"), t, 3.4, 0.6, 40); rise($("h2-c"), t, 6.0, 0.7);
    { const p = ease((t - 0.45) / 0.8); $("h2-num").textContent = "+" + Math.round(591 * p) + "%"; }
    // real subnets
    const rop = sceneOp(t, REAL[0], REAL[1]);
    show($("s-real"), rop);
    if (rop > 0) {
            if (t < 126.8) term($("t-real"), T.import, REAL[0] + 0.6, t, { delay: 1.6, step: 0.35, cps: 28 });
      else term($("t-real"), T.verify_live, 126.9, t, { delay: 0.4, step: 0.2, cps: 90 });
      const b = clamp((t - 132.6) / 0.5);
      css($("real-k"), { opacity: Math.min(clamp((t - REAL[0] - 0.2) / 0.6), 1 - b) });
      css($("real-browser"), { opacity: b, transform: `translateY(${(1 - b) * 30}px)` });
      css($("real-term"), { opacity: 1 - b });
      const w = $("subnets").contentWindow;
      if (w && w.scrollTo) { const y = Math.round(clamp((t - 133.6) / 6.5) * 640); if (y !== lastScroll) { w.scrollTo(0, y); lastScroll = y; } }
    }
    // v2 captions override when a v2 scene is on screen
    let cap = null;
    for (const c of CAPS2) if (t >= c[0] - 0.25 && t <= c[1] + 0.25) cap = c;
    if (cap) { $("capt").innerHTML = cap[2]; const o = clamp((t - cap[0] + 0.25) / 0.3) * clamp((cap[1] + 0.25 - t) / 0.3);
      css($("cap"), { opacity: o, transform: `translateY(${(1 - o) * 12}px)` }); }
  };
  window.seek(0);
})();
