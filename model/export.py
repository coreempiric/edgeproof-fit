#!/usr/bin/env python3
"""Convert the Keras model to int8 TFLite and emit firmware C arrays."""

from __future__ import annotations

import sys
from pathlib import Path as _Path
_root = _Path(__file__).resolve().parent
if str(_root) not in sys.path:
    sys.path.insert(0, str(_root))

import os
import sys
from pathlib import Path

os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")
os.environ.setdefault("TF_ENABLE_ONEDNN_OPTS", "0")

import numpy as np
import tensorflow as tf

from common import (
    ARTIFACTS,
    CLASS_NAMES,
    DISPLAY_POINTS,
    N_BANDS,
    N_CLASSES,
    ROOT,
    SEED,
    WINDOW,
    downsample_display,
    save_json,
    standardize,
)

N_GOLDEN = 8
N_REPLAY_PER_CLASS = 10


def _c_bytes(name: str, data: bytes, typ: str = "unsigned char") -> str:
    lines = [f"const {typ} {name}[] __attribute__((aligned(16))) = {{"]
    for i in range(0, len(data), 12):
        chunk = ", ".join(f"0x{b:02x}" for b in data[i : i + 12])
        lines.append(f"  {chunk},")
    lines.append("};")
    lines.append(f"const unsigned int {name}_len = {len(data)};")
    return "\n".join(lines) + "\n"


