# Results

Edgeproof Fit host and build figures.

Host figures are from the held-out test set (seed 42, 500 windows) after `python model/train.py`. Flash and RAM are from `arm-zephyr-eabi-size` on `build/zephyr/zephyr.elf`. The default image uses the internal 64 MHz HSI and a 400 MHz PLL (SYSCLK 400 MHz, HCLK 200 MHz, APB 100 MHz), not the stock board 550 MHz clock. Latency and energy are not measured on the board in this tree.

| Metric | Float | int8 | Source |
|--------|-------|------|--------|
| Accuracy (test) | 97.6% | 97.8% | host (held-out test set) |
| Model size | 8.2 KB (8440 B) | 7.8 KB (7936 B) | host file size |
| Firmware flash | — | 455.5 KB (466384 B) | measured from west build (text + data) |
| Firmware RAM | — | 184.9 KB (189369 B) | data + bss, including 16 KB Ethernet buffer in SRAM2 and a 32 KB kernel heap |
| Latency / inference | 0.008 ms median | to be measured on board | host figure is host, not target |
| Energy / inference | — | to be measured on board | see `scripts/measure_on_board.md` |

int8 was slightly above float on this split; that is reported honestly, not as a general gain.

Architecture: 788-parameter 1D CNN, 4 classes. Data: CWRU Bearing Data Center, drive-end channel (`data_used: CWRU` in `model/artifacts/data_manifest.json`).

Limitations: one public dataset, one Nucleo image, no live sensor, no system-level safety case, no certification claim.
