# Data

## Primary: CWRU Bearing Data Center

Public research recordings from Case Western Reserve University.

- Site: https://engineering.case.edu/bearingdatacenter
- Channel: drive-end
- Files (official `https://engineering.case.edu/sites/default/files/{id}.mat`):
  - Normal (48 kHz, resampled to 12 kHz): 97, 98, 99, 100
  - Inner race 0.007": 105–108
  - Ball 0.007": 118–121
  - Outer race 0.007", 6 o'clock: 130–133
- Fault files are recorded at 12 kHz. Windows are 1024 samples, hop 512, after a 48 kHz → 12 kHz resample on the normal set.

Raw `.mat` files are not stored in this repository. `python model/generate_data.py` fetches them into `model/data/raw/` (ignored by git). Use is subject to CWRU terms; cite the Bearing Data Center.

Derived artifacts committed for the offline demo: the trained models, scaler, goldens, and a 40-window replay set (`model/artifacts/`).

## Fallback: synthetic generator

If the official files cannot be fetched, the same script builds sine + harmonics + noise windows with periodic inner-race, outer-race, or ball bursts at public 6205-2RS fault-rate ratios. The manifest records `data_used: synthetic`.

## Which one was used

See `model/artifacts/data_manifest.json` (`data_used`). The dashboard footer reads the same field from `/api/metrics`.
