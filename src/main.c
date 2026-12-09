#include "app.h"
#include "feat_extract.h"
#include "http.h"
#include "infer.h"
#include "replay_data.h"

#include <stdio.h>
#include <string.h>
#include <zephyr/init.h>
#include <zephyr/kernel.h>
#include <zephyr/sys/printk.h>
#include <zephyr/logging/log.h>
#include <zephyr/net/net_config.h>
#include <zephyr/net/net_if.h>
#include <zephyr/net/net_event.h>
#include <zephyr/net/net_ip.h>
#include <zephyr/net/net_mgmt.h>
#if defined(CONFIG_NET_DHCPV4)
#include <zephyr/net/dhcpv4.h>
#endif

#if DT_NODE_EXISTS(DT_ALIAS(led0))
#include <zephyr/drivers/gpio.h>
#define STATUS_LED_AVAILABLE 1
static const struct gpio_dt_spec status_led = GPIO_DT_SPEC_GET(DT_ALIAS(led0), gpios);
#else
#define STATUS_LED_AVAILABLE 0
#endif

LOG_MODULE_REGISTER(fit_deploy, LOG_LEVEL_INF);

static int edgeproof_early_boot(void)
{
	/* PRE_KERNEL_2: UART is already up. Visible even if we fault before main. */
	printk("Edgeproof Fit: early boot\n");
	return 0;
}

SYS_INIT(edgeproof_early_boot, PRE_KERNEL_2, 99);

#if STATUS_LED_AVAILABLE
static void status_led_init(void)
{
	int i;

	if (!gpio_is_ready_dt(&status_led)) {
		LOG_WRN("led0 present in DT but not ready");
		return;
	}
	gpio_pin_configure_dt(&status_led, GPIO_OUTPUT_INACTIVE);
	/* Two short pulses: firmware reached main, visible without a console. */
	for (i = 0; i < 2; i++) {
		gpio_pin_set_dt(&status_led, 1);
		k_msleep(80);
		gpio_pin_set_dt(&status_led, 0);
		k_msleep(80);
	}
}

static void status_led_net(bool up)
{
	if (gpio_is_ready_dt(&status_led)) {
		gpio_pin_set_dt(&status_led, up ? 1 : 0);
	}
}

static bool net_is_up(void)
{
	struct net_if *iface = net_if_get_default();

	return iface != NULL && net_if_is_up(iface);
}
#endif

/* Invoke() plus the snapshot, with room for an Ethernet IRQ frame. */
#define REPLAY_STACK_SIZE 16384
#define REPLAY_PERIOD_MS  200

static K_MUTEX_DEFINE(snap_mutex);
static struct app_snapshot snap;
static const uint8_t *metrics_bytes;
static size_t metrics_len;

extern const unsigned char g_metrics_json[];
extern const unsigned int g_metrics_json_len;

static struct net_mgmt_event_callback ipv4_cb;

static void ipv4_handler(struct net_mgmt_event_callback *cb, uint64_t event,
			 struct net_if *iface)
{
	struct net_if_config *cfg = net_if_get_config(iface);
	char buf[NET_IPV4_ADDR_LEN];

	ARG_UNUSED(cb);
	if (event != NET_EVENT_IPV4_ADDR_ADD || cfg == NULL || cfg->ip.ipv4 == NULL) {
		return;
	}

	for (int i = 0; i < NET_IF_MAX_IPV4_ADDR; i++) {
		enum net_addr_type typ = cfg->ip.ipv4->unicast[i].ipv4.addr_type;
		const struct in_addr *addr = &cfg->ip.ipv4->unicast[i].ipv4.address.in_addr;

		if (typ != NET_ADDR_DHCP && typ != NET_ADDR_MANUAL) {
			continue;
		}
		if (addr->s_addr == 0) {
			continue;
		}
		net_addr_ntop(NET_AF_INET, addr, buf, sizeof(buf));
		LOG_INF("IPv4 %s", buf);
		app_snapshot_set_ip(buf);
		return;
	}
}

#if defined(CONFIG_NET_DHCPV4)
static void start_dhcpv4(struct net_if *iface, void *user_data)
{
	ARG_UNUSED(user_data);
	net_dhcpv4_start(iface);
}
#endif

void app_snapshot_get(struct app_snapshot *out)
{
	k_mutex_lock(&snap_mutex, K_FOREVER);
	*out = snap;
	snap.t_ms = k_uptime_get_32();
	out->t_ms = snap.t_ms;
	k_mutex_unlock(&snap_mutex);
}

