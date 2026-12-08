#pragma once

#include "infer.h"
#include "scaler.h"

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define APP_NAME "Edgeproof Fit"
#define APP_DEVICE "NUCLEO-H723ZG"
#define APP_RTOS "Zephyr RTOS 4.5"

struct app_snapshot {
	uint32_t t_ms;
	uint32_t window_index;
	uint32_t windows_total;
	int pred_class;
	int true_class; /* -1 if unknown */
	float confidence;
	float scores[MODEL_N_CLASSES];
	float display[FEATURE_DISPLAY];
	uint32_t cycles;
	int infer_status;
	int self_test_tested;
	int self_test_mismatches;
	bool self_test_ran;
	char ipv4[16];
	bool ipv4_ready;
};

void app_snapshot_get(struct app_snapshot *out);
void app_snapshot_set_ip(const char *ip);
const char *app_metrics_json(size_t *len);

int http_init(void);
