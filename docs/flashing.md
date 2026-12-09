# Flashing the NUCLEO-H723ZG

Edgeproof Fit · CoreEmpiric. Small models. Proven limits.

This directory is a standard out-of-tree Zephyr RTOS 4.5 application for the STM32H723ZG on the NUCLEO-H723ZG. It serves the view-only dashboard over Ethernet and runs the int8 TFLite Micro vibration-fault classifier.

## Enable TensorFlow Lite Micro in Zephyr 4.5

In Zephyr 4.5, `tflite-micro` is an *optional* west project (`zephyr/submanifests/optional.yaml`). The default group filter excludes it, so a plain `west update` does not fetch it. From your Zephyr 4.5 workspace:

```bash
west config manifest.group-filter -- +optional
west update
```

To pull only this module, rather than every optional project:

```bash
west config manifest.project-filter -- +tflite-micro
west update
```

(The official TFLite Micro sample documents the project-filter form.) `cmsis-nn` is a default Zephyr module and arrives with a normal `west update`. This application already sets `CONFIG_TENSORFLOW_LITE_MICRO=y` in `prj.conf`.

## Build and flash

From a Zephyr 4.5 west workspace, with this repo on disk:

```bash
cd edgeproof-fit
rm -rf build && west build -b nucleo_h723zg .
```

The image is written to `build/zephyr/zephyr.{elf,bin,hex}`. Flash and RAM figures are printed at the end of the build and summarised in `docs/results.md`.

`./scripts/build.sh` is an optional helper that runs the same build and writes flash/RAM into `model/artifacts/metrics.json`. It prefers `ZEPHYR_BASE` and `west` from your environment.

The default build applies `boards/nucleo_h723zg.overlay` automatically: internal 64 MHz HSI, PLL 400 MHz (SYSCLK 400 MHz, HCLK 200 MHz, APB 100 MHz).

### Flash

```bash
west flash -r openocd
```

That command is enough. `CMakeLists.txt` clears the board script's `connect_assert_srst` before `init`. `connect_assert_srst` makes this STM32H7 fail examine (`AP write error, reset will not halt`) because AXI is down while NRST is held. Do not pass that flag, and do not hold the black reset button during the command. If examine fails with that error while the flag is already `connect_deassert_srst`, tap the button once, release it, and run the command again. A finished write often leaves the core stopped at `pc: 0x20000064`; tap the button once to start the image.

The board default runner is STM32CubeProgrammer (`west flash` with no `-r`). As a last resort, copy `build/zephyr/zephyr.bin` onto the `NOD_H723ZG` mass-storage drive exposed by the ST-Link.

## IPv4

The default address is static `192.0.2.1/24`, gateway `192.0.2.2`, set in `prj.conf` (DHCP is off). On a direct PC-to-board cable, set the PC to `192.0.2.3/24` with **no gateway** (do not give the PC the board address). Then: `ping 192.0.2.1` and open `http://192.0.2.1/`. On a LAN, change `CONFIG_NET_CONFIG_MY_IPV4_ADDR` (and the gateway/netmask) in `prj.conf` to match that network and rebuild.

## Console

The NUCLEO-H723ZG console is USART3 on the ST-LINK virtual COM port (PD8/PD9), **115200 8N1, flow control OFF**. After reset you should see a Zephyr boot banner, then the lines listed under Troubleshooting below. Logging is in immediate mode; a fatal error stays on the console (`CONFIG_RESET_ON_FATAL_ERROR=n`, `CONFIG_FAULT_DUMP=2`, `CONFIG_ASSERT=y`) instead of resetting in a loop.

## Ethernet jumpers

The board devicetree documents that **JP6 and SB72 must be ON** for the Ethernet PHY. A direct cable to a PC at 192.0.2.3/24 is enough; both RJ45 LEDs on means the PHY has link, not that the MAC or the IP stack is running.

## Status LED

If the `led0` alias is present (it is on this board: LD1, green, PB0):

1. Two short pulses when firmware reaches `main`.
2. Solid on once the default network interface is up.

This image does not drive LD3 (red, PB14). A solid red LED next to the ST-LINK is often the ST-LINK power/COM indicator and is not a firmware status.

## Troubleshooting: no serial output / no ping / direct-cable setup

Checks that match a silent USART3 and unanswered ARP after a flash:

