#!/usr/bin/env bash
# Test: check_daily_limit debe leer lossUSDT/loss_amount/loss (no solo '.loss').
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SCRIPT="$ROOT/crypto-trade-moneda-v3-slots.sh"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

mkdir -p "$TMP/ws/crypto-bots"
cat > "$TMP/ws/emergency-close-all.sh" <<'EOF'
#!/usr/bin/env bash
touch "${EMERGENCY_FLAG:?}"
EOF
chmod +x "$TMP/ws/emergency-close-all.sh"
touch "$TMP/ws/portfolio-snapshot.json"

export WORKSPACE="$TMP/ws"
export DAILY_PNL_FILE="$TMP/ws/crypto-bots/BTC-daily-pnl.json"
export SYMBOL="BTC"
export MAX_DAILY_LOSS_PERCENT="3"
export EMERGENCY_FLAG="$TMP/emergency.flag"

# Extraer por rangos de línea (los funciones contienen heredocs con '}'
# a columna 0, así que un corte por '^}$' trunca el JSON).
START_UPDATE=$(grep -n '^update_pnl_after_close()' "$SCRIPT" | head -1 | cut -d: -f1)
START_INIT=$(grep -n '^init_daily_pnl()' "$SCRIPT" | head -1 | cut -d: -f1)
START_CHECK=$(grep -n '^check_daily_limit()' "$SCRIPT" | head -1 | cut -d: -f1)
START_NEXT=$(grep -n '^query_order_by_client_id()' "$SCRIPT" | head -1 | cut -d: -f1)
sed -n "${START_UPDATE},$((START_INIT-1))p" "$SCRIPT" > /tmp/daily_functions.sh
sed -n "${START_INIT},$((START_CHECK-1))p" "$SCRIPT" >> /tmp/daily_functions.sh
sed -n "${START_CHECK},$((START_NEXT-1))p" "$SCRIPT" >> /tmp/daily_functions.sh

get_portfolio_value() { echo 1000; }
log() { echo "LOG: $*" >&2; }
notify() { echo "NOTIFY: $*" >&2; }
log_trade_to_history() { :; }
# shellcheck disable=SC1091
source /tmp/daily_functions.sh

write_pnl() {
    local loss_usdt="$1" loss_amount="$2" loss_legacy="$3"
    cat > "$DAILY_PNL_FILE" <<EOF
{"date":"$(date +%F)","trades":1,"wins":0,"losses":1,"profitUSDT":0,"lossUSDT":$loss_usdt,"loss_amount":$loss_amount,"loss":$loss_legacy,"netProfitUSDT":0}
EOF
    rm -f "$TMP/emergency.flag" "$TMP/ws/crypto-bots/.daily_limit_alert_sent" "$TMP/ws/crypto-bots/.emergency_close_sent"
}

run_limit() {
    set +e
    check_daily_limit >/tmp/daily_out.txt 2>&1
    local rc=$?
    set -e
    echo "rc=$rc"
    cat /tmp/daily_out.txt
}

wait_emergency() {
    for _ in $(seq 1 50); do
        [ -f "$TMP/emergency.flag" ] && return 0
        sleep 0.1
    done
    return 1
}

echo "=== Caso 1: loss_amount=40 (esquema antiguo, sin lossUSDT) ==="
write_pnl "0" "40" "0"
set +e
check_daily_limit >/dev/null 2>&1
RC1=$?
set -e
[ "$RC1" -eq 1 ] || { echo "FAIL: se esperaba bloqueo con loss_amount=40, rc=$RC1"; exit 1; }
wait_emergency || { echo "FAIL: no se ejecutó emergency close"; exit 1; }
[ -f "$TMP/ws/crypto-bots/.daily_limit_alert_sent" ] || { echo "FAIL: no se envió alerta"; exit 1; }
echo "PASS: loss_amount activa el límite y el emergency close"

echo "=== Caso 2: lossUSDT=-10 (por debajo del 3% de 1000) ==="
write_pnl "-10" "0" "0"
set +e
check_daily_limit >/dev/null 2>&1
RC2=$?
set -e
[ "$RC2" -eq 0 ] || { echo "FAIL: se bloqueó con pérdida pequeña, rc=$RC2"; exit 1; }
[ ! -f "$TMP/emergency.flag" ] || { echo "FAIL: emergency close innecesario"; exit 1; }
echo "PASS: pérdida pequeña no bloquea"

echo "=== Caso 3: lossUSDT=-40 (canónico negativo) ==="
write_pnl "-40" "0" "0"
set +e
check_daily_limit >/dev/null 2>&1
RC3=$?
set -e
[ "$RC3" -eq 1 ] || { echo "FAIL: se esperaba bloqueo con lossUSDT=-40, rc=$RC3"; exit 1; }
wait_emergency || { echo "FAIL: no se ejecutó emergency close"; exit 1; }
echo "PASS: lossUSDT negativo activa el límite"

echo "=== Caso 4: loss legacy=40 (sin lossUSDT/loss_amount) ==="
write_pnl "0" "0" "40"
set +e
check_daily_limit >/dev/null 2>&1
RC4=$?
set -e
[ "$RC4" -eq 1 ] || { echo "FAIL: se esperaba bloqueo con loss legacy=40, rc=$RC4"; exit 1; }
wait_emergency || { echo "FAIL: no se ejecutó emergency close"; exit 1; }
echo "PASS: compatibilidad con esquema antiguo .loss"

echo "ALL PASS: daily limit lee los tres esquemas y bloquea correctamente"