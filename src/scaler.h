#pragma once
/* Auto-generated feature scaler. Do not edit. */

#define FEATURE_N_BANDS 64
#define FEATURE_WINDOW 1024
#define FEATURE_DISPLAY 256
#define FEATURE_FS_HZ 12000
#define FEATURE_EPS 1e-12f
#define MODEL_N_CLASSES 4
#define MODEL_INPUT_SCALE 0.0247970093f
#define MODEL_INPUT_ZERO_POINT (16)
#define MODEL_OUTPUT_SCALE 0.00390625f
#define MODEL_OUTPUT_ZERO_POINT (-128)

extern const float feature_mean[FEATURE_N_BANDS];
extern const float feature_std[FEATURE_N_BANDS];
