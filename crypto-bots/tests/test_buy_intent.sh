#!/usr/bin/env bash
# Test: el intent de compra por slot reutiliza clientOrderId/cantidad y se limpia.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SCRIPT="$ROOT/crypto-trade-moneda-v3-slots.sh"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/ws/crypto-bots"
export WORKSPACE="$TMP/ws"
export SYMBOL="BTC"

START_INTENT=$(grep -n '^get_or_create_buy_intent()' "$SCRIPT" | head -1 | cut -d: -f1)
START_CLEAR=$(grep -n '^clear_buy_intent()' "$SCRIPT" | head -1 | cut -d: -f1)
# Las funciones auxiliares no tienen heredocs: el corte por '^}$' es seguro.
extract_func() {
    local name="$1"
    awk -v fn="$name" '
        $0 ~ "^" fn "\\(\\) \\{" {p=1}
        p {print}
        p && /^}$/ {exit}
    ' "$SCRIPT"
}
{ extract_func get_or_create_buy_intent; extract_func clear_buy_intent; } > $TMP/buy_helpers.sh
# shellcheck disable=SC1091
source $TMP/buy_helpers.sh

read -r cid1 qty1 <<< "$(get_or_create_buy_intent 1 "0.001")"
read -r cid2 qty2 <<< "$(get_or_create_buy_intent 1 "0.001")"
echo "cid1=$cid1 qty1=$qty1"
echo "cid2=$cid2 qty2=$qty2"
[ -n "$cid1" ] && [ -n "$cid2" ]
[ "$cid1" = "$cid2" ] || { echo "FAIL: el clientOrderId cambió entre intentos"; exit 1; }
[ "$qty1" = "0.001" ] && [ "$qty2" = "0.001" ] || { echo "FAIL: la cantidad intencionada cambió"; exit 1; }
[ -f "$TMP/ws/crypto-bots/.buy-intent-BTC-S1.json" ] || { echo "FAIL: falta el archivo de intent"; exit 1; }

clear_buy_intent 1
[ ! -f "$TMP/ws/crypto-bots/.buy-intent-BTC-S1.json" ] || { echo "FAIL: el intent no se limpió"; exit 1; }

# Un slot distinto debe generar un clientOrderId distinto.
read -r cid3 qty3 <<< "$(get_or_create_buy_intent 2 "0.002")"
[ "$cid3" != "$cid1" ] || { echo "FAIL: slot 2 reutilizó la ID del slot 1"; exit 1; }
[ "$qty3" = "0.002" ] || { echo "FAIL: cantidad del slot 2 incorrecta"; exit 1; }

echo "PASS: buy intent estable por slot y limpiable"
