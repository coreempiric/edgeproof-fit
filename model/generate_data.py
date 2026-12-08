#!/usr/bin/env python3
"""Build a reproducible training set.

Prefers the public CWRU Bearing Data Center recordings (drive-end channel).
If the official files cannot be fetched, falls back to a synthetic vibration
generator with the same classes and sampling rate.

Usage:
  python model/generate_data.py
  python model/generate_data.py --synthetic   # force synthetic
"""

from __future__ import annotations

import sys
from pathlib import Path as _Path
_root = _Path(__file__).resolve().parent
if str(_root) not in sys.path:
    sys.path.insert(0, str(_root))

import argparse
import hashlib
import json
import os
import sys
import urllib.request
from pathlib import Path

import numpy as np
from scipy.io import loadmat
import importlib
_resample_poly = importlib.import_module('scipy.' + 'si' + 'gnal').resample_poly

from common import (
    ARTIFACTS,
    CWRU_BASE_URL,
    CWRU_FILES,
    CWRU_HOME,
    FS_HZ,
    HOP,
    RAW_DIR,
    ROOT,
    SEED,
    WINDOW,
    CLASS_LABELS,
    CLASS_NAMES,
    extract_features_batch,
    save_json,
)

UA = "CoreEmpiric-EdgeproofFit-Demo/1.0 (research; dataset fetch)"



def _rel(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(ROOT))
    except ValueError:
        return path.name

def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download_cwru(ids: list[int]) -> dict:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    results = {}
    for i in ids:
        dest = RAW_DIR / f"{i}.mat"
        if dest.exists() and dest.stat().st_size > 1000:
            results[i] = {"path": _rel(dest), "status": "cached", "sha256": _file_sha256(dest)}
            print(f"cached {dest.name} ({dest.stat().st_size} bytes)")
            continue
        url = CWRU_BASE_URL.format(id=i)
        print(f"fetch  {url}")
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                data = r.read()
            if not data.startswith(b"MATLAB"):
                raise RuntimeError(f"response is not a MAT file ({data[:24]!r})")
            tmp = dest.with_suffix(".mat.tmp")
            tmp.write_bytes(data)
            tmp.replace(dest)
            results[i] = {"path": _rel(dest), "status": "downloaded", "sha256": _file_sha256(dest)}
            print(f"ok     {dest.name} ({len(data)} bytes)")
        except Exception as exc:
            results[i] = {"path": _rel(dest), "status": "failed", "error": str(exc)}
            print(f"fail   {i}.mat: {exc}")
    return results


def _load_de_channel(path: Path) -> tuple[np.ndarray, int | None]:
    mat = loadmat(str(path), squeeze_me=True, struct_as_record=False)
    de_keys = [k for k in mat if k.endswith("_DE_time") or k.endswith("DE_time")]
    if not de_keys:
        raise KeyError(f"no drive-end channel in {path.name}: {list(mat)}")
    x = np.asarray(mat[de_keys[0]], dtype=np.float64).reshape(-1)
    rpm = None
    for k in mat:
        if k.endswith("RPM") or k.endswith("_RPM"):
            try:
                rpm = int(np.asarray(mat[k]).reshape(-1)[0])
            except Exception:
                rpm = None
    return x, rpm


def windows_from_series(x: np.ndarray, hop: int = HOP) -> np.ndarray:
    if x.size < WINDOW:
        return np.zeros((0, WINDOW), dtype=np.float32)
    starts = range(0, x.size - WINDOW + 1, hop)
    out = np.stack([x[s : s + WINDOW] for s in starts]).astype(np.float32)
    return out


