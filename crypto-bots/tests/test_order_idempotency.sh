#!/usr/bin/env bash
# Test de idempotencia: si el POST se pierde (502) pero el order se creó,
# el bot debe consultar por clientOrderId y NO reenviar.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SCRIPT="$ROOT/crypto-trade-moneda-v3-slots.sh"
TMP="$(mktemp -d)"
MOCK="$ROOT/crypto-bots/tests/mock_binance.py"

python3 "$MOCK" >/tmp/mock_binance.log 2>&1 &
MOCK_PID=$!
trap 'kill $MOCK_PID 2>/dev/null || true; rm -rf "$TMP"' EXIT

for _ in $(seq 1 50); do
    curl -s http://127.0.0.1:18080/stats >/dev/null 2>&1 && break
    sleep 0.1
done

START=$(grep -n '^query_order_by_client_id()' "$SCRIPT" | head -1 | cut -d: -f1)
MARKER=$(grep -n '^# .*EXECUTE LONG' "$SCRIPT" | head -1 | cut -d: -f1)
sed -n "${START},$((MARKER-1))p" "$SCRIPT" > $TMP/order_functions.sh

get_signature() { echo dummy; }
log() { echo "LOG: $*" >&2; }
export BINANCE="http://127.0.0.1:18080"
export BINANCE_API_KEY="dummy"
export BINANCE_API_SECRET="dummy"
SYMBOL="BTC"
# shellcheck disable=SC1091
source $TMP/order_functions.sh

cid="$(make_sell_client_id TP1 1 43546.58)"
out=$(place_sell_order_market BTC 0.001 "$cid" 2>$TMP/order_stderr.err)
rc=$?
echo "RC=$rc"
echo "OUT=$out"
echo "ERR=$(cat $TMP/order_stderr.err)"
echo "STATS=$(curl -s http://127.0.0.1:18080/stats)"

[ "$rc" -eq 0 ]
jq -e '.status == "FILLED" and .clientOrderId == "'"$cid"'"' <<<"$out" >/dev/null
posts=$(curl -s http://127.0.0.1:18080/stats | jq -r '.posts')
[ "$posts" = "1" ] || { echo "FAIL: se enviaron $posts POSTs (se esperaba 1)"; exit 1; }
echo "PASS: order idempotente (1 POST, se recuperó el fill por clientOrderId)"

# === Caso 2: la misma idempotencia para la compra ===
kill "$MOCK_PID" 2>/dev/null || true
wait "$MOCK_PID" 2>/dev/null || true
python3 "$MOCK" >/tmp/mock_binance.log 2>&1 &
MOCK_PID=$!
for _ in $(seq 1 50); do
    curl -s http://127.0.0.1:18080/stats >/dev/null 2>&1 && break
    sleep 0.1
done

buy_cid="BUYTEST$(date +%s%3N)"
buy_out=$(place_buy_order_market BTC 0.001 "$buy_cid" 2>$TMP/order_buy.err)
buy_rc=$?
echo "BUY_RC=$buy_rc"
echo "BUY_OUT=$buy_out"
echo "BUY_ERR=$(cat $TMP/order_buy.err)"

[ "$buy_rc" -eq 0 ]
jq -e '.status == "FILLED" and .clientOrderId == "'"$buy_cid"'"' <<<"$buy_out" >/dev/null
buy_posts=$(curl -s http://127.0.0.1:18080/stats | jq -r '.posts')
[ "$buy_posts" = "1" ] || { echo "FAIL: compra con $buy_posts POSTs (se esperaba 1)"; exit 1; }
echo "PASS: compra idempotente (1 POST, fill recuperado por clientOrderId)"