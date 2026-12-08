# Reproducing the host results

Python 3.10+ with the packages in `requirements.txt`. TensorFlow 2.21 was used here.

```
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

python model/generate_data.py      # fetches CWRU, or --synthetic
python model/train.py              # float train, int8 convert, C export
python -m pytest tests    # C vs Python feature check
python sim/server.py               # dashboard at http://127.0.0.1:8080
```

Seed 42 is fixed in `model/common.py`. The split, scaler, and export all use it.

To force the synthetic generator: `python model/generate_data.py --synthetic`.

Firmware: `docs/flashing.md`. Do not expect the host accuracy or host latency to match the board until you measure on the target.