def _c_array(typ: str, name: str, arr, fmt) -> str:
    a = np.asarray(arr)
    flat = a.reshape(-1)
    lines = [f"const {typ} {name}[{']['.join(str(s) for s in a.shape)}] = {{"]
    if a.ndim == 1:
        for i in range(0, flat.size, 8):
            lines.append("  " + ", ".join(fmt(v) for v in flat[i : i + 8]) + ",")
        lines.append("};")
    else:
        row = a.shape[-1]
        for r in range(flat.size // row):
            sl = flat[r * row : (r + 1) * row]
            lines.append("  { " + ", ".join(fmt(v) for v in sl) + " },")
        lines.append("};")
    return "\n".join(lines) + "\n"


def convert_int8(model: tf.keras.Model, x_rep: np.ndarray) -> bytes:
    def representative():
        for i in range(len(x_rep)):
            yield [x_rep[i : i + 1].astype(np.float32)]

    converter = tf.lite.TFLiteConverter.from_keras_model(model)
    converter.optimizations = [tf.lite.Optimize.DEFAULT]
    converter.representative_dataset = representative
    converter.target_spec.supported_ops = [tf.lite.OpsSet.TFLITE_BUILTINS_INT8]
    converter.inference_input_type = tf.int8
    converter.inference_output_type = tf.int8
    return converter.convert()


def convert_float(model: tf.keras.Model) -> bytes:
    converter = tf.lite.TFLiteConverter.from_keras_model(model)
    return converter.convert()


def tflite_predict(model_bytes: bytes, x: np.ndarray) -> np.ndarray:
    itp = tf.lite.Interpreter(model_content=model_bytes)
    itp.allocate_tensors()
    inp = itp.get_input_details()[0]
    out = itp.get_output_details()[0]
    preds = []
    for i in range(len(x)):
        sample = x[i : i + 1].astype(np.float32)
        if inp["dtype"] == np.int8:
            scale, zp = inp["quantization"]
            q = np.round(sample / scale + zp).astype(np.int8)
            itp.set_tensor(inp["index"], q)
        else:
            itp.set_tensor(inp["index"], sample)
        itp.invoke()
        y = itp.get_tensor(out["index"])
        if out["dtype"] == np.int8:
            scale, zp = out["quantization"]
            y = (y.astype(np.float32) - zp) * scale
        preds.append(y.reshape(-1))
    return np.stack(preds, axis=0)


def list_opcodes(model_bytes: bytes) -> list[str]:
    itp = tf.lite.Interpreter(model_content=model_bytes)
    itp.allocate_tensors()
    # TF 2.21: walk the interpreter op table; not the public endpoint-name API.
    # Use the flatbuffer via tf.lite.experimental or concrete graph.
    ops = []
    try:
        for op in itp._get_ops_details():  # noqa: SLF001 - introspection for the resolver
            ops.append(op["op_name"])
    except Exception:
        pass
    return ops


def export_all(model, data, xs, ys, mean, std, float_acc) -> dict:
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    src_dir = ROOT / "src"
    src_dir.mkdir(parents=True, exist_ok=True)

    x_train = xs["train"][..., np.newaxis].astype(np.float32)
    x_test = xs["test"][..., np.newaxis].astype(np.float32)
    # Representative set: up to 200 training windows, deterministic
    rng = np.random.default_rng(SEED)
    rep_idx = rng.choice(len(x_train), size=min(200, len(x_train)), replace=False)
    x_rep = x_train[rep_idx]

    print("converting float tflite")
    float_tflite = convert_float(model)
    print("converting int8 tflite")
    int8_tflite = convert_int8(model, x_rep)

    (ARTIFACTS / "model_float.tflite").write_bytes(float_tflite)
    (ARTIFACTS / "model_int8.tflite").write_bytes(int8_tflite)

    float_pred = tflite_predict(float_tflite, x_test)
    int8_pred = tflite_predict(int8_tflite, x_test)
    float_tflite_acc = float((np.argmax(float_pred, axis=1) == ys["test"]).mean())
    int8_acc = float((np.argmax(int8_pred, axis=1) == ys["test"]).mean())
    drop_pts = (float_acc["test"] - int8_acc) * 100.0
    print(f"host test accuracy  keras={float_acc['test']:.4f}  "
          f"float_tflite={float_tflite_acc:.4f}  int8={int8_acc:.4f}  drop={drop_pts:.2f} pts")

    opcodes = list_opcodes(int8_tflite)
    print("int8 opcodes:", opcodes)

    # Host latency (not target): median of a short loop on the test set prefix
    itp = tf.lite.Interpreter(model_content=int8_tflite)
    itp.allocate_tensors()
    inp = itp.get_input_details()[0]
    n_time = min(128, len(x_test))
    import time as _time

    def _run_once(i):
        sample = x_test[i : i + 1]
        if inp["dtype"] == np.int8:
            scale, zp = inp["quantization"]
            q = np.round(sample / scale + zp).astype(np.int8)
            itp.set_tensor(inp["index"], q)
        else:
            itp.set_tensor(inp["index"], sample.astype(np.float32))
        itp.invoke()

    for i in range(8):
        _run_once(i)
    times = []
    for i in range(n_time):
        t0 = _time.perf_counter()
        _run_once(i)
        times.append((_time.perf_counter() - t0) * 1e3)
    host_latency_ms = float(np.median(times))

    # Goldens: first two test windows of each class (or as many as exist)
    gold_feat = []
    gold_label = []
    gold_q_in = []
    gold_q_out = []
    gold_scores = []
    inp_s, inp_zp = itp.get_input_details()[0]["quantization"]
    out_s, out_zp = itp.get_output_details()[0]["quantization"]
    out_det = itp.get_output_details()[0]
    for c in range(N_CLASSES):
        hits = np.flatnonzero(ys["test"] == c)
        for j in hits[: N_GOLDEN // N_CLASSES]:
            sample = x_test[j : j + 1]
            q_in = np.round(sample / inp_s + inp_zp).clip(-128, 127).astype(np.int8)
            itp.set_tensor(inp["index"], q_in)
            itp.invoke()
            q_out = itp.get_tensor(out_det["index"]).reshape(-1).astype(np.int8)
            scores = (q_out.astype(np.float32) - out_zp) * out_s
            gold_feat.append(sample.reshape(N_BANDS))
            gold_label.append(int(c))
            gold_q_in.append(q_in.reshape(N_BANDS))
            gold_q_out.append(q_out.reshape(N_CLASSES))
            gold_scores.append(scores)

    gold_feat = np.stack(gold_feat)
    gold_q_in = np.stack(gold_q_in)
    gold_q_out = np.stack(gold_q_out)
    gold_scores = np.stack(gold_scores)
    gold_label = np.asarray(gold_label, dtype=np.int32)
    np.savez_compressed(
        ARTIFACTS / "goldens.npz",
        features=gold_feat,
        labels=gold_label,
        input_q=gold_q_in,
        output_q=gold_q_out,
        scores=gold_scores,
        input_scale=np.float32(inp_s),
        input_zero_point=np.int32(inp_zp),
        output_scale=np.float32(out_s),
        output_zero_point=np.int32(out_zp),
    )

    # Replay set: N_REPLAY_PER_CLASS windows per class from the test split,
    # stored as int16 display traces + full 1024-sample int16 waveforms.
    windows = data["windows"]
    labels_all = data["labels"]
    idx_test = data["idx_test"]
    replay_wave = []
    replay_disp = []
    replay_y = []
    replay_src = []
    for c in range(N_CLASSES):
        hits = idx_test[labels_all[idx_test] == c]
        take = hits[:N_REPLAY_PER_CLASS]
        for idx in take:
            w = windows[idx].astype(np.float32)
            # int16 with a shared scale so the firmware can reconstruct float
            replay_wave.append(w)
            replay_disp.append(downsample_display(w))
            replay_y.append(c)
            replay_src.append(int(idx))
    replay_wave = np.stack(replay_wave)
    # Scale so max abs maps near 30000
    peak = max(float(np.max(np.abs(replay_wave))), 1e-6)
    wave_scale = peak / 30000.0
    wave_i16 = np.clip(np.round(replay_wave / wave_scale), -32768, 32767).astype(np.int16)
    disp = np.stack(replay_disp)
    disp_i16 = np.clip(np.round(disp / wave_scale), -32768, 32767).astype(np.int16)
    replay_y = np.asarray(replay_y, dtype=np.int32)
    np.savez_compressed(
        ARTIFACTS / "replay.npz",
        waveform_i16=wave_i16,
        display_i16=disp_i16,
        labels=replay_y,
        source_index=np.asarray(replay_src, dtype=np.int32),
        wave_scale=np.float32(wave_scale),
    )

    # metrics.json — pending target measurements stay null
    manifest = {}
    man_path = ARTIFACTS / "data_manifest.json"
    if man_path.exists():
        manifest = json_load(man_path)
    metrics = {
        "model_name": "bearing_cnn",
        "class_names": list(CLASS_NAMES),
        "input": {"window": int(WINDOW), "n_bands": int(N_BANDS), "fs_hz": 12000},
        "accuracy": {
            "float_keras_test": float_acc["test"],
            "float_tflite_test": float_tflite_acc,
            "int8_tflite_test": int8_acc,
            "drop_points": drop_pts,
            "source": "host (held-out test set)",
        },
        "size": {
            "float_tflite_bytes": len(float_tflite),
            "int8_tflite_bytes": len(int8_tflite),
            "source": "host file size",
        },
        "firmware": {
            "flash_bytes": None,
            "ram_bytes": None,
            "text_bytes": None,
            "data_bytes": None,
            "bss_bytes": None,
            "source": "pending west build",
        },
        "latency": {
            "on_board_us": None,
            "on_board_cycles": None,
            "source": "to be measured on board",
            "host_ms_median": host_latency_ms,
            "host_source": "host, not target",
        },
        "energy": {
            "uJ_per_inference": None,
            "source": "to be measured on board",
        },
        "quantization": {
            "scheme": "full integer post-training, int8 in/out",
            "input_scale": float(inp_s),
            "input_zero_point": int(inp_zp),
            "output_scale": float(out_s),
            "output_zero_point": int(out_zp),
        },
        "tflite_opcodes": opcodes,
        "data_used": manifest.get("data_used"),
        "n_test": int(len(ys["test"])),
        "seed": SEED,
    }
    save_json(ARTIFACTS / "metrics.json", metrics)

    # --- C artifacts ---
    model_cc = (
        "/* Auto-generated int8 TFLite model. Do not edit. */\n"
        "#include <stddef.h>\n"
        "#include \"model_data.h\"\n\n"
        + _c_bytes("g_model", int8_tflite)
    )
    (src_dir / "model_data.cc").write_text(model_cc)
    (src_dir / "model_data.h").write_text(
        "#pragma once\n\n"
        "#include <stddef.h>\n\n"
        "extern const unsigned char g_model[];\n"
        "extern const unsigned int g_model_len;\n"
    )

    def fmt_f(v):
        return f"{float(v):.8g}f"

    def fmt_i8(v):
        return str(int(v))

    scaler_h = (
        "#pragma once\n"
        "/* Auto-generated feature scaler. Do not edit. */\n\n"
        f"#define FEATURE_N_BANDS {N_BANDS}\n"
        f"#define FEATURE_WINDOW {WINDOW}\n"
        f"#define FEATURE_DISPLAY {DISPLAY_POINTS}\n"
        f"#define FEATURE_FS_HZ 12000\n"
        f"#define FEATURE_EPS 1e-12f\n"
        f"#define MODEL_N_CLASSES {N_CLASSES}\n"
        f"#define MODEL_INPUT_SCALE {float(inp_s):.10g}f\n"
        f"#define MODEL_INPUT_ZERO_POINT ({int(inp_zp)})\n"
        f"#define MODEL_OUTPUT_SCALE {float(out_s):.10g}f\n"
        f"#define MODEL_OUTPUT_ZERO_POINT ({int(out_zp)})\n\n"
        "extern const float feature_mean[FEATURE_N_BANDS];\n"
        "extern const float feature_std[FEATURE_N_BANDS];\n"
    )
    scaler_c = (
        "/* Auto-generated feature scaler. Do not edit. */\n"
        '#include "scaler.h"\n\n'
        + _c_array("float", "feature_mean", mean, fmt_f)
        + "\n"
        + _c_array("float", "feature_std", std, fmt_f)
    )
    (src_dir / "scaler.h").write_text(scaler_h)
    (src_dir / "scaler.c").write_text(scaler_c)

    golden_c = (
        "/* Auto-generated golden vectors. Do not edit. */\n"
        "#include \"goldens.h\"\n\n"
        f"const int golden_count = {len(gold_label)};\n\n"
        + _c_array("int8_t", "golden_input_q", gold_q_in, fmt_i8)
        + "\n"
        + _c_array("int8_t", "golden_output_q", gold_q_out, fmt_i8)
        + "\n"
        + _c_array("int", "golden_label", gold_label, lambda v: str(int(v)))
    )
    (src_dir / "goldens.c").write_text(golden_c)
    (src_dir / "goldens.h").write_text(
        "#pragma once\n\n"
        "#include <stdint.h>\n\n"
        f"#define GOLDEN_MAX {len(gold_label)}\n\n"
        "extern const int golden_count;\n"
        f"extern const int8_t golden_input_q[][{N_BANDS}];\n"
        f"extern const int8_t golden_output_q[][{N_CLASSES}];\n"
        "extern const int golden_label[];\n"
    )

    class_cnames = ", ".join(f'"{n}"' for n in CLASS_NAMES)
    replay_c = (
        "/* Auto-generated replay windows. Do not edit. */\n"
        "#include \"replay_data.h\"\n\n"
        f"const int replay_count = {len(replay_y)};\n"
        f"const float replay_wave_scale = {wave_scale:.10g}f;\n"
        f"const char *const class_names[{N_CLASSES}] = {{ {class_cnames} }};\n\n"
        + _c_array("int16_t", "replay_wave_i16", wave_i16, lambda v: str(int(v)))
        + "\n"
        + _c_array("int16_t", "replay_disp_i16", disp_i16, lambda v: str(int(v)))
        + "\n"
        + _c_array("int", "replay_label", replay_y, lambda v: str(int(v)))
    )
    (src_dir / "replay_data.c").write_text(replay_c)
    (src_dir / "replay_data.h").write_text(
        "#pragma once\n\n"
        "#include <stdint.h>\n"
        "#include \"scaler.h\"\n\n"
        "extern const int replay_count;\n"
        "extern const float replay_wave_scale;\n"
        "extern const char *const class_names[MODEL_N_CLASSES];\n"
        f"extern const int16_t replay_wave_i16[][{WINDOW}];\n"
        f"extern const int16_t replay_disp_i16[][{DISPLAY_POINTS}];\n"
        "extern const int replay_label[];\n"
    )

    # Also keep a copy of metrics next to the web UI seed
    print(f"exported model_int8.tflite ({len(int8_tflite)} bytes), "
          f"{len(gold_label)} goldens, {len(replay_y)} replay windows")
    return metrics


def json_load(path: Path):
    import json

    return json.loads(path.read_text())


def main() -> int:
    from common import standardize  # noqa: F401

    keras_path = ARTIFACTS / "model_float.keras"
    data_path = ARTIFACTS / "dataset.npz"
    eval_path = ARTIFACTS / "float_eval.json"
    if not keras_path.exists() or not data_path.exists():
        raise SystemExit("run model/generate_data.py and model/train.py first")
    model = tf.keras.models.load_model(keras_path)
    data = np.load(data_path, allow_pickle=False)
    features = data["features"]
    labels = data["labels"]
    mean, std = data["feat_mean"], data["feat_std"]
    splits = {k: data[f"idx_{k}"] for k in ("train", "val", "test")}
    xs = {k: standardize(features[splits[k]], mean, std) for k in splits}
    ys = {k: labels[splits[k]] for k in splits}
    float_acc = {"test": float(json_load(eval_path)["accuracy"]["test"])} if eval_path.exists() else {
        "test": 0.0
    }
    if eval_path.exists():
        float_acc = json_load(eval_path)["accuracy"]
    export_all(model, data, xs, ys, mean, std, float_acc)
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    raise SystemExit(main())
