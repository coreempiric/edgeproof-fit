#include "feat_extract.h"

#include <math.h>
#include <stdint.h>

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

static float s_re[FEATURE_WINDOW];
static float s_im[FEATURE_WINDOW];

static void fft_radix2(float *re, float *im, int n)
{
	for (int i = 1, j = 0; i < n; i++) {
		int bit = n >> 1;

		for (; j & bit; bit >>= 1) {
			j ^= bit;
		}
		j ^= bit;
		if (i < j) {
			float tr = re[i];
			float ti = im[i];

			re[i] = re[j];
			im[i] = im[j];
			re[j] = tr;
			im[j] = ti;
		}
	}

	for (int len = 2; len <= n; len <<= 1) {
		float ang = -2.0f * (float)M_PI / (float)len;
		float wlen_r = cosf(ang);
		float wlen_i = sinf(ang);

		for (int i = 0; i < n; i += len) {
			float wr = 1.0f;
			float wi = 0.0f;

			for (int j = 0; j < len / 2; j++) {
				int u = i + j;
				int v = u + len / 2;
				float tr = wr * re[v] - wi * im[v];
				float ti = wr * im[v] + wi * re[v];

				re[v] = re[u] - tr;
				im[v] = im[u] - ti;
				re[u] += tr;
				im[u] += ti;

				float nwr = wr * wlen_r - wi * wlen_i;

				wi = wr * wlen_i + wi * wlen_r;
				wr = nwr;
			}
		}
	}
}

void features_from_window(const float *window, float *out_bands)
{
	float mean = 0.0f;

	for (int i = 0; i < FEATURE_WINDOW; i++) {
		mean += window[i];
	}
	mean /= (float)FEATURE_WINDOW;

	for (int i = 0; i < FEATURE_WINDOW; i++) {
		float w = 0.5f * (1.0f - cosf(2.0f * (float)M_PI * (float)i /
					     (float)FEATURE_WINDOW));

		s_re[i] = (window[i] - mean) * w;
		s_im[i] = 0.0f;
	}

	fft_radix2(s_re, s_im, FEATURE_WINDOW);

	for (int b = 0; b < FEATURE_N_BANDS; b++) {
		float acc = 0.0f;

		for (int k = 0; k < 8; k++) {
			int bin = 1 + b * 8 + k;
			acc += s_re[bin] * s_re[bin] + s_im[bin] * s_im[bin];
		}
		acc /= 8.0f;

		float logp = logf(acc + FEATURE_EPS);

		out_bands[b] = (logp - feature_mean[b]) / feature_std[b];
	}
}

static float s_window[FEATURE_WINDOW];

void features_from_replay_i16(const int16_t *wave_i16, float wave_scale, float *out_bands)
{
	for (int i = 0; i < FEATURE_WINDOW; i++) {
		s_window[i] = (float)wave_i16[i] * wave_scale;
	}
	features_from_window(s_window, out_bands);
}