1. **Serial path.** Open the ST-LINK VCP (`/dev/ttyACM*` on Linux, `COMx` on Windows), 115200 8N1, flow control OFF. Reset the board after opening the port. If Zephyr `hello_world` on this board also prints nothing, the issue is the COM port or the ST-LINK, not this application.
2. **Confirm the image is the one you just built.** `west flash` (default STM32CubeProgrammer), or `west flash -r openocd`, or copy `build/zephyr/zephyr.bin` onto `NOD_H723ZG`. `west flash -r openocd` already uses the H7-safe reset mode from `CMakeLists.txt`. Do not add `connect_assert_srst`.
3. **What the console should show** (115200, USART3), in roughly this order:

   ```
   Edgeproof Fit: early boot
   *** Booting Zephyr OS build v4.5.0 ***
   Edgeproof Fit: main
   [00:00:00.000,000] <inf> fit_deploy: Edgeproof Fit  NUCLEO-H723ZG  Zephyr RTOS 4.5
   tflm ready  arena used … / 32768  …
   Edgeproof Fit: self-test  8 goldens  mismatches=0
   [00:00:00.xxx] <inf> net_config: IPv4 address: 192.0.2.1
   Edgeproof Fit: HTTP server on port 80
   [00:00:00.xxx] <inf> fit_deploy: network up: LD1 (green) on
   ```

   The `early boot` line is a `printk` from a `PRE_KERNEL_2` `SYS_INIT`, so it should appear even if later init faults.
4. **If there is no byte at all**, including no `early boot` and no Zephyr banner, the core is not running this image (flash/reset/COM), or it faults before USART3 is up. Check LD1: two blinks means `main` ran even if you are on the wrong tty.
5. **If the banner prints but ping/ARP does not.** Set the PC to 192.0.2.3/24 on a direct cable (do not set the PC to 192.0.2.1). Confirm JP6 and SB72 are ON. Then: `ping 192.0.2.1` and open `http://192.0.2.1/`. LD1 should be solid once the iface is up.

This firmware was also run under Zephyr `native_sim` (application logic, HTTP, `/api/*`, int8 self-test). QEMU has no `stm32h723` machine, and a Renode STM32H7 platform was not used to execute the real-board ELF, so USART3, the STM32 MAC/PHY, and ETH DMA on the wire are not verified without the board.

## Troubleshooting: blank console after reset

The default image clocks the core from the internal 64 MHz HSI into a 400 MHz PLL (SYSCLK 400 MHz, HCLK 200 MHz, APB 100 MHz), via `boards/nucleo_h723zg.overlay`.

On a NUCLEO-H723ZG, the stock Zephyr board clock (ST-LINK 8 MHz HSE bypass, PLL 550 MHz) asserted during early clock setup, before USART3 was up (clock-setup assert, reason 4, kernel panic via SVC). With `CONFIG_RESET_ON_FATAL_ERROR=n` the core then sits in `arch_system_halt()`. The symptom is a **blank console**, and the reset button (B2) appears to do nothing because it only re-enters the same halt.

That path is no longer the default. If you still see a blank USART3 after a flash of the default image:

1. Confirm the terminal: ST-LINK VCP (`/dev/ttyACM*` on Linux), **115200 8N1**, flow control **OFF** (for example `minicom -D /dev/ttyACM0 -b 115200`, hardware flow control off). Try the other `/dev/ttyACM*` node if more than one appears.
2. A fatal error in early boot **halts** (`CONFIG_RESET_ON_FATAL_ERROR=n` by design). Pressing B2 only reproduces it. Attach with OpenOCD / GDB and check whether the program counter is in `arch_system_halt` (and look at the fault/assert reason).
3. Flashing with OpenOCD may need you to **hold B2 only while OpenOCD connects**, then press/release once after the flash command returns, so the probe can attach to a core that is already halted.


## Run on Zephyr native_sim (no board)

The same sources build for `native_sim` with `boards/native_sim.conf` (and `boards/native_sim_native_64.conf` for the 64-bit variant). Ethernet TAP is disabled; offloaded sockets bind on the host. The HTTP port is 18080 so it does not need root.

```bash
cd edgeproof-fit
# Default 32-bit native_sim needs gcc-multilib / libc6-dev-i386:
rm -rf build-native && west build -b native_sim . -d build-native
# 64-bit host without those packages:
rm -rf build-native && west build -b native_sim/native/64 . -d build-native
./scripts/run_native_sim.sh
```

`run_native_sim.sh` starts `build-native/zephyr/zephyr.exe`, checks the boot lines, and `curl`s `/`, `/api/health`, `/api/status`, `/api/metrics`, and `/api/window`. The int8 self-test must report 8 goldens with 0 mismatches.
