# Edgeproof Fit

**int8 model 7.8 KB · firmware 455.5 KB flash / 184.9 KB RAM · accuracy 97.6% float → 97.8% int8 (no drop on this split). Latency and energy: to be measured on board.**

**Hardware:** NUCLEO-H723ZG (STM32H723ZG)
**OS:** Zephyr RTOS 4.5
**Runtime:** TensorFlow Lite Micro (int8 on the board).

## Board demo

[![Edgeproof Fit board demo](docs/media/board-demo.gif)](docs/media/board-demo.mp4)

Recorded on the NUCLEO-H723ZG. Click the preview for the full video ([board-demo.mp4](docs/media/board-demo.mp4)).

## What this project does

- Takes a bearing-vibration fault classifier from a float baseline to an int8 TFLite Micro model.
- Runs that int8 model on the **NUCLEO-H723ZG** under **Zephyr RTOS 4.5**.
- Serves a view-only web UI over Ethernet.
- Reports accuracy, flash and RAM from real host tests and a real `west` build. Latency and energy stay unset until they are measured on the board.

This is one of two [Edgeproof](../README.md) demos by CoreEmpiric. The other is [Edgeproof Bounds](../edgeproof-bounds/).

## Build and flash

From a Zephyr 4.5 west workspace, with `tflite-micro` enabled once (see [`docs/flashing.md`](docs/flashing.md)):

```bash
cd edgeproof-fit
rm -rf build && west build -b nucleo_h723zg .
west flash -r openocd
```

That command is enough. `CMakeLists.txt` clears the board script's `connect_assert_srst` (STM32H7 cannot be examined while NRST is held). Do not pass `connect_assert_srst` yourself, and do not hold the black reset button during the command. If OpenOCD reports `AP write error, reset will not halt`, tap the button once, release it, and run the command again. After a write that stops at `pc: 0x20000064`, tap the button once to start the image.

The default image uses the internal 64 MHz HSI and a 400 MHz PLL (SYSCLK 400 MHz, HCLK 200 MHz, APB 100 MHz), set in `boards/nucleo_h723zg.overlay`. The stock board clock (ST-LINK 8 MHz HSE bypass, 550 MHz PLL) panicked during early clock setup on a NUCLEO-H723ZG before UART was up.

You can also copy `build/zephyr/zephyr.bin` onto the `NOD_H723ZG` drive. Default IPv4 is `192.0.2.1/24` (set in `prj.conf`). On a direct cable, set the PC to `192.0.2.3/24` with no gateway. Full notes, including a blank-console / no-ping checklist: [`docs/flashing.md`](docs/flashing.md).

## Quick start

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
sim/static/ dashboard page, embedded in the firmware (gzip) and served at /
model/      data, training, export
docs/       architecture, method, data, flashing, results, media
scripts/    optional build helper, native_sim check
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
