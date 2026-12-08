#!/usr/bin/env bash
# Build (if needed) and exercise the native_sim image: boot banner, self-test, HTTP.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BUILD="${BUILD_DIR:-${ROOT}/build-native}"
EXE="${BUILD}/zephyr/zephyr.exe"
PORT="${HTTP_PORT:-18080}"
LOG="${BUILD}/native_sim.log"

if [[ ! -x "${EXE}" ]]; then
  echo "native_sim image not found at ${EXE}" >&2
  echo "Build it with: west build -b native_sim/native/64 ${ROOT} -d ${BUILD}" >&2
  exit 1
fi

mkdir -p "${BUILD}"
rm -f "${LOG}"
"${EXE}" >"${LOG}" 2>&1 &
pid=$!
cleanup() { kill "${pid}" 2>/dev/null || true; wait "${pid}" 2>/dev/null || true; }
trap cleanup EXIT

ok=0
for i in $(seq 1 50); do
  if curl -sf -o /tmp/ef-native-index.html "http://127.0.0.1:${PORT}/"; then
    ok=1
    break
  fi
  sleep 0.2
done
if [[ "${ok}" != 1 ]]; then
  echo "HTTP did not come up on 127.0.0.1:${PORT}" >&2
  sed -n '1,80p' "${LOG}" >&2
  exit 1
fi

python3 - << PY
import gzip, json, urllib.request

base = "http://127.0.0.1:${PORT}"

def get(path):
    with urllib.request.urlopen(base + path, timeout=5) as r:
        data = r.read()
        enc = r.headers.get("Content-Encoding", "")
        if enc == "gzip":
            data = gzip.decompress(data)
        return r.status, data

code, data = get("/api/health")
assert code == 200 and json.loads(data).get("ok") is True, data
code, data = get("/api/status")
st = json.loads(data)
print("status", st)
assert st.get("self_test_ok") is True
assert st.get("self_test_tested") == 8 and st.get("self_test_mismatches") == 0
code, data = get("/api/metrics")
assert code == 200 and b"firmware" in data
code, data = get("/api/window")
w = json.loads(data)
print("window", w.get("pred_class"), w.get("true_class"), "status", w.get("infer_status"))
assert w.get("infer_status") == 0
code, data = get("/")
assert code == 200 and b"Edgeproof Fit" in data
print("native_sim HTTP checks passed")
PY

# "early boot" is a PRE_KERNEL_2 printk aimed at USART3; native_sim stdout
# is not hooked up that early, so only require it when it is present.
if ! grep -q "Edgeproof Fit: early boot" "${LOG}"; then
  echo "note: PRE_KERNEL_2 early-boot printk not visible on native_sim stdout (expected)"
fi
for needle in "Edgeproof Fit: main" "self-test" "HTTP server on port"; do
  if ! grep -q "${needle}" "${LOG}"; then
    echo "missing log line: ${needle}" >&2
    sed -n '1,80p' "${LOG}" >&2
    exit 1
  fi
done
echo "native_sim checks passed"
sed -n '1,40p' "${LOG}"
