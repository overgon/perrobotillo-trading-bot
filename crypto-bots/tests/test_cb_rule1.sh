#!/usr/bin/env bash
# Test: CB Rule 1 no debe re-trigger con pérdidas viejas después de un reset.
# Escenario: 10 pérdidas viejas (3h) + 1 pérdida nueva (30min) -> debe seguir OK.
# Luego +3 pérdidas nuevas (4 desde el reset) -> debe pausar 24h.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
CB="$ROOT/crypto-bots/global-circuit-breaker.sh"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

mkdir -p "$TMP/ws/crypto-bots" "$TMP/ws/logs" "$TMP/home/.openclaw/workspace/crypto-bots"
HIST="$TMP/ws/crypto-bots/trade-history.json"
RESET="$TMP/ws/crypto-bots/cb-loss-reset-flag.json"
PAUSE="$TMP/ws/crypto-bots/global-pause-flag.json"

write_history() {
    local mode="$1"
    python3 - "$HIST" "$RESET" "$mode" <<'PY'
import json, sys
from datetime import datetime, timedelta, timezone

hist_path, reset_path, mode = sys.argv[1], sys.argv[2], sys.argv[3]
now = datetime.now(timezone.utc)

def ts(**kw):
    return (now - timedelta(**kw)).isoformat().replace('+00:00', 'Z')

trades = [
    {"timestamp": ts(hours=3, minutes=i), "pnlUSDT": -0.35}
    for i in range(10)
]

if mode == "ok":
    # 1 pérdida nueva después del reset (2h)
    trades.append({"timestamp": ts(minutes=30), "pnlUSDT": -0.35})
elif mode == "trigger":
    # 4 pérdidas nuevas después del reset
    trades += [
        {"timestamp": ts(minutes=30), "pnlUSDT": -0.35},
        {"timestamp": ts(minutes=20), "pnlUSDT": -0.35},
        {"timestamp": ts(minutes=10), "pnlUSDT": -0.35},
        {"timestamp": ts(minutes=1), "pnlUSDT": -0.35},
    ]

with open(hist_path, 'w') as f:
    json.dump({"trades": trades}, f)

with open(reset_path, 'w') as f:
    json.dump({"loss_window_reset": int((now - timedelta(hours=2)).timestamp()), "source": "test"}, f)
PY
}

run_cb() {
    WORKSPACE="$TMP/ws" HOME="$TMP/home" "$CB"
}

# --- Caso 1: pérdidas viejas no deben re-trigger Rule 1 ---
write_history ok
rm -f "$PAUSE"
set +e
OUT1="$(run_cb 2>&1)"
RC1=$?
set -e
echo "Caso 1 (1 old + 1 new): rc=$RC1 out=$OUT1"
[ "$RC1" -eq 0 ] || { echo "FAIL: se esperaba OK_TO_TRADE"; exit 1; }
[ ! -f "$PAUSE" ] || { echo "FAIL: no se debería haber escrito pause"; exit 1; }

# --- Caso 2: 4 nuevas desde el reset sí deben pausar ---
write_history trigger
rm -f "$PAUSE"
set +e
OUT2="$(run_cb 2>&1)"
RC2=$?
set -e
echo "Caso 2 (4 new): rc=$RC2 out=$OUT2"
[ "$RC2" -eq 1 ] || { echo "FAIL: se esperaba GLOBAL_PAUSE_24H"; exit 1; }
grep -q 'GLOBAL_PAUSE_24H' <<<"$OUT2" || { echo "FAIL: salida inesperada"; exit 1; }

jq -e '.losses_24h == 4 and .losses_24h_full == 14' "$PAUSE" >/dev/null || {
    echo "FAIL: conteos inesperados en pause flag:"
    cat "$PAUSE"
    exit 1
}

echo "PASS: CB Rule 1 usa la ventana post-reset y no re-trigger con pérdidas viejas"