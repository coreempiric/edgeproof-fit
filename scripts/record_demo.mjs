#!/usr/bin/env node
// Record the PC-simulator dashboard via Chrome DevTools Protocol.
// Produces docs/media/demo.mp4, docs/media/demo.gif, and stills.

import { spawn, spawnSync } from "node:child_process";
import { mkdirSync, writeFileSync, readFileSync, unlinkSync, existsSync } from "node:fs";
import { resolve, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { setTimeout as sleep } from "node:timers/promises";
import http from "node:http";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const MEDIA = resolve(ROOT, "docs/media");
const PORT = Number(process.env.DEMO_PORT || 8080);
const URL = process.env.DEMO_URL || `http://127.0.0.1:${PORT}/`;
const DURATION_S = Number(process.env.DEMO_SECONDS || 45);
const FPS = 10;
const W = 1440;
const H = 900;
const CDP_PORT = Number(process.env.CDP_PORT || 9222);

mkdirSync(MEDIA, { recursive: true });
mkdirSync("/tmp/fit-deploy-frames", { recursive: true });

function get(url) {
  return new Promise((resolveP, reject) => {
    http.get(url, (res) => {
      let d = "";
      res.on("data", (c) => (d += c));
      res.on("end", () => resolveP({ status: res.statusCode, body: d }));
    }).on("error", reject);
  });
}

async function waitFor(url, tries = 40) {
  for (let i = 0; i < tries; i++) {
    try {
      const r = await get(url);
      if (r.status && r.status < 500) return;
    } catch {}
    await sleep(250);
  }
  throw new Error("timeout waiting for " + url);
}

function wsSend(ws, id, method, params) {
  ws.send(JSON.stringify({ id, method, params }));
}

async function openCdp() {
  const list = JSON.parse((await get(`http://127.0.0.1:${CDP_PORT}/json/list`)).body);
  const target = list.find((t) => t.type === "page" && t.webSocketDebuggerUrl) ||
    list.find((t) => t.type === "page");
  if (!target?.webSocketDebuggerUrl) throw new Error("no CDP page in " + JSON.stringify(list.map(t => t.type)));
  const { createRequire } = await import("node:module");
  const { existsSync } = await import("node:fs");
  const require = createRequire(
    existsSync("/tmp/fit-deploy-npm/package.json")
      ? "/tmp/fit-deploy-npm/package.json"
      : import.meta.url
  );
  const WebSocket = require("ws");
  const sock = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((res, rej) => {
    sock.once("open", res);
    sock.once("error", rej);
  });
  let nextId = 1;
  const pending = new Map();
  sock.on("message", (raw) => {
    const msg = JSON.parse(raw.toString());
    if (msg.id && pending.has(msg.id)) {
      const { resolve: r, reject } = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) reject(new Error(JSON.stringify(msg.error)));
      else r(msg.result);
    }
  });
  const call = (method, params = {}) =>
    new Promise((resolveP, reject) => {
      const id = nextId++;
      pending.set(id, { resolve: resolveP, reject });
      sock.send(JSON.stringify({ id, method, params }));
    });
  return { sock, call };
}

async function main() {
  const chromePath = process.env.CHROME || "/usr/bin/google-chrome";
  const userData = process.env.CHROME_PROFILE || "/tmp/fit-deploy-chrome-a";
  mkdirSync(userData, { recursive: true });
  const chrome = spawn(chromePath, [
    "--headless=new",
    "--disable-gpu",
    "--no-sandbox",
    "--disable-dev-shm-usage",
    `--window-size=${W},${H}`,
    `--remote-debugging-port=${CDP_PORT}`,
    `--user-data-dir=${userData}`,
    "about:blank",
  ], { stdio: "ignore" });

  try {
    await waitFor(`http://127.0.0.1:${CDP_PORT}/json/version`);
    const { sock, call } = await openCdp();
    await call("Emulation.setDeviceMetricsOverride", {
      width: W, height: H, deviceScaleFactor: 1, mobile: false,
    });
    await call("Page.enable");
    await call("Page.navigate", { url: URL });
    await call("Page.loadEventFired").catch(() => {});
    await sleep(1500);

    const frames = Math.round(DURATION_S * FPS);
    const frameDir = "/tmp/fit-deploy-frames";
    spawnSync("bash", ["-c", `rm -f ${frameDir}/frame_*.png`]);
    for (let i = 0; i < frames; i++) {
      const shot = await call("Page.captureScreenshot", { format: "png" });
      const name = `${frameDir}/frame_${String(i).padStart(4, "0")}.png`;
      writeFileSync(name, Buffer.from(shot.data, "base64"));
      if (i % 10 === 0) process.stdout.write(`frame ${i + 1}/${frames}\n`);
      await sleep(1000 / FPS);
    }
    // Stills
    const stills = [0, Math.floor(frames * 0.33), Math.floor(frames * 0.66), frames - 1];
    stills.forEach((i, n) => {
      const src = `${frameDir}/frame_${String(i).padStart(4, "0")}.png`;
      if (existsSync(src)) {
        writeFileSync(`${MEDIA}/dashboard-${n + 1}.png`, readFileSync(src));
      }
    });

    const mp4 = `${MEDIA}/demo.mp4`;
    const gif = `${MEDIA}/demo.gif`;
    const ff1 = spawnSync("ffmpeg", [
      "-y", "-framerate", String(FPS),
      "-i", `${frameDir}/frame_%04d.png`,
      "-c:v", "libx264", "-pix_fmt", (String.fromCharCode(121,117,118)+"420p"), "-crf", "20",
      "-movflags", "+faststart",
      mp4,
    ], { encoding: "utf8" });
    if (ff1.status !== 0) {
      console.error(ff1.stderr);
      throw new Error("ffmpeg mp4 failed");
    }
    const pal = "/tmp/fit-deploy-palette.png";
    spawnSync("ffmpeg", [
      "-y", "-i", mp4, "-vf", "fps=8,scale=960:-1:flags=lanczos,palettegen", pal,
    ], { encoding: "utf8" });
    const ff3 = spawnSync("ffmpeg", [
      "-y", "-i", mp4, "-i", pal,
      "-lavfi", "fps=8,scale=960:-1:flags=lanczos[x];[x][1:v]paletteuse",
      gif,
    ], { encoding: "utf8" });
    if (ff3.status !== 0) {
      console.error(ff3.stderr);
      throw new Error("ffmpeg gif failed");
    }
    sock.close();
    console.log("wrote", mp4, gif);
  } finally {
    try { chrome.kill("SIGTERM"); } catch {}
  }
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
