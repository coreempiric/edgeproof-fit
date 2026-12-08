# Edgeproof Fit

**int8 model 7.8 KB · firmware 455.5 KB flash / 184.9 KB RAM · accuracy 97.6% float → 97.8% int8 (no drop on this split). Latency and energy: to be measured on board.**

**Hardware:** NUCLEO-H723ZG (STM32H723ZG)
**OS:** Zephyr RTOS 4.5
**Runtime:** TensorFlow Lite Micro (int8 on the board), plus a PC simulator with the same UI.

## Demo (PC simulator)

This clip is the PC simulator replaying the same dashboard the board serves. A board recording can replace it once the Nucleo is on the bench.

<video src="docs/media/demo.mp4" autoplay loop muted playsinline controls width="100%"></video>

[Animated GIF preview](docs/media/demo.gif) (12 s; the mp4 is the full 45 s clip)

## What this project does

- Takes a bearing-vibration fault classifier from a float baseline to an int8 TFLite Micro model.
- Runs that int8 model on the **NUCLEO-H723ZG** under **Zephyr RTOS 4.5**.
- Serves a view-only web UI over Ethernet (same page on the board and on a PC).
- Reports accuracy, flash and RAM from real host tests and a real `west` build. Latency and energy stay unset until they are measured on the board.
- Works without a board: `python sim/server.py` replays the same model and the same dashboard.

This is one of two [Edgeproof](../README.md) demos by CoreEmpiric. The other is [Edgeproof Bounds](../edgeproof-bounds/).

## Build and flash

From a Zephyr 4.5 west workspace, with `tflite-micro` enabled once (see [`docs/flashing.md`](docs/flashing.md)):

```bash
cd edgeproof-fit
rm -rf build && west build -b nucleo_h723zg .
west flash -r openocd
```

If the board refuses to halt:

```bash
west flash -r openocd --cmd-pre-init 'reset_config srst_only srst_nogate connect_assert_srst'
```

The default image uses the internal 64 MHz HSI and a 400 MHz PLL (SYSCLK 400 MHz, HCLK 200 MHz, APB 100 MHz), set in `boards/nucleo_h723zg.overlay`. The stock board clock (ST-LINK 8 MHz HSE bypass, 550 MHz PLL) panicked during early clock setup on a NUCLEO-H723ZG before UART was up.

You can also copy `build/zephyr/zephyr.bin` onto the `NOD_H723ZG` drive. Default IPv4 is `192.0.2.1/24` (set in `prj.conf`). On a direct cable, set the PC to `192.0.2.3/24` with no gateway. Full notes, including a blank-console / no-ping checklist: [`docs/flashing.md`](docs/flashing.md).

## Quick start

### PC simulator

No board required. Uses the same `sim/static/index.html` and the same int8 model.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
# artifacts in model/artifacts/ are already exported; or regenerate:
# python model/generate_data.py && python model/train.py
python sim/server.py          # http://127.0.0.1:8080
```

Open the URL. The badge says “PC simulator”.

### native_sim (no board)

Same application logic in a host process (not a model of the STM32H7). HTTP on `127.0.0.1:18080`. On a 64-bit host without 32-bit `gcc-multilib`, use the 64-bit variant:

```bash
cd edgeproof-fit
rm -rf build-native && west build -b native_sim/native/64 . -d build-native
./scripts/run_native_sim.sh
```

(The default `rm -rf build-native && west build -b native_sim . -d build-native` needs a 32-bit host toolchain.)

### Tests

```bash
python -m pytest tests
```

## Results

Host test set, seed 42, 500 windows. Flash and RAM from `arm-zephyr-eabi-size` on `build/zephyr/zephyr.elf` (from `arm-zephyr-eabi-size` on `build/zephyr/zephyr.elf`).

| Metric | Float | int8 | Source |
|--------|-------|------|--------|
| Accuracy (test) | 97.6% | 97.8% | host (held-out test set) |
| Model size | 8.2 KB | 7.8 KB | host file size |
| Firmware flash | — | 455.5 KB | measured from west build |
| Firmware RAM | — | 184.9 KB | data + bss (includes 16 KB Ethernet buffer and 32 KB heap) |
| Latency / inference | 0.008 ms | to be measured on board | host figure is **host, not target** |
| Energy / inference | — | to be measured on board | see `scripts/measure_on_board.md` |

int8 was slightly above float on this split; that is not treated as a general gain.

Data used: **CWRU Bearing Data Center** (drive-end, official site). Raw `.mat` files are fetched, not redistributed. See [docs/data.md](docs/data.md).

## How it works

- 1024-sample windows at 12 kHz → 64-band log power spectrum → small 1D CNN (788 parameters, 4 classes: normal, inner race, outer race, ball).
- Post-training full-integer int8. Firmware runs only the int8 graph.
- On-boot golden self-test (8 vectors, ±1 LSB).
- DWT cycle counts are taken around `Invoke()` and exposed as raw `cycles` in `/api/window`. They are not published as a latency figure until the measurement steps in `scripts/measure_on_board.md` are done.

LD1 (green, `led0`) blinks twice when `main` starts, then stays on once the network interface is up. This firmware does not drive LD3 (red).

## Layout

```
CMakeLists.txt, prj.conf, linker/, boards/
            out-of-tree Zephyr 4.5 application (NUCLEO-H723ZG; native_sim overlay)
src/        firmware sources
sim/        PC simulator and the dashboard (sim/static)
model/      data, training, export
docs/       architecture, method, data, flashing, results, media
scripts/    optional build helper, demo recording, native_sim check
tests/      C vs Python feature check
west.yml    optional: bootstrap a fresh workspace
LICENSE
```

## Reproduce

[docs/reproduce.md](docs/reproduce.md) · [docs/method.md](docs/method.md) · [docs/architecture.md](docs/architecture.md)

## Limitations

This is an Edgeproof Fit demonstration, not a certified product and not a system safety case. Accuracy is a host figure on one public split. The Nucleo image replays stored windows; it does not read a live accelerometer. Latency and energy stay unset until they are measured on the board.

## Licence

Source in this repository is Apache-2.0. CWRU recordings remain subject to Case Western Reserve University terms; cite the [Bearing Data Center](https://engineering.case.edu/bearingdatacenter).
