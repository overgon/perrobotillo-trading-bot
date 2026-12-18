#!/usr/bin/env bash
# Test: CB Rule 1/3 con filtro monetario.
# - 4 losses pequeñas (< $25) NO pausan.
# - 4 losses grandes (>= $25) pausan 24h (Rule 1 monetario).
# - 6 losses pequeñas pausan 24h (límite duro de Rule 1).
# - 2 losses grandes en 1h pausan 4h (Rule 3 monetario).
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

# 10 pérdidas viejas (3h) fuera de la ventana post-reset de 2h.
trades = [
    {"timestamp": ts(hours=3, minutes=i), "pnlUSDT": -0.35}
    for i in range(10)
]

if mode == "ok":
    # 1 pérdida nueva después del reset (2h)
    trades.append({"timestamp": ts(minutes=30), "pnlUSDT": -0.35})
elif mode == "small":
    # 4 nuevas pequeñas en 30 min: Rule 1 no (total < $25), Rule 3 no.
    for m in (30, 20, 10, 1):
        trades.append({"timestamp": ts(minutes=m), "pnlUSDT": -0.35})
elif mode == "large":
    # 4 nuevas grandes: Rule 1 monetario (-$40 en 24h).
    for m in (30, 20, 10, 1):
        trades.append({"timestamp": ts(minutes=m), "pnlUSDT": -10.0})
elif mode == "hard":
    # 6 nuevas pequeñas: Rule 1 hard count (6+).
    for m in (30, 20, 15, 10, 5, 1):
        trades.append({"timestamp": ts(minutes=m), "pnlUSDT": -0.35})
elif mode == "hourly":
    # 2 nuevas grandes en 1h: Rule 3 monetario (-$30/1h); Rule 1 no (2).
    for m in (30, 20):
        trades.append({"timestamp": ts(minutes=m), "pnlUSDT": -15.0})
else:
    raise SystemExit(f"mode desconocido: {mode}")

with open(hist_path, 'w') as f:
    json.dump({"trades": trades}, f)

with open(reset_path, 'w') as f:
    json.dump({"loss_window_reset": int((now - timedelta(hours=2)).timestamp()), "source": "test"}, f)
PY
}

run_cb() {
    WORKSPACE="$TMP/ws" HOME="$TMP/home" "$CB"
}

# --- Caso 1: pérdidas viejas no re-trigger + 1 nueva OK ---
write_history ok
rm -f "$PAUSE"
set +e
OUT1="$(run_cb 2>&1)"
RC1=$?
set -e
echo "Caso 1 (1 old + 1 new): rc=$RC1 out=$OUT1"
[ "$RC1" -eq 0 ] || { echo "FAIL: se esperaba OK_TO_TRADE"; exit 1; }
[ ! -f "$PAUSE" ] || { echo "FAIL: no se debería haber escrito pause"; exit 1; }

# --- Caso 2: 4 nuevas pequeñas NO deben pausar ---
write_history small
rm -f "$PAUSE"
set +e
OUT2="$(run_cb 2>&1)"
RC2=$?
set -e
echo "Caso 2 (4 new small): rc=$RC2 out=$OUT2"
[ "$RC2" -eq 0 ] || { echo "FAIL: se esperaba OK_TO_TRADE con 4 losses pequeñas"; exit 1; }
[ ! -f "$PAUSE" ] || { echo "FAIL: no se debería haber escrito pause con pérdidas < $25"; exit 1; }

# --- Caso 3: 4 nuevas grandes SÍ deben pausar 24h (Rule 1 monetario) ---
write_history large
rm -f "$PAUSE"
set +e
OUT3="$(run_cb 2>&1)"
RC3=$?
set -e
echo "Caso 3 (4 new large): rc=$RC3 out=$OUT3"
[ "$RC3" -eq 1 ] || { echo "FAIL: se esperaba GLOBAL_PAUSE_24H"; exit 1; }
grep -q 'GLOBAL_PAUSE_24H' <<<"$OUT3" || { echo "FAIL: salida inesperada"; exit 1; }

jq -e '.losses_24h == 4 and .losses_24h_full == 14 and .trigger_reason == "4+ losses y -25+"' "$PAUSE" >/dev/null || {
    echo "FAIL: conteos/reason inesperados en pause flag:"
    cat "$PAUSE"
    exit 1
}

# --- Caso 4: 6 nuevas pequeñas pausan 24h (límite duro) ---
write_history hard
rm -f "$PAUSE"
set +e
OUT4="$(run_cb 2>&1)"
RC4=$?
set -e
echo "Caso 4 (6 new small): rc=$RC4 out=$OUT4"
[ "$RC4" -eq 1 ] || { echo "FAIL: se esperaba GLOBAL_PAUSE_24H por hard count"; exit 1; }
grep -q 'GLOBAL_PAUSE_24H' <<<"$OUT4" || { echo "FAIL: salida inesperada"; exit 1; }

jq -e '.losses_24h == 6 and .losses_24h_full == 16 and .trigger_reason == "6+ losses"' "$PAUSE" >/dev/null || {
    echo "FAIL: conteos/reason inesperados en pause flag:"
    cat "$PAUSE"
    exit 1
}

# --- Caso 5: 2 grandes en 1h pausan 4h (Rule 3 monetario) ---
write_history hourly
rm -f "$PAUSE"
set +e
OUT5="$(run_cb 2>&1)"
RC5=$?
set -e
echo "Caso 5 (2 large/1h): rc=$RC5 out=$OUT5"
[ "$RC5" -eq 1 ] || { echo "FAIL: se esperaba GLOBAL_PAUSE_4H"; exit 1; }
grep -q 'GLOBAL_PAUSE_4H' <<<"$OUT5" || { echo "FAIL: salida inesperada"; exit 1; }

jq -e '.losses_1h == 2 and .total_loss_1h <= -25 and .triggered_by == "hourly_losses"' "$PAUSE" >/dev/null || {
    echo "FAIL: conteos inesperados en pause flag Rule 3:"
    cat "$PAUSE"
    exit 1
}

echo "PASS: CB Rule 1/3 usan ventana post-reset y filtro monetario (< USD 25 no pausa; >= USD 25 o 6+ pausa)"