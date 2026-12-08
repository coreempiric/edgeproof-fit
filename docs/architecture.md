# Architecture

Edgeproof Fit uses two runtimes that share one dashboard and one int8 model.

```
CWRU recordings (or synthetic fallback)
        │
        ▼
 1024-sample windows @ 12 kHz
        │
        ▼
 64-band log power spectrum  →  small 1D CNN (float)
        │
        ▼
 post-training int8 TFLite  →  C array in firmware
        │
        ├───────────── NUCLEO-H723ZG / Zephyr 4.5
        │                 TFLite Micro + Ethernet HTTP
        │
        └───────────── PC simulator
                          same UI, same int8 model
```

## Board path

- Ethernet (DHCP by default). HTTP on port 80.
- The app replays a compact set of held-out windows stored in flash. This Nucleo image does not read a live accelerometer.
- Feature extract (Hann, 1024-point FFT, 64 log bands, stored scaler) runs on the core.
- TFLite Micro invokes the int8 model. DWT counts cycles around `Invoke()`.
- On boot, eight golden vectors are checked against the exported int8 outputs (±1 LSB).

## PC path

`python sim/server.py` serves `sim/static/index.html` and `/api/*` and steps the same replay set through `model_int8.tflite`. Host inference time is labelled "host, not target".

## API

| Path | Role |
|------|------|
| `GET /` | Dashboard (gzip on the board) |
| `GET /api/health` | Liveness |
| `GET /api/status` | Device, mode (`board` or `simulator`), self-test |
| `GET /api/window` | Waveform, class, scores |
| `GET /api/metrics` | Float vs int8 table payload |

The dashboard is view-only.
