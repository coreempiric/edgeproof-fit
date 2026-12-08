#include "app.h"
#include "replay_data.h"

#include <stdio.h>
#include <string.h>

#include <zephyr/kernel.h>
#include <zephyr/sys/printk.h>
#include <zephyr/logging/log.h>
#include <zephyr/net/http/server.h>
#include <zephyr/net/http/service.h>

LOG_MODULE_REGISTER(http_api, LOG_LEVEL_INF);

static uint8_t index_html_gz[] = {
#include "index.html.gz.inc"
};

static struct http_resource_detail_static index_html_detail = {
	.common = {
		.type = HTTP_RESOURCE_TYPE_STATIC,
		.bitmask_of_supported_http_methods = BIT(HTTP_GET),
		.content_encoding = "gzip",
		.content_type = "text/html",
	},
	.static_data = index_html_gz,
	.static_data_len = sizeof(index_html_gz),
};

#if defined(CONFIG_ARCH_POSIX)
/* native_sim uses offloaded sockets on the host. Port 18080 avoids
 * needing root for port 80 and stays clear of the PC simulator (8080).
 */
static uint16_t fit_http_port = 18080;
#else
static uint16_t fit_http_port = 80;
#endif


HTTP_SERVICE_DEFINE(fit_http_service, NULL, &fit_http_port, 2, 4, NULL, NULL, NULL);

HTTP_RESOURCE_DEFINE(index_resource, fit_http_service, "/", &index_html_detail);

static char window_buf[6144];
static char status_buf[1536];

/* Filled in by scripts after the west build; a weak stub keeps the
 * first compile working if the file is not yet generated.
 */
__attribute__((weak)) const char g_metrics_json[] = "{}";
__attribute__((weak)) const unsigned int g_metrics_json_len = 2;

static const struct http_header json_headers[] = {
	{ .name = "Cache-Control", .value = "no-store" },
};

static int send_json(struct http_response_ctx *response_ctx, const char *buf, size_t len)
{
	response_ctx->status = HTTP_200_OK;
	response_ctx->headers = json_headers;
	response_ctx->header_count = ARRAY_SIZE(json_headers);
	response_ctx->body = (const uint8_t *)buf;
	response_ctx->body_len = len;
	response_ctx->final_chunk = true;
	return 0;
}

static int write_scores(char *dst, size_t n, const float *scores)
{
	int used = 0;
	int r = snprintf(dst, n, "{");

	if (r < 0) {
		return r;
	}
	used += r;
	for (int i = 0; i < MODEL_N_CLASSES; i++) {
		r = snprintf(dst + used, n > (size_t)used ? n - used : 0,
			     "%s\"%s\":%.5f", i ? "," : "", class_names[i], (double)scores[i]);
		if (r < 0) {
			return r;
		}
		used += r;
	}
	r = snprintf(dst + used, n > (size_t)used ? n - used : 0, "}");
	if (r < 0) {
		return r;
	}
	return used + r;
}

static int health_handler(struct http_client_ctx *client, enum http_transaction_status status,
			  const struct http_request_ctx *request_ctx,
			  struct http_response_ctx *response_ctx, void *user_data)
{
	static const char body[] = "{\"ok\":true}";

	ARG_UNUSED(client);
	ARG_UNUSED(request_ctx);
	ARG_UNUSED(user_data);
	if (status != HTTP_SERVER_REQUEST_DATA_FINAL) {
		return 0;
	}
	return send_json(response_ctx, body, sizeof(body) - 1);
}

static struct http_resource_detail_dynamic health_detail = {
	.common = {
		.type = HTTP_RESOURCE_TYPE_DYNAMIC,
		.bitmask_of_supported_http_methods = BIT(HTTP_GET),
		.content_type = "application/json",
	},
	.cb = health_handler,
};

HTTP_RESOURCE_DEFINE(health_resource, fit_http_service, "/api/health", &health_detail);

static int metrics_handler(struct http_client_ctx *client, enum http_transaction_status status,
			   const struct http_request_ctx *request_ctx,
			   struct http_response_ctx *response_ctx, void *user_data)
{
	ARG_UNUSED(client);
	ARG_UNUSED(request_ctx);
	ARG_UNUSED(user_data);
	if (status != HTTP_SERVER_REQUEST_DATA_FINAL) {
		return 0;
	}
	size_t len = 0;
	const char *json = app_metrics_json(&len);

	return send_json(response_ctx, json, len);
}

static struct http_resource_detail_dynamic metrics_detail = {
	.common = {
		.type = HTTP_RESOURCE_TYPE_DYNAMIC,
		.bitmask_of_supported_http_methods = BIT(HTTP_GET),
		.content_type = "application/json",
	},
	.cb = metrics_handler,
};

HTTP_RESOURCE_DEFINE(metrics_resource, fit_http_service, "/api/metrics", &metrics_detail);

static int status_handler(struct http_client_ctx *client, enum http_transaction_status status,
			  const struct http_request_ctx *request_ctx,
			  struct http_response_ctx *response_ctx, void *user_data)
{
	struct app_snapshot snap;
	int n;

