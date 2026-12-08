#!/usr/bin/env python3
"""Compare the C feature extractor against model/common.py."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "model"))
from common import ARTIFACTS, extract_features, standardize  # noqa: E402

C_SRC = ROOT / "src" / "feat_extract.c"
SCALER = ROOT / "src" / "scaler.h"


def compile_and_run() -> np.ndarray:
    data = np.load(ARTIFACTS / "dataset.npz")
    windows = data["windows"][:4]
    mean, std = data["feat_mean"], data["feat_std"]
    # Write a tiny driver that prints standardised bands
    driver = r'''
#include "feat_extract.h"
#include "scaler.h"
#include <stdio.h>
#include <stdlib.h>
int main(void) {
    char line[65536];
    float window[FEATURE_WINDOW];
    float out[FEATURE_N_BANDS];
    int n, i;
    if (!fgets(line, sizeof(line), stdin)) return 1;
    n = 0;
    char *p = line, *e;
    while (n < FEATURE_WINDOW) {
        window[n++] = strtof(p, &e);
        if (e == p) break;
        p = e;
        if (*p == ',') p++;
    }
    features_from_window(window, out);
    for (i = 0; i < FEATURE_N_BANDS; i++) {
        printf("%s%.8g", i ? " " : "", out[i]);
    }
    printf("\n");
    return 0;
}
'''
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        (td / "driver.c").write_text(driver)
        exe = td / "feat"
        cmd = [
            "gcc", "-O2", "-std=c11", "-I", str(C_SRC.parent),
            str(C_SRC), str(C_SRC.parent / "scaler.c"), str(td / "driver.c"), "-lm", "-o", str(exe),
        ]
        subprocess.check_call(cmd)
        rows = []
        for w in windows:
            inp = ",".join(str(float(x)) for x in w) + "\n"
            out = subprocess.check_output([str(exe)], input=inp.encode())
            rows.append(np.fromstring(out, sep=" "))
        return np.stack(rows), windows, mean, std


def main() -> int:
    got, windows, mean, std = compile_and_run()
    exp = np.stack([standardize(extract_features(w), mean, std) for w in windows])
    err = np.max(np.abs(got - exp))
    print(f"max abs error C vs Python: {err:.6g}")
    if err > 5e-3:
        print("FAIL", file=sys.stderr)
        print("got", got[0][:8])
        print("exp", exp[0][:8])
        return 1
    print("PASS")
    return 0


def test_c_features_match_python():
    assert main() == 0


if __name__ == "__main__":
    raise SystemExit(main())
