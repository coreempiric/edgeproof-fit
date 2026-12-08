#pragma once

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

struct infer_result {
	int pred_class;
	float confidence;
	float scores[4];
	uint32_t cycles;
	int status; /* 0 ok, <0 error */
};

int infer_init(void);

/* features: FEATURE_N_BANDS standardised floats. */
int infer_run(const float *features, struct infer_result *out);

/* Compare firmware outputs to exported goldens. Returns mismatches. */
int infer_self_test(int *tested);

#ifdef __cplusplus
}
#endif
