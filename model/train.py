#!/usr/bin/env python3
"""Train the float baseline, convert int8, and export firmware artifacts.

Usage (from repo root, after generate_data.py):
  python model/train.py
"""

from __future__ import annotations

import sys
from pathlib import Path as _Path
_root = _Path(__file__).resolve().parent
if str(_root) not in sys.path:
    sys.path.insert(0, str(_root))

import json
import os
import sys
import time
from pathlib import Path

# Keep TF logs quieter and deterministic-ish
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")
os.environ.setdefault("TF_ENABLE_ONEDNN_OPTS", "0")

import numpy as np
import tensorflow as tf
from sklearn.metrics import classification_report, confusion_matrix

from common import ARTIFACTS, CLASS_NAMES, N_BANDS, N_CLASSES, SEED, save_json, standardize

# Export is imported after TF so both share the same runtime
import export as export_mod


def set_seed(seed: int = SEED) -> None:
    np.random.seed(seed)
    tf.keras.utils.set_random_seed(seed)


def load_dataset():
    path = ARTIFACTS / "dataset.npz"
    if not path.exists():
        raise SystemExit("dataset.npz missing; run python model/generate_data.py first")
    data = np.load(path, allow_pickle=False)
    features = data["features"]
    labels = data["labels"]
    mean, std = data["feat_mean"], data["feat_std"]
    splits = {k: data[f"idx_{k}"] for k in ("train", "val", "test")}
    xs = {k: standardize(features[splits[k]], mean, std) for k in splits}
    ys = {k: labels[splits[k]] for k in splits}
    return data, xs, ys, mean, std


def build_model() -> tf.keras.Model:
    """Small 1D CNN on the 64-band log spectrum."""
    inp = tf.keras.Input(shape=(N_BANDS, 1), name="spectrum")
    x = tf.keras.layers.Conv1D(8, 5, padding="same", activation="relu", name="conv1")(inp)
    x = tf.keras.layers.MaxPool1D(2, name="pool1")(x)
    x = tf.keras.layers.Conv1D(16, 3, padding="same", activation="relu", name="conv2")(x)
    x = tf.keras.layers.GlobalAveragePooling1D(name="gap")(x)
    x = tf.keras.layers.Dense(16, activation="relu", name="dense1")(x)
    out = tf.keras.layers.Dense(N_CLASSES, activation="softmax", name="logits")(x)
    model = tf.keras.Model(inp, out, name="bearing_cnn")
    model.compile(
        optimizer=tf.keras.optimizers.Adam(1e-3),
        loss="sparse_categorical_crossentropy",
        metrics=["accuracy"],
    )
    return model


def accuracy_of(model, x, y) -> float:
    pred = np.argmax(model.predict(x, verbose=0), axis=1)
    return float((pred == y).mean())


def main() -> int:
    set_seed(SEED)
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    data, xs, ys, mean, std = load_dataset()

    x_train = xs["train"][..., np.newaxis]
    x_val = xs["val"][..., np.newaxis]
    x_test = xs["test"][..., np.newaxis]

    model = build_model()
    model.summary()
    callbacks = [
        tf.keras.callbacks.EarlyStopping(
            monitor="val_loss", patience=8, restore_best_weights=True
        ),
        tf.keras.callbacks.ReduceLROnPlateau(monitor="val_loss", factor=0.5, patience=3, min_lr=1e-5),
    ]
    t0 = time.time()
    history = model.fit(
        x_train,
        ys["train"],
        validation_data=(x_val, ys["val"]),
        epochs=40,
        batch_size=64,
        callbacks=callbacks,
        verbose=2,
    )
    train_seconds = time.time() - t0

    float_acc = {
        "train": accuracy_of(model, x_train, ys["train"]),
        "val": accuracy_of(model, x_val, ys["val"]),
        "test": accuracy_of(model, x_test, ys["test"]),
    }
    y_pred = np.argmax(model.predict(x_test, verbose=0), axis=1)
    report = classification_report(
        ys["test"], y_pred, target_names=list(CLASS_NAMES), digits=4, output_dict=True
    )
    cm = confusion_matrix(ys["test"], y_pred).tolist()
    print("float accuracy", {k: round(v, 4) for k, v in float_acc.items()})
    print(classification_report(ys["test"], y_pred, target_names=list(CLASS_NAMES), digits=4))

    keras_path = ARTIFACTS / "model_float.keras"
    model.save(keras_path)
    save_json(
        ARTIFACTS / "train_history.json",
        {
            "history": {k: [float(x) for x in v] for k, v in history.history.items()},
            "train_seconds": train_seconds,
            "float_accuracy": float_acc,
            "seed": SEED,
            "epochs_ran": len(history.history["loss"]),
        },
    )
    save_json(
        ARTIFACTS / "float_eval.json",
        {
            "accuracy": float_acc,
            "classification_report": report,
            "confusion_matrix": cm,
            "class_names": list(CLASS_NAMES),
        },
    )

    export_mod.export_all(
        model=model,
        data=data,
        xs=xs,
        ys=ys,
        mean=mean,
        std=std,
        float_acc=float_acc,
    )
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    raise SystemExit(main())
