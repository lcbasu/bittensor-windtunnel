// Render film.html to video: node film/render.cjs [fps] [scale] [from] [to]
// Serves the repo over http (so the viewer iframe is same-origin), seeks every frame,
// grabs the compositor surface over CDP and pipes PNGs into ffmpeg. Output: film/out/picture.mp4
// Mux: ffmpeg -i film/out/picture.mp4 -i film/out/score.wav -c:v copy -c:a aac -b:a 192k -shortest out.mp4
const { chromium } = require("playwright");
const { spawn } = require("child_process");
const http = require("http");
const fs = require("fs");
const path = require("path");
const ROOT = path.resolve(__dirname, "..");
const FPS = +(process.argv[2] || 30), SCALE = +(process.argv[3] || 1);
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".json": "application/json", ".svg": "image/svg+xml", ".woff2": "font/woff2", ".png": "image/png" };
const server = http.createServer((req, res) => {
  const p = path.join(ROOT, decodeURIComponent(req.url.split("?")[0]));
  if (!p.startsWith(ROOT) || !fs.existsSync(p) || fs.statSync(p).isDirectory()) { res.writeHead(404); return res.end(); }
  res.writeHead(200, { "content-type": TYPES[path.extname(p)] || "application/octet-stream" }); fs.createReadStream(p).pipe(res);
});
(async () => {
  await new Promise((r) => server.listen(8765, "127.0.0.1", r));
  // Playwright's bundled Chromium by default; CHANNEL=chrome to use an installed Chrome instead.
  const browser = await chromium.launch({ headless: true, ...(process.env.CHANNEL ? { channel: process.env.CHANNEL } : {}) });
  const page = await browser.newPage({ viewport: { width: 1920, height: 1080 }, deviceScaleFactor: SCALE });
  await page.goto("http://127.0.0.1:8765/film/film.html", { waitUntil: "load" });
  await page.evaluate(() => document.fonts.ready);
  await page.waitForFunction(() => { const w = document.getElementById("viewer").contentWindow; return w && typeof w.show === "function"; });
  await page.waitForTimeout(500);
  const total = await page.evaluate(() => window.TIMELINE.total);
  const from = +(process.argv[4] || 0), to = +(process.argv[5] || total);
  const cdp = await page.context().newCDPSession(page);
  const stills = process.env.STILLS;  // comma list of times -> PNGs instead of video
  if (stills) {
    for (const t of stills.split(",").map(Number)) {
      await page.evaluate((t) => new Promise((r) => { window.seek(t); requestAnimationFrame(() => requestAnimationFrame(r)); }), t);
      await page.waitForTimeout(150);
      const s = await cdp.send("Page.captureScreenshot", { format: "png", fromSurface: true, clip: { x: 0, y: 0, width: 1920, height: 1080, scale: SCALE } });
      fs.writeFileSync(path.join(ROOT, "film/out", `still-${t}.png`), Buffer.from(s.data, "base64"));
    }
    await browser.close(); server.close(); return;
  }
  const out = path.join(ROOT, "film/out/picture.mp4");
  const ff = spawn("ffmpeg", ["-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", String(FPS), "-c:v", "png", "-i", "-",
    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", "-preset", "medium", "-r", String(FPS), out], { stdio: ["pipe", "inherit", "inherit"] });
  const n0 = Math.round(from * FPS), n1 = Math.round(to * FPS);
  const t0 = Date.now();
  for (let i = n0; i < n1; i++) {
    await page.evaluate((t) => new Promise((r) => { window.seek(t); requestAnimationFrame(() => requestAnimationFrame(r)); }), i / FPS);
    const s = await cdp.send("Page.captureScreenshot", { format: "png", fromSurface: true, optimizeForSpeed: true, clip: { x: 0, y: 0, width: 1920, height: 1080, scale: SCALE } });
    const buf = Buffer.from(s.data, "base64");
    if (!ff.stdin.write(buf)) await new Promise((r) => ff.stdin.once("drain", r));
    if (i % 300 === 0) console.log(`frame ${i}/${n1} ${((Date.now() - t0) / 1000).toFixed(0)}s`);
  }
  ff.stdin.end(); await new Promise((r) => ff.on("close", r));
  await browser.close(); server.close();
  console.log("picture done", out);
})();
