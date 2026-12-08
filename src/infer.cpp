#include "infer.h"

#include "goldens.h"
#include "model_data.h"
#include "scaler.h"

#include <cmath>
#include <cstring>

#include <tensorflow/lite/micro/micro_interpreter.h>
#include <tensorflow/lite/micro/micro_log.h>
#include <tensorflow/lite/micro/micro_mutable_op_resolver.h>
#include <tensorflow/lite/schema/schema_generated.h>

#if defined(CONFIG_CPU_CORTEX_M)
#include <cmsis_core.h>
#endif

namespace {

constexpr int kTensorArenaSize = 32 * 1024;
uint8_t tensor_arena[kTensorArenaSize];

const tflite::Model *model = nullptr;
tflite::MicroInterpreter *interpreter = nullptr;
TfLiteTensor *input = nullptr;
TfLiteTensor *output = nullptr;
bool ready = false;

void dwt_enable(void)
{
#if defined(CONFIG_CPU_CORTEX_M) && defined(DWT) && defined(CoreDebug)
	CoreDebug->DEMCR |= CoreDebug_DEMCR_TRCENA_Msk;
	DWT->CYCCNT = 0;
	DWT->CTRL |= DWT_CTRL_CYCCNTENA_Msk;
#endif
}

int8_t quantize(float x, float scale, int zero_point)
{
	int q = (int)lrintf(x / scale) + zero_point;

	if (q < -128) {
		q = -128;
	}
	if (q > 127) {
		q = 127;
	}
	return (int8_t)q;
}

} /* namespace */

int infer_init(void)
{
	dwt_enable();

	model = tflite::GetModel(g_model);
	if (model->version() != TFLITE_SCHEMA_VERSION) {
		MicroPrintf("model schema %d, expected %d", model->version(),
			    TFLITE_SCHEMA_VERSION);
		return -1;
	}

	static tflite::MicroMutableOpResolver<8> resolver;
	if (resolver.AddConv2D() != kTfLiteOk ||
	    resolver.AddMaxPool2D() != kTfLiteOk ||
	    resolver.AddReshape() != kTfLiteOk ||
	    resolver.AddExpandDims() != kTfLiteOk ||
	    resolver.AddMean() != kTfLiteOk ||
	    resolver.AddFullyConnected() != kTfLiteOk ||
	    resolver.AddSoftmax() != kTfLiteOk) {
		MicroPrintf("op resolver failed");
		return -2;
	}

	static tflite::MicroInterpreter static_interpreter(model, resolver, tensor_arena,
							   kTensorArenaSize);
	interpreter = &static_interpreter;

	if (interpreter->AllocateTensors() != kTfLiteOk) {
		MicroPrintf("AllocateTensors failed (arena %d)", kTensorArenaSize);
		return -3;
	}

	input = interpreter->input(0);
	output = interpreter->output(0);
	ready = true;
	MicroPrintf("tflm ready  arena used %d / %d  input %d x %d x %d",
		    (int)interpreter->arena_used_bytes(), kTensorArenaSize,
		    input->dims->data[1], input->dims->size > 2 ? input->dims->data[2] : 1,
		    input->dims->size > 3 ? input->dims->data[3] : 1);
	return 0;
}

int infer_run(const float *features, struct infer_result *out)
{
	if (!ready || features == nullptr || out == nullptr) {
		return -1;
	}

	memset(out, 0, sizeof(*out));

	int8_t *in = input->data.int8;
	float scale = input->params.scale;
	int zp = input->params.zero_point;
	int n_in = input->bytes; /* int8 input, one byte per element */

	if (n_in < FEATURE_N_BANDS) {
		out->status = -2;
		return -2;
	}
	for (int i = 0; i < FEATURE_N_BANDS; i++) {
		in[i] = quantize(features[i], scale, zp);
	}

	uint32_t t0 = 0;
	uint32_t t1 = 0;
#if defined(CONFIG_CPU_CORTEX_M) && defined(DWT)
	t0 = DWT->CYCCNT;
#endif
	TfLiteStatus st = interpreter->Invoke();
#if defined(CONFIG_CPU_CORTEX_M) && defined(DWT)
	t1 = DWT->CYCCNT;
#endif
	out->cycles = t1 - t0;

	if (st != kTfLiteOk) {
		out->status = -3;
		return -3;
	}

	const int8_t *qout = output->data.int8;
	float oscale = output->params.scale;
	int ozp = output->params.zero_point;
	int best = 0;
	float best_s = -1e9f;

	for (int i = 0; i < MODEL_N_CLASSES; i++) {
		float s = (qout[i] - ozp) * oscale;
		out->scores[i] = s;
		if (s > best_s) {
			best_s = s;
			best = i;
		}
	}
	out->pred_class = best;
	out->confidence = best_s;
	out->status = 0;
	return 0;
}

int infer_self_test(int *tested)
{
	int mismatches = 0;
	int n = golden_count;

	if (tested) {
		*tested = n;
	}
	if (!ready) {
		return -1;
	}

	for (int g = 0; g < n; g++) {
		memcpy(input->data.int8, golden_input_q[g], FEATURE_N_BANDS);
		if (interpreter->Invoke() != kTfLiteOk) {
			mismatches++;
			continue;
		}
		for (int i = 0; i < MODEL_N_CLASSES; i++) {
			int got = input ? output->data.int8[i] : 0;
			int exp = golden_output_q[g][i];
			int err = got - exp;
			if (err > 1 || err < -1) {
				mismatches++;
				break;
			}
		}
	}
	return mismatches;
}
