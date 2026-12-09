#!/bin/bash
# ════════════════════════════════════════════════════════
# 🧠 ML Market Validator - Validación ML para Auto-Adjust
# ════════════════════════════════════════════════════════
# Ejecuta dentro de auto-adjust-strategy.sh y solo reporta la validación.
# No escribe configuración: el override final lo decide auto-adjust con guardas.
# Uso: ./ml-market-validator.sh
# ════════════════════════════════════════════════════════

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORKSPACE="${SCRIPT_DIR}/.."
ML_DIR="${WORKSPACE}/ml"
ML_PREDICTIONS="${ML_DIR}/market-predictions.json"
AUTO_CONFIG="${SCRIPT_DIR}/market-mode.conf"

# El clasificador necesita pandas/sklearn. El python3 del sistema no los tiene,
# así que se usa el venv de Jesse cuando existe; ML_PYTHON permite forzarlo.
ML_PYTHON="${ML_PYTHON:-}"
if [ -z "$ML_PYTHON" ]; then
    if [ -x "${WORKSPACE}/venv-jesse/bin/python3" ]; then
        ML_PYTHON="${WORKSPACE}/venv-jesse/bin/python3"
    else
        ML_PYTHON="python3"
    fi
fi

echo "╔═══════════════════════════════════════════════════════╗"
echo "║  🧠 ML MARKET VALIDATOR                               ║"
echo "╚═══════════════════════════════════════════════════════╝"
echo ""

# ════════════════════════════════════════════════════════
# PASO 1: EJECUTAR PREDICCIÓN ML
# ════════════════════════════════════════════════════════

echo "⏳ Paso 1/3: Ejecutando ML classifier..."

# Primero predecir, luego validar
"${ML_PYTHON}" "${ML_DIR}/market-classifier.py" --predict
"${ML_PYTHON}" "${ML_DIR}/market-classifier.py" --validate

if [ ! -f "$ML_PREDICTIONS" ]; then
    echo "❌ Error: ML no generó predicciones"
    exit 1
fi

# ════════════════════════════════════════════════════════
# PASO 2: LEER RESULTADOS
# ════════════════════════════════════════════════════════

echo ""
echo "⏳ Paso 2/3: Analizando resultados..."

# Extraer datos de ML
ML_MODE=$(python3 -c "import json; d=json.load(open('$ML_PREDICTIONS')); print(d.get('recommended_mode', 'UNKNOWN'))")
ML_DISCREPANCY=$(python3 -c "import json; d=json.load(open('$ML_PREDICTIONS')); print('true' if d.get('discrepancy', False) else 'false')")
ML_REASON=$(python3 -c "import json; d=json.load(open('$ML_PREDICTIONS')); print(d.get('reason', ''))")

# Extraer BTC confidence
BTC_CONF=$(python3 -c "import json; d=json.load(open('$ML_PREDICTIONS')); print(f\"{d['predictions'].get('BTC', {}).get('confidence', 0)*100:.0f}%\")")

# Leer Auto-Adjust
if [ -f "$AUTO_CONFIG" ]; then
    AUTO_MODE=$(grep "^MARKET_MODE=" "$AUTO_CONFIG" | cut -d'=' -f2 | tr -d '"')
else
    AUTO_MODE="UNKNOWN"
fi

echo "   Auto-Adjust: $AUTO_MODE"
echo "   ML (BTC) Recommended: $ML_MODE"
echo "   BTC Confidence: $BTC_CONF"
echo "   Discrepancy: $ML_DISCREPANCY"
[ -n "$ML_REASON" ] && echo "   Reason: $ML_REASON"

# ════════════════════════════════════════════════════════
# PASO 3: REPORTAR (no escribir configuración)
# ════════════════════════════════════════════════════════
# auto-adjust-strategy.sh es el único que aplica el override final.
# Este validator solo calcula/reporta la validación para no tener dos escritores
# de dynamic-config.env (causa de configs y JSON divergentes).

echo ""
echo "⏳ Paso 3/3: Reportando validación (no aplica config)..."
if [ "$ML_DISCREPANCY" = "true" ]; then
    BTC_CONF_NUM=$(python3 -c "import json; d=json.load(open('$ML_PREDICTIONS')); print(int(d['predictions'].get('BTC', {}).get('confidence', 0)*100))")
    if [ "$BTC_CONF_NUM" -gt 80 ]; then
        echo "   ⚠️ DISCREPANCIA: ML tiene >80% confianza"
    else
        echo "   ⚠️ DISCREPANCIA: ML tiene <80% confianza"
    fi
    echo "   El override final lo decide auto-adjust-strategy.sh con guardas de modo."
else
    echo "✅ ACUERDO: ML y Auto-Adjust coinciden en $ML_MODE"
fi
echo "   Sin cambios en dynamic-config.env desde este script."

echo ""
echo "╔═══════════════════════════════════════════════════════╗"
echo "║  ✅ ML VALIDATION COMPLETED                           ║"
echo "╚═══════════════════════════════════════════════════════╝"
echo ""

exit 0
