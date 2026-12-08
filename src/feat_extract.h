#pragma once

#include "scaler.h"
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* 64-band standardised log spectrum of a 1024-sample window.
 * Must stay in lock-step with model/common.py:extract_features().
 */
void features_from_window(const float *window, float *out_bands);

/* Reconstruct float samples from the int16 replay encoding. */
void features_from_replay_i16(const int16_t *wave_i16, float wave_scale, float *out_bands);

#ifdef __cplusplus
}
#endif
