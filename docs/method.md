# Method

## Model

Small 1D CNN on a 64-band log power spectrum (788 parameters).

- Conv1D 8 filters, kernel 5, ReLU, same pad
- MaxPool 1D, stride 2
- Conv1D 16 filters, kernel 3, ReLU, same pad
- Global average pool
- Dense 16, ReLU
- Dense 4, softmax

Classes: normal, inner race, outer race, ball.

## Features

Each example is a 1024-sample window at 12 kHz (about 85 ms). DC is removed, a periodic Hann window is applied, a 1024-point real FFT is taken, bins 1–512 are folded into 64 equal bands, and `log(power + 1e-12)` is standardised with the training-set mean and standard deviation. The C path in `src/feat_extract.c` is written to match `model/common.py`.

## Training

- Seed 42, stratified 70 / 15 / 15 split, classes balanced by undersampling
- Adam, batch 64, early stopping on validation loss
- Host metrics: Keras float, float TFLite, and int8 TFLite on the same test set

## Quantization

Full-integer post-training quantization, int8 in and out, representative set of 200 training windows. The firmware never runs the float graph.

## What this does not claim

Accuracy is a host figure on this split. Flash and RAM are from the `west` image. Latency and energy stay unset until they are measured on the board (`scripts/measure_on_board.md`). A self-test of eight goldens is not a system safety case, and int8 agreement of ±1 LSB is not a formal proof.
