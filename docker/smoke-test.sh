#!/bin/bash
# Build-time smoke test: the last Dockerfile step. A failure fails the build, so
# Coolify keeps the running container instead of replacing it with a broken one.
#
# Covers what the image owns: the CLIs, Hermes itself, audio decoding, and a
# gateway that boots and answers /health on an empty home. It cannot see the
# data volume, so plugins, logins and MetaMCP still need checking after a deploy.
#
# Runs as the hermes user with no secrets. Run it by hand with:
#   docker run --rm --user hermes --entrypoint /opt/hermes/docker/smoke-test.sh <image>
set -u

work=$(mktemp -d)
export HOME="$work/home" HERMES_HOME="$work/data"
mkdir -p "$HOME" "$HERMES_HOME"
# A CLI that is missing or shadowed must fail here, not download itself via npx.
export npm_config_offline=true
gateway_pid=
cleanup() {
    if [ -n "$gateway_pid" ]; then
        kill "$gateway_pid" 2>/dev/null
        for _ in $(seq 1 15); do kill -0 "$gateway_pid" 2>/dev/null || break; sleep 1; done
        kill -9 "$gateway_pid" 2>/dev/null
    fi
    rm -rf "$work" 2>/dev/null || { sleep 2; rm -rf "$work"; }
}
trap cleanup EXIT

failures=0
check() {
    local name=$1 out rc
    shift
    out=$(timeout 120 "$@" 2>&1 </dev/null)
    rc=$?
    if [ "$rc" -eq 0 ]; then
        echo "  PASS $name: $(printf '%s\n' "$out" | grep -m1 .)"
    else
        echo "  FAIL $name (exit $rc)"
        printf '%s\n' "$out" | tail -20 | sed 's/^/       /'
        failures=$((failures + 1))
    fi
}

echo "== CLIs"
# Catches CLIs whose skipped postinstall left them without a real binary.
check claude claude --version
check ntn ntn --version
check upstash upstash --version
check vercel vercel --version
check posthog-cli posthog-cli --version
check supabase supabase --version
check uv uv --version
check rtk rtk --version

echo "== Hermes"
check hermes hermes --version
check "pm doctor" hermes pm doctor

echo "== Audio"
# Decodes a real file: an incompatible PyAV imports cleanly and only fails here.
check "faster-whisper decode" /opt/hermes/.venv/bin/python -c '
import sys, wave
from faster_whisper.audio import decode_audio
path = sys.argv[1]
with wave.open(path, "wb") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
    w.writeframes(b"\0\0" * 16000)
n = len(decode_audio(path))
assert n == 16000, n
print("decoded", n, "samples")
' "$work/silence.wav"

echo "== Gateway"
log="$work/gateway.log"
API_SERVER_ENABLED=true API_SERVER_HOST=127.0.0.1 API_SERVER_PORT=18642 \
    API_SERVER_KEY=build-smoke-test-not-a-secret-0123456789 \
    hermes gateway run >"$log" 2>&1 </dev/null &
gateway_pid=$!
health=
for _ in $(seq 1 90); do
    health=$(curl -fsS -m 5 http://127.0.0.1:18642/health 2>/dev/null) && break
    kill -0 "$gateway_pid" 2>/dev/null || break
    sleep 2
done
if [ -n "$health" ]; then
    echo "  PASS gateway /health: $health"
else
    echo "  FAIL gateway never answered /health"
    tail -40 "$log" | sed 's/^/       /'
    failures=$((failures + 1))
fi

if [ "$failures" -ne 0 ]; then
    echo "smoke test: $failures check(s) failed"
    exit 1
fi
echo "smoke test: all checks passed"
