#!/usr/bin/env bash
# Pruebas de las guardas de decisión de modo.
# Uso: bash crypto-bots/tests/test_mode_guards.sh
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../lib/mode-guards.sh
source "${HERE}/../lib/mode-guards.sh"

FAIL=0

expect() {
    local current="$1" candidate="$2" expected="$3" label="$4"
    local actual
    if mode_allowed_for_override "$current" "$candidate"; then
        actual="allow"
    else
        actual="block"
    fi

    if [ "$actual" = "$expected" ]; then
        echo "PASS: ${current} -> ${candidate} (${actual}) — ${label}"
    else
        echo "FAIL: ${current} -> ${candidate} (esperado ${expected}, obtuve ${actual}) — ${label}"
        FAIL=1
    fi
}

# Caso reportado: mercado bajista no debe aceptar LATERAL_BULL.
expect BEAR LATERAL_BULL block "bug original: LATERAL_BULL sobre BEAR"
expect VOLATILE_BEAR LATERAL_BULL block "bug original: LATERAL_BULL sobre VOLATILE_BEAR"

# Ningún modo alcista desde bajista.
expect BEAR BULL block "BEAR no escala a BULL"
expect BEAR LATERAL block "BEAR no escala a LATERAL (más agresivo)"
expect BEAR VOLATILE_BULL block "BEAR no escala a VOLATILE_BULL"
expect VOLATILE_BEAR BULL block "VOLATILE_BEAR no escala a BULL"
expect UNKNOWN BULL block "UNKNOWN no permite override alcista"

# Mantener el mismo riesgo sí se permite.
expect BEAR BEAR allow "BEAR se mantiene"
expect VOLATILE_BEAR VOLATILE_BEAR allow "VOLATILE_BEAR se mantiene"
expect BEAR VOLATILE_BEAR allow "BEAR a VOLATILE_BEAR (mismo perfil defensivo)"

# De-escalada y escalar desde neutro/alcista.
expect BULL BEAR allow "de-escalada BULL -> BEAR"
expect LATERAL BULL allow "LATERAL -> BULL con ML"
expect BULL LATERAL allow "BULL -> LATERAL"
expect LATERAL BEAR allow "LATERAL -> BEAR"

# LATERAL_BULL no es un modo de override en ningún caso.
expect LATERAL LATERAL_BULL block "LATERAL_BULL fuera de allowlist"
expect BULL LATERAL_BULL block "LATERAL_BULL fuera de allowlist"

if [ "$FAIL" -ne 0 ]; then
    echo ""
    echo "❌ Pruebas fallidas"
    exit 1
fi

echo ""
echo "✅ Todas las pruebas de guardas pasaron"