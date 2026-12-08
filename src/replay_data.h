#pragma once

#include <stdint.h>
#include "scaler.h"

extern const int replay_count;
extern const float replay_wave_scale;
extern const char *const class_names[MODEL_N_CLASSES];
extern const int16_t replay_wave_i16[][1024];
extern const int16_t replay_disp_i16[][256];
extern const int replay_label[];