void app_snapshot_set_ip(const char *ip)
{
	k_mutex_lock(&snap_mutex, K_FOREVER);
	strncpy(snap.ipv4, ip, sizeof(snap.ipv4) - 1);
	snap.ipv4[sizeof(snap.ipv4) - 1] = '\0';
	snap.ipv4_ready = true;
	k_mutex_unlock(&snap_mutex);
}

const char *app_metrics_json(size_t *len)
{
	if (len) {
		*len = metrics_len;
	}
	return (const char *)metrics_bytes;
}

static void replay_step(uint32_t idx)
{
	float features[FEATURE_N_BANDS];
	struct infer_result result;
	struct app_snapshot next;

	features_from_replay_i16(replay_wave_i16[idx], replay_wave_scale, features);
	infer_run(features, &result);

	k_mutex_lock(&snap_mutex, K_FOREVER);
	next = snap;
	next.t_ms = k_uptime_get_32();
	next.window_index = idx;
	next.windows_total = (uint32_t)replay_count;
	next.pred_class = result.pred_class;
	next.true_class = replay_label[idx];
	next.confidence = result.confidence;
	memcpy(next.scores, result.scores, sizeof(next.scores));
	next.cycles = result.cycles;
	next.infer_status = result.status;
	for (int i = 0; i < FEATURE_DISPLAY; i++) {
		next.display[i] = (float)replay_disp_i16[idx][i] * replay_wave_scale;
	}
	snap = next;
	k_mutex_unlock(&snap_mutex);
}

static void replay_thread_fn(void *p1, void *p2, void *p3)
{
	uint32_t idx = 0;

	ARG_UNUSED(p1);
	ARG_UNUSED(p2);
	ARG_UNUSED(p3);

	while (1) {
		replay_step(idx);
		idx = (idx + 1) % (uint32_t)replay_count;
		k_sleep(K_MSEC(REPLAY_PERIOD_MS));
	}
}

K_THREAD_STACK_DEFINE(replay_stack, REPLAY_STACK_SIZE);
static struct k_thread replay_thread;

int main(void)
{
	int tested = 0;
	int mismatches;
	int ret;

	metrics_bytes = g_metrics_json;
	metrics_len = g_metrics_json_len;
	if (metrics_len && metrics_bytes[metrics_len - 1] == '\0') {
		metrics_len -= 1;
	}

	printk("Edgeproof Fit: main\n");
	LOG_INF("%s  %s  %s", APP_NAME, APP_DEVICE, APP_RTOS);

#if STATUS_LED_AVAILABLE
	status_led_init();
#endif

	memset(&snap, 0, sizeof(snap));
	snap.pred_class = -1;
	snap.true_class = -1;
	snap.windows_total = (uint32_t)replay_count;

	ret = infer_init();
	if (ret) {
		LOG_ERR("infer_init failed: %d", ret);
	} else {
		mismatches = infer_self_test(&tested);
		snap.self_test_ran = true;
		snap.self_test_tested = tested;
		snap.self_test_mismatches = mismatches;
		LOG_INF("self-test  %d goldens  mismatches=%d", tested, mismatches);
		printk("Edgeproof Fit: self-test  %d goldens  mismatches=%d\n",
		       tested, mismatches);
	}

	net_mgmt_init_event_callback(&ipv4_cb, ipv4_handler, NET_EVENT_IPV4_ADDR_ADD);
	net_mgmt_add_event_callback(&ipv4_cb);

#if defined(CONFIG_NET_CONFIG_SETTINGS)
	ret = net_config_init_app(NULL, "Initializing network");
	if (ret) {
		LOG_WRN("net_config_init_app returned %d (continuing)", ret);
	}
#endif
#if defined(CONFIG_NET_DHCPV4)
	net_if_foreach(start_dhcpv4, NULL);
#endif

	ret = http_init();
	if (ret) {
		LOG_ERR("http_init failed: %d", ret);
	}
#if defined(CONFIG_ARCH_POSIX)
	/* Offloaded sockets have no iface event; the host loopback is how we are reached. */
	app_snapshot_set_ip("127.0.0.1");
#endif

	k_thread_create(&replay_thread, replay_stack, K_THREAD_STACK_SIZEOF(replay_stack),
			replay_thread_fn, NULL, NULL, NULL, 7, 0, K_NO_WAIT);
	LOG_INF("replaying %d windows at %d ms", replay_count, REPLAY_PERIOD_MS);

#if STATUS_LED_AVAILABLE
	{
		bool led_net = false;

		while (1) {
			k_msleep(100);
			bool up = net_is_up();

			if (up != led_net) {
				led_net = up;
				status_led_net(up);
				if (up) {
					LOG_INF("network up: LD1 (green) on");
				}
			}
		}
	}
#endif
	return 0;
}
