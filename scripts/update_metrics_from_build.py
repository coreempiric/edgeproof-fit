#!/usr/bin/env python3
"""Parse arm-zephyr-eabi-size output and fill firmware flash/RAM in metrics.json."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
METRICS = ROOT / "model" / "artifacts" / "metrics.json"


def parse_size(text: str) -> dict:
    """Prefer the one-line `text data bss dec hex filename` summary."""
    summary = None
    for line in text.splitlines():
        m = re.match(r"\s*(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+[0-9a-fA-F]+\s+\S+", line)
        if m:
            summary = {
                "text": int(m.group(1)),
                "data": int(m.group(2)),
                "bss": int(m.group(3)),
                "dec": int(m.group(4)),
            }
    if not summary:
        raise SystemExit("could not parse size output")
    # Flash = text + data (ROM). RAM at boot = data + bss.
    summary["flash"] = summary["text"] + summary["data"]
    summary["ram"] = summary["data"] + summary["bss"]
    return summary


def write_metrics_c(metrics: dict) -> None:
    text = json.dumps(metrics, separators=(",", ":")) + "\n"

    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")

    dest = ROOT / "src" / "metrics_data.c"
    dest.write_text(
        "/* Auto-generated from model/artifacts/metrics.json. */\n"
        f'const char g_metrics_json[] = "{esc(text)}";\n'
        f"const unsigned int g_metrics_json_len = {len(text)};\n"
    )


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--size-file", required=True)
    p.add_argument("--elf")
    args = p.parse_args()
    sizes = parse_size(Path(args.size_file).read_text())
    metrics = json.loads(METRICS.read_text())
    metrics["firmware"] = {
        "flash_bytes": sizes["flash"],
        "ram_bytes": sizes["ram"],
        "text_bytes": sizes["text"],
        "data_bytes": sizes["data"],
        "bss_bytes": sizes["bss"],
        "source": "measured from west build (zephyr.elf, arm-zephyr-eabi-size)",
        "elf": args.elf,
    }
    METRICS.write_text(json.dumps(metrics, indent=2, sort_keys=True) + "\n")
    write_metrics_c(metrics)
    print(
        f"flash={sizes['flash']} ({sizes['flash']/1024:.1f} KB)  "
        f"RAM={sizes['ram']} ({sizes['ram']/1024:.1f} KB)  "
        f"text={sizes['text']} data={sizes['data']} bss={sizes['bss']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
