# Measuring on-board latency and energy

The comparison table leaves these two fields empty until they are measured on the NUCLEO-H723ZG. Do not publish host times as target figures.

## Latency

The firmware already counts DWT cycles around `interpreter->Invoke()` and reports the raw count in `/api/window` as `cycles`.

1. Flash the board (`docs/flashing.md`) and open the dashboard at the board's IPv4 address.
2. Confirm the core clock. This application's default image runs at **400 MHz SYSCLK** (internal 64 MHz HSI, HCLK 200 MHz, APB 100 MHz; see `boards/nucleo_h723zg.overlay`). Verify in the build's `zephyr.dts` (`clock-frequency` under `&rcc`) or from `CONFIG_SYS_CLOCK_HW_CYCLES_PER_SEC`.
3. Collect at least 100 live `cycles` values from `/api/window` (or a serial log you add). Record median and max.
4. Convert: `latency_us = cycles / (core_hz / 1e6)`.
5. Write the median and the clock you used into `docs/results_on_board.json` using the template below, then rerun `scripts/apply_on_board_results.py` (optional helper) or edit `model/artifacts/metrics.json` by hand:
   - `latency.on_board_us`
   - `latency.on_board_cycles`
   - `latency.source` = `"measured on board"`
6. Rebuild so the embedded `/api/metrics` payload matches, or just update the documented table.

Do not convert a single unconfirmed cycle count and call it a published figure.

## Energy per inference

Energy needs a current measurement on the board supply, not a host estimate.

1. Power the Nucleo from a source you can measure (joulemeter, or a shunt + scope on the 3V3 / ST-LINK power jumper — see the Nucleo-144 user manual for the IDD jumper).
2. Hold the input window fixed so inference is the only periodic work of interest, or gate the measurement around `Invoke()` with a GPIO toggle you add for the run.
3. Record average current and the wall time of one inference (from the latency step).
4. `energy_uJ = V * I_avg_A * latency_s * 1e6`.
5. Store `energy.uJ_per_inference` and set `energy.source` to `"measured on board"`. Note the voltage, instrument, and method in `docs/results_on_board.json`.

## Template: `docs/results_on_board.json`

```json
{
  "latency": {
    "on_board_us": null,
    "on_board_cycles": null,
    "core_hz": 400000000,
    "n_samples": null,
    "median_cycles": null,
    "max_cycles": null,
    "source": "to be measured on board"
  },
  "energy": {
    "uJ_per_inference": null,
    "voltage_v": null,
    "method": null,
    "source": "to be measured on board"
  }
}
```
