#!/usr/bin/env python3
"""PC simulator: same dashboard and JSON API, no board required.

Replays the exported windows through the same int8 TFLite model.
Host-side latency is labelled "host, not target".

Usage (from repo root):
  python sim/server.py            # http://127.0.0.1:8080
  python sim/server.py --port 8080 --host 127.0.0.1
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")
os.environ.setdefault("TF_ENABLE_ONEDNN_OPTS", "0")

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
MODEL_DIR = ROOT / "model"
sys.path.insert(0, str(MODEL_DIR))

from common import (  # noqa: E402
    ARTIFACTS,
    CLASS_NAMES,
    DISPLAY_POINTS,
    N_BANDS,
    WEB_DIR,
    extract_features,
    standardize,
)

START_MS = time.time()


def load_artifacts():
    import tensorflow as tf

    tflite = (ARTIFACTS / "model_int8.tflite").read_bytes()
    replay = np.load(ARTIFACTS / "replay.npz")
    data = np.load(ARTIFACTS / "dataset.npz")
    metrics = json.loads((ARTIFACTS / "metrics.json").read_text())
    interpreter = tf.lite.Interpreter(model_content=tflite)
    interpreter.allocate_tensors()
    return interpreter, replay, data, metrics


class Engine:
    def __init__(self, period_s: float = 0.20):
        self.interpreter, self.replay, self.data, self.metrics = load_artifacts()
        self.inp = self.interpreter.get_input_details()[0]
        self.out = self.interpreter.get_output_details()[0]
        self.mean = self.data["feat_mean"]
        self.std = self.data["feat_std"]
        self.wave_scale = float(self.replay["wave_scale"])
        self.labels = self.replay["labels"]
        self.n = int(len(self.labels))
        self.period_s = period_s
        self.lock = threading.Lock()
        self.idx = 0
        self.snapshot = {}
        self.self_test = self._run_self_test()
        self._step(0)
        self.thread = threading.Thread(target=self._loop, name="replay", daemon=True)
        self.thread.start()


    def _run_self_test(self) -> dict:
        gold_path = ARTIFACTS / "goldens.npz"
        if not gold_path.exists():
            return {"self_test_ran": False, "self_test_tested": 0,
                    "self_test_mismatches": 0, "self_test_ok": False}
        gold = np.load(gold_path)
        mismatches = 0
        for i in range(len(gold["labels"])):
            q = gold["input_q"][i].reshape(self.inp["shape"]).astype(np.int8)
            self.interpreter.set_tensor(self.inp["index"], q)
            self.interpreter.invoke()
            got = self.interpreter.get_tensor(self.out["index"]).reshape(-1).astype(np.int8)
            exp = gold["output_q"][i]
            if np.max(np.abs(got.astype(int) - exp.astype(int))) > 1:
                mismatches += 1
        return {
            "self_test_ran": True,
            "self_test_tested": int(len(gold["labels"])),
            "self_test_mismatches": int(mismatches),
            "self_test_ok": mismatches == 0,
        }

    def _infer(self, features: np.ndarray) -> tuple[np.ndarray, float]:
        sample = features.reshape(1, N_BANDS, 1).astype(np.float32)
        if self.inp["dtype"] == np.int8:
            scale, zp = self.inp["quantization"]
            q = np.round(sample / scale + zp).clip(-128, 127).astype(np.int8)
            self.interpreter.set_tensor(self.inp["index"], q)
        else:
            self.interpreter.set_tensor(self.inp["index"], sample)
        t0 = time.perf_counter()
        self.interpreter.invoke()
        host_ms = (time.perf_counter() - t0) * 1e3
        y = self.interpreter.get_tensor(self.out["index"]).reshape(-1)
        if self.out["dtype"] == np.int8:
            scale, zp = self.out["quantization"]
            y = (y.astype(np.float32) - zp) * scale
        return y, host_ms

    def _step(self, idx: int) -> None:
        wave = self.replay["waveform_i16"][idx].astype(np.float32) * self.wave_scale
        disp = self.replay["display_i16"][idx].astype(np.float32) * self.wave_scale
        feats = standardize(extract_features(wave), self.mean, self.std)
        scores, host_ms = self._infer(feats)
        pred = int(np.argmax(scores))
        snap = {
            "t_ms": int((time.time() - START_MS) * 1000),
            "fs_hz": 12000,
            "window_index": int(idx),
            "windows_total": self.n,
            "pred_class": CLASS_NAMES[pred],
            "true_class": CLASS_NAMES[int(self.labels[idx])],
            "confidence": float(scores[pred]),
            "scores": {CLASS_NAMES[i]: float(scores[i]) for i in range(len(CLASS_NAMES))},
            "cycles": None,
            "latency_us": host_ms * 1000.0,
            "latency_source": "host, not target",
            "infer_status": 0,
            "waveform": [float(x) for x in disp.tolist()],
        }
        with self.lock:
            self.idx = idx
            self.snapshot = snap

    def _loop(self) -> None:
        i = 0
        while True:
            self._step(i)
            i = (i + 1) % self.n
            time.sleep(self.period_s)

    def window(self) -> dict:
        with self.lock:
            return dict(self.snapshot)

    def status(self) -> dict:
        with self.lock:
            idx = self.idx
        return {
            "device": "NUCLEO-H723ZG",
            "rtos": "Zephyr RTOS 4.5",
            "mode": "simulator",
            "ipv4": "127.0.0.1",
            "ipv4_ready": True,
            "uptime_ms": int((time.time() - START_MS) * 1000),
            "window_index": int(idx),
            "windows_total": self.n,
            **self.self_test,
        }


def make_handler(engine: Engine, metrics: dict):
    index = (WEB_DIR / "index.html").read_bytes()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

        def _send(self, code, body: bytes, ctype: str):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):  # noqa: N802
            path = self.path.split("?", 1)[0]
            if path in ("/", "/index.html"):
                self._send(200, index, "text/html; charset=utf-8")
                return
            if path == "/api/health":
                self._send(200, b'{"ok":true}', "application/json")
                return
            if path == "/api/metrics":
                body = json.dumps(metrics).encode()
                self._send(200, body, "application/json")
                return
            if path == "/api/status":
                st = engine.status()
                self._send(200, json.dumps(st).encode(), "application/json")
                return
            if path == "/api/window":
                self._send(200, json.dumps(engine.window()).encode(), "application/json")
                return
            self._send(404, b'{"error":"not found"}', "application/json")

    return Handler


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Edgeproof Fit PC simulator")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--period", type=float, default=0.20, help="seconds per replay window")
    args = p.parse_args(argv)

    for needed in ("model_int8.tflite", "replay.npz", "dataset.npz", "metrics.json"):
        if not (ARTIFACTS / needed).exists():
            raise SystemExit(f"missing {ARTIFACTS / needed}; run model/generate_data.py and model/train.py")

    engine = Engine(period_s=args.period)
    metrics = json.loads((ARTIFACTS / "metrics.json").read_text())
    httpd = ThreadingHTTPServer((args.host, args.port), make_handler(engine, metrics))
    print(f"Edgeproof Fit simulator  http://{args.host}:{args.port}")
    print("UI is the same dashboard the board serves over Ethernet.")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstop")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