	ARG_UNUSED(client);
	ARG_UNUSED(request_ctx);
	ARG_UNUSED(user_data);
	if (status != HTTP_SERVER_REQUEST_DATA_FINAL) {
		return 0;
	}

	app_snapshot_get(&snap);
#if defined(CONFIG_ARCH_POSIX)
	static const char *mode = "native_sim";
#else
	static const char *mode = "board";
#endif

	n = snprintf(status_buf, sizeof(status_buf),
		     "{\"device\":\"%s\",\"rtos\":\"%s\",\"mode\":\"%s\","
		     "\"ipv4\":\"%s\",\"ipv4_ready\":%s,\"uptime_ms\":%u,"
		     "\"window_index\":%u,\"windows_total\":%u,"
		     "\"self_test_ran\":%s,\"self_test_tested\":%d,"
		     "\"self_test_mismatches\":%d,"
		     "\"self_test_ok\":%s}",
		     APP_DEVICE, APP_RTOS, mode,
		     snap.ipv4[0] ? snap.ipv4 : "",
		     snap.ipv4_ready ? "true" : "false",
		     snap.t_ms, snap.window_index, snap.windows_total,
		     snap.self_test_ran ? "true" : "false",
		     snap.self_test_tested, snap.self_test_mismatches,
		     (snap.self_test_ran && snap.self_test_mismatches == 0) ? "true" : "false");
	if (n < 0) {
		return n;
	}
	return send_json(response_ctx, status_buf, (size_t)n);
}

static struct http_resource_detail_dynamic status_detail = {
	.common = {
		.type = HTTP_RESOURCE_TYPE_DYNAMIC,
		.bitmask_of_supported_http_methods = BIT(HTTP_GET),
		.content_type = "application/json",
	},
	.cb = status_handler,
};

HTTP_RESOURCE_DEFINE(status_resource, fit_http_service, "/api/status", &status_detail);

static int window_handler(struct http_client_ctx *client, enum http_transaction_status status,
			  const struct http_request_ctx *request_ctx,
			  struct http_response_ctx *response_ctx, void *user_data)
{
	struct app_snapshot snap;
	char scores[256];
	int used = 0;
	int r;

	ARG_UNUSED(client);
	ARG_UNUSED(request_ctx);
	ARG_UNUSED(user_data);
	if (status != HTTP_SERVER_REQUEST_DATA_FINAL) {
		return 0;
	}

	app_snapshot_get(&snap);
	write_scores(scores, sizeof(scores), snap.scores);

	r = snprintf(window_buf, sizeof(window_buf),
		     "{\"t_ms\":%u,\"fs_hz\":%d,\"window_index\":%u,"
		     "\"windows_total\":%u,\"pred_class\":\"%s\","
		     "\"true_class\":%s%s%s,\"confidence\":%.5f,\"scores\":%s,"
		     "\"cycles\":%u,\"latency_us\":null,"
		     "\"latency_source\":\"to be measured on board\","
		     "\"cycles_source\":\"DWT on target (fill latency after measurement)\","
		     "\"infer_status\":%d,\"waveform\":[",
		     snap.t_ms, FEATURE_FS_HZ, snap.window_index, snap.windows_total,
		     (snap.pred_class >= 0 && snap.pred_class < MODEL_N_CLASSES)
			     ? class_names[snap.pred_class]
			     : "unknown",
		     snap.true_class >= 0 ? "\"" : "null",
		     snap.true_class >= 0 ? class_names[snap.true_class] : "",
		     snap.true_class >= 0 ? "\"" : "",
		     (double)snap.confidence, scores, snap.cycles, snap.infer_status);
	if (r < 0) {
		return r;
	}
	used = r;
	for (int i = 0; i < FEATURE_DISPLAY; i++) {
		r = snprintf(window_buf + used,
			     sizeof(window_buf) > (size_t)used ? sizeof(window_buf) - used : 0,
			     "%s%.5g", i ? "," : "", (double)snap.display[i]);
		if (r < 0) {
			return r;
		}
		used += r;
	}
	r = snprintf(window_buf + used,
		     sizeof(window_buf) > (size_t)used ? sizeof(window_buf) - used : 0, "]}");
	if (r < 0) {
		return r;
	}
	used += r;
	return send_json(response_ctx, window_buf, (size_t)used);
}

static struct http_resource_detail_dynamic window_detail = {
	.common = {
		.type = HTTP_RESOURCE_TYPE_DYNAMIC,
		.bitmask_of_supported_http_methods = BIT(HTTP_GET),
		.content_type = "application/json",
	},
	.cb = window_handler,
};

HTTP_RESOURCE_DEFINE(window_resource, fit_http_service, "/api/window", &window_detail);

int http_init(void)
{
	int ret = http_server_start();

	if (ret) {
		LOG_ERR("http_server_start failed: %d", ret);
		return ret;
	}
	LOG_INF("HTTP server on port %u", fit_http_port);
	printk("Edgeproof Fit: HTTP server on port %u\n", fit_http_port);
	return 0;
}