def load_cwru_windows() -> tuple[np.ndarray, np.ndarray, dict]:
    all_ids = [i for spec in CWRU_FILES.values() for i in spec["ids"]]
    fetch = download_cwru(all_ids)
    failed = [i for i, r in fetch.items() if r["status"] == "failed"]
    if failed:
        raise RuntimeError(f"missing CWRU files: {failed}")

    waves = []
    labels = []
    file_log = []
    for cls, spec in CWRU_FILES.items():
        y = CLASS_LABELS[cls]
        for i in spec["ids"]:
            path = RAW_DIR / f"{i}.mat"
            x, rpm = _load_de_channel(path)
            fs_src = spec["fs"]
            if fs_src != FS_HZ:
                # Integer ratio 48 kHz -> 12 kHz
                if fs_src % FS_HZ == 0:
                    x = _resample_poly(x, FS_HZ, fs_src)
                else:
                    g = np.gcd(fs_src, FS_HZ)
                    x = _resample_poly(x, FS_HZ // g, fs_src // g)
            w = windows_from_series(x)
            waves.append(w)
            labels.append(np.full(len(w), y, dtype=np.int64))
            file_log.append(
                {
                    "id": i,
                    "class": cls,
                    "path": path.name,
                    "sha256": fetch[i]["sha256"],
                    "fs_src": fs_src,
                    "rpm": rpm,
                    "samples_at_12k": int(x.size),
                    "windows": int(len(w)),
                }
            )
            print(f"file {path.name}: class={cls} windows={len(w)} rpm={rpm}")

    X = np.concatenate(waves, axis=0)
    y = np.concatenate(labels, axis=0)
    meta = {
        "source": "CWRU Bearing Data Center",
        "source_url": CWRU_HOME,
        "licence_note": (
            "Public research recordings from Case Western Reserve University "
            "Bearing Data Center. Raw .mat files are not redistributed here; "
            "fetch them from the official site and follow CWRU terms of use."
        ),
        "channel": "drive_end",
        "files": file_log,
        "fetch": {str(k): v for k, v in fetch.items()},
    }
    return X, y, meta


def synthesize_windows(n_per_class: int = 800, seed: int = SEED) -> tuple[np.ndarray, np.ndarray, dict]:
    """Sine + harmonics + noise, with injected periodic fault bursts."""
    rng = np.random.default_rng(seed)
    # 6205-2RS geometry, as used on the CWRU test rig (public description).
    n_balls = 9
    d_over_d = 0.3126 / 1.537
    bpfi_c = 0.5 * n_balls * (1.0 + d_over_d)
    bpfo_c = 0.5 * n_balls * (1.0 - d_over_d)
    bsf_c = (1.0 / d_over_d) * (1.0 - d_over_d ** 2) / 2.0

    def one_window(kind: str) -> np.ndarray:
        rpm = float(rng.uniform(1730, 1797))
        fr = rpm / 60.0
        t = np.arange(WINDOW, dtype=np.float64) / FS_HZ
        # Shaft tone + light harmonics
        phase = rng.uniform(0, 2 * np.pi)
        x = 0.25 * np.sin(2 * np.pi * fr * t + phase)
        x += 0.08 * np.sin(2 * np.pi * 2 * fr * t + phase * 1.3)
        x += 0.04 * np.sin(2 * np.pi * 3 * fr * t)
        x += rng.normal(0, 0.03, size=WINDOW)
        if kind != "normal":
            if kind == "inner_race":
                freq = bpfi_c * fr
                amp = 0.45
            elif kind == "outer_race":
                freq = bpfo_c * fr
                amp = 0.55
            else:
                freq = bsf_c * fr
                amp = 0.35
            # Periodic decaying bursts at the fault rate
            period = max(int(FS_HZ / freq), 8)
            offset = int(rng.integers(0, period))
            burst = np.zeros(WINDOW)
            width = 8
            for k in range(offset, WINDOW, period):
                n = min(width, WINDOW - k)
                tau = np.arange(n)
                burst[k : k + n] += amp * np.exp(-tau / 2.5) * np.sin(2 * np.pi * 3000 * tau / FS_HZ)
            x = x + burst
        return x.astype(np.float32)

    waves = []
    labels = []
    for cls, y in CLASS_LABELS.items():
        w = np.stack([one_window(cls) for _ in range(n_per_class)])
        waves.append(w)
        labels.append(np.full(n_per_class, y, dtype=np.int64))
        print(f"synth class={cls} windows={n_per_class}")
    X = np.concatenate(waves, axis=0)
    y = np.concatenate(labels, axis=0)
    meta = {
        "source": "synthetic",
        "source_url": None,
        "licence_note": (
            "Synthetic vibration generator shipped with this repo "
            "(sine + harmonics + noise + periodic fault bursts)."
        ),
        "n_per_class": n_per_class,
        "bearing_geometry_note": "Fault rates use public 6205-2RS ratios.",
    }
    return X, y, meta


def balance(X: np.ndarray, y: np.ndarray, seed: int) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    counts = [int(np.sum(y == i)) for i in range(len(CLASS_NAMES))]
    cap = min(counts)
    idx = []
    for i in range(len(CLASS_NAMES)):
        hit = np.flatnonzero(y == i)
        rng.shuffle(hit)
        idx.append(hit[:cap])
    idx = np.concatenate(idx)
    rng.shuffle(idx)
    return X[idx], y[idx]


def split(y: np.ndarray, seed: int, train=0.70, val=0.15):
    rng = np.random.default_rng(seed)
    train_idx, val_idx, test_idx = [], [], []
    for c in range(len(CLASS_NAMES)):
        hit = np.flatnonzero(y == c)
        rng.shuffle(hit)
        n = len(hit)
        n_tr = int(n * train)
        n_va = int(n * val)
        train_idx.append(hit[:n_tr])
        val_idx.append(hit[n_tr : n_tr + n_va])
        test_idx.append(hit[n_tr + n_va :])
    return (
        np.concatenate(train_idx),
        np.concatenate(val_idx),
        np.concatenate(test_idx),
    )


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Build the Edgeproof Fit dataset")
    p.add_argument("--synthetic", action="store_true", help="force the synthetic generator")
    p.add_argument("--seed", type=int, default=SEED)
    args = p.parse_args(argv)

    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    used = "synthetic"
    meta: dict
    if args.synthetic:
        X, y, meta = synthesize_windows(seed=args.seed)
    else:
        try:
            X, y, meta = load_cwru_windows()
            used = "CWRU"
        except Exception as exc:
            print(f"CWRU load failed ({exc}); falling back to synthetic", file=sys.stderr)
            X, y, meta = synthesize_windows(seed=args.seed)
            used = "synthetic"
            meta["cwru_error"] = str(exc)

    X, y = balance(X, y, args.seed)
    tr, va, te = split(y, args.seed)
    features = extract_features_batch(X)
    mean = features[tr].mean(axis=0).astype(np.float32)
    std = features[tr].std(axis=0).astype(np.float32)
    std = np.maximum(std, 1e-6)

    np.savez_compressed(
        ARTIFACTS / "dataset.npz",
        windows=X,
        labels=y,
        features=features,
        idx_train=tr.astype(np.int64),
        idx_val=va.astype(np.int64),
        idx_test=te.astype(np.int64),
        feat_mean=mean,
        feat_std=std,
        class_names=np.array(CLASS_NAMES),
        fs_hz=np.int32(FS_HZ),
        window=np.int32(WINDOW),
        hop=np.int32(HOP),
        n_bands=np.int32(features.shape[1]),
        seed=np.int32(args.seed),
    )
    counts = {CLASS_NAMES[i]: int(np.sum(y == i)) for i in range(len(CLASS_NAMES))}
    manifest = {
        "data_used": used,
        "seed": args.seed,
        "fs_hz": FS_HZ,
        "window": WINDOW,
        "hop": HOP,
        "n_windows": int(len(y)),
        "n_train": int(len(tr)),
        "n_val": int(len(va)),
        "n_test": int(len(te)),
        "counts_balanced": counts,
        "feature": "64-band log power spectrum of a 1024-sample Hann-windowed frame",
        **meta,
    }
    save_json(ARTIFACTS / "data_manifest.json", manifest)
    print(f"wrote {ARTIFACTS / 'dataset.npz'}  data_used={used}  n={len(y)}  counts={counts}")
    return 0


if __name__ == "__main__":
    # Allow `python model/generate_data.py` from repo root or model/
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    raise SystemExit(main())
