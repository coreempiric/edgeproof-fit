#!/usr/bin/env bash
# Optional helper: build the firmware and record flash/RAM into metrics.json.
# Preferred, from a Zephyr 4.5 west workspace:
#   cd edgeproof-fit && west build -b nucleo_h723zg . && west flash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP="$ROOT"
BUILD="${BUILD_DIR:-$ROOT/build}"
BOARD="${BOARD:-nucleo_h723zg}"

# Prefer the caller's environment. Resolve ZEPHYR_BASE from env, then west.
if [[ -z "${ZEPHYR_BASE:-}" ]] && command -v west >/dev/null 2>&1; then
  if base="$(west list -f '{abspath}' zephyr 2>/dev/null)"; then
    if [[ -n "$base" && -d "$base" ]]; then
      export ZEPHYR_BASE="$base"
    fi
  fi
fi
# Box-only fallbacks when the environment is not already set.
if [[ -z "${ZEPHYR_BASE:-}" && -d /workspace/zephyr ]]; then
  export ZEPHYR_BASE=/workspace/zephyr
fi
if [[ -z "${ZEPHYR_SDK_INSTALL_DIR:-}" && -d /workspace/zephyr-sdk ]]; then
  export ZEPHYR_SDK_INSTALL_DIR=/workspace/zephyr-sdk
fi

if command -v west >/dev/null 2>&1; then
  WEST="$(command -v west)"
elif [[ -x /workspace/zvenv/bin/west ]]; then
  WEST=/workspace/zvenv/bin/west
else
  echo "west not found on PATH. Install Zephyr 4.5 and west, then retry." >&2
  exit 1
fi

if [[ -z "${ZEPHYR_BASE:-}" || ! -d "$ZEPHYR_BASE" ]]; then
  echo "ZEPHYR_BASE is not set. Source your Zephyr 4.5 environment or run west from your workspace." >&2
  echo "See docs/flashing.md." >&2
  exit 1
fi

# Only pass DTC if the caller set it, or if a working dtc is on PATH.
CMAKE_ARGS=()
if [[ -n "${DTC:-}" ]]; then
  CMAKE_ARGS+=(-DDTC="$DTC")
elif command -v dtc >/dev/null 2>&1 && dtc -v >/dev/null 2>&1; then
  CMAKE_ARGS+=(-DDTC="$(command -v dtc)")
fi

echo "ZEPHYR_BASE=$ZEPHYR_BASE"
echo "ZEPHYR_SDK_INSTALL_DIR=${ZEPHYR_SDK_INSTALL_DIR:-unset}"
echo "board=$BOARD  app=$APP  build=$BUILD"

# Run from the app directory so `west build -b nucleo_h723zg .` is the command.
cd "$APP"
if ((${#CMAKE_ARGS[@]})); then
  "$WEST" build -p auto -b "$BOARD" -d "$BUILD" . -- "${CMAKE_ARGS[@]}" "$@"
else
  "$WEST" build -p auto -b "$BOARD" -d "$BUILD" . "$@"
fi

SIZE_TOOL=""
if command -v arm-zephyr-eabi-size >/dev/null 2>&1; then
  SIZE_TOOL="$(command -v arm-zephyr-eabi-size)"
elif [[ -n "${ZEPHYR_SDK_INSTALL_DIR:-}" && -x "$ZEPHYR_SDK_INSTALL_DIR/gnu/arm-zephyr-eabi/bin/arm-zephyr-eabi-size" ]]; then
  SIZE_TOOL="$ZEPHYR_SDK_INSTALL_DIR/gnu/arm-zephyr-eabi/bin/arm-zephyr-eabi-size"
elif command -v arm-none-eabi-size >/dev/null 2>&1; then
  SIZE_TOOL="$(command -v arm-none-eabi-size)"
fi
ELF="$BUILD/zephyr/zephyr.elf"
if [[ -z "$SIZE_TOOL" || ! -f "$ELF" ]]; then
  echo "build finished but size tool or elf missing" >&2
  exit 1
fi

echo "==== size ===="
"$SIZE_TOOL" -A "$ELF" | tee "$BUILD/size.txt"
"$SIZE_TOOL" "$ELF" | tee -a "$BUILD/size.txt"

python3 "$ROOT/scripts/update_metrics_from_build.py" --size-file "$BUILD/size.txt" --elf "build/zephyr/zephyr.elf"
echo "flash/RAM written to model/artifacts/metrics.json"
