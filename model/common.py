"""Shared constants and feature extraction for Edgeproof Fit.

The C implementation in src/feat_extract.c must stay bit-compatible
with extract_features() here (same window, Hann, band power, log).
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

# Paths
MODEL_DIR = Path(__file__).resolve().parent
ROOT = MODEL_DIR.parent
RAW_DIR = MODEL_DIR / "data" / "raw"
ARTIFACTS = MODEL_DIR / "artifacts"
WEB_DIR = ROOT / "sim" / "static"

# Waveform windows
FS_HZ = 12_000
WINDOW = 1024
HOP = 512
N_BANDS = 64
DISPLAY_POINTS = 256  # WINDOW // 4, mean-pooled for the dashboard
N_CLASSES = 4
CLASS_NAMES = ("normal", "inner_race", "outer_race", "ball")
CLASS_LABELS = {
    "normal": 0,
    "inner_race": 1,
    "outer_race": 2,
    "ball": 3,
}

# CWRU official files used by generate_data.py
# Source: https://engineering.case.edu/bearingdatacenter
# Normal baseline recordings are 48 kHz; 12 kHz drive-end fault files are 12 kHz.
CWRU_FILES = {
    "normal": {
        "ids": (97, 98, 99, 100),
        "fs": 48_000,
    },
    "inner_race": {
        "ids": (105, 106, 107, 108),
        "fs": 12_000,
    },
    "ball": {
        "ids": (118, 119, 120, 121),
        "fs": 12_000,
    },
    "outer_race": {
        "ids": (130, 131, 132, 133),
        "fs": 12_000,
    },
}
CWRU_BASE_URL = "https://engineering.case.edu/sites/default/files/{id}.mat"
CWRU_HOME = "https://engineering.case.edu/bearingdatacenter"

SEED = 42
EPS = 1e-12


def hann_window(n: int = WINDOW) -> np.ndarray:
    # Periodic Hann, matches 0.5 * (1 - cos(2*pi*i/n)) used in firmware.
    i = np.arange(n, dtype=np.float64)
    return 0.5 * (1.0 - np.cos(2.0 * np.pi * i / n))


HANN = hann_window(WINDOW)


def extract_features(window: np.ndarray) -> np.ndarray:
    """64-band log power spectrum of a 1024-sample window.

    Steps: DC removal, Hann, real FFT, skip DC, equal-width band mean, log.
    """
    x = np.asarray(window, dtype=np.float64).reshape(-1)
    if x.size != WINDOW:
        raise ValueError(f"expected {WINDOW} samples, got {x.size}")
    x = x - x.mean()
    spec = np.fft.rfft(x * HANN)  # 513 bins, dc + 512 positive
    power = (spec.real * spec.real) + (spec.imag * spec.imag)
    # Bins 1..512 inclusive -> 512 bins into 64 bands of 8
    pos = power[1 : 513]
    bands = pos.reshape(N_BANDS, 8).mean(axis=1)
    return np.log(bands + EPS).astype(np.float32)


def extract_features_batch(windows: np.ndarray) -> np.ndarray:
    return np.stack([extract_features(w) for w in windows], axis=0)


def standardize(features: np.ndarray, mean: np.ndarray, std: np.ndarray) -> np.ndarray:
    std_safe = np.maximum(std, 1e-6)
    return ((features - mean) / std_safe).astype(np.float32)


def downsample_display(window: np.ndarray) -> np.ndarray:
    x = np.asarray(window, dtype=np.float32).reshape(-1)
    return x.reshape(DISPLAY_POINTS, WINDOW // DISPLAY_POINTS).mean(axis=1)


def save_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, sort_keys=True) + "\n")
