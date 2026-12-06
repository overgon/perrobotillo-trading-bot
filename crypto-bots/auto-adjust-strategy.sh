#!/bin/bash
# ════════════════════════════════════════════════════════
# 🧠 Auto-Adjust Strategy Engine
# ════════════════════════════════════════════════════════
# Aplica la configuración dinámica al bot de trading
# Uso: ./auto-adjust-strategy.sh
# ════════════════════════════════════════════════════════

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORKSPACE="${SCRIPT_DIR}/.."
CONFIG_FILE="${SCRIPT_DIR}/market-mode.conf"
BOT_SCRIPT="${SCRIPT_DIR}/crypto-trade-moneda-v3-slots.sh"
ML_VALIDATOR="${SCRIPT_DIR}/ml-market-validator.sh"
GLOBAL_PAUSE_FILE="${SCRIPT_DIR}/global-pause-flag.json"
STATE_DIR="${SCRIPT_DIR}/state"
mkdir -p "$STATE_DIR"

# Cooldown / hystérésis: el auto-adjust es dueño del state y del timestamp.
# El timestamp se actualiza solo cuando el modo aplicado cambia (no cada run),
# para que el cooldown de 12h sea real.
LAST_MODE_FILE="${STATE_DIR}/last-market-mode.txt"
LAST_MODE_TIME_FILE="${STATE_DIR}/last-market-mode.time"
COOLDOWN_MINUTES=720

FORCE_RUN="false"
if [ "${1:-}" = "--force" ]; then
    FORCE_RUN="true"
fi

LAST_APPLIED_MODE=""
LAST_APPLIED_TS=""
if [ -f "$LAST_MODE_FILE" ]; then
    LAST_APPLIED_MODE=$(cat "$LAST_MODE_FILE" 2>/dev/null || echo "")
fi
if [ -f "$LAST_MODE_TIME_FILE" ]; then
    LAST_APPLIED_TS=$(cat "$LAST_MODE_TIME_FILE" 2>/dev/null || echo "")
fi

# Guardas compartidas de decisión de modo. Si no existen, fallar cerrado:
# no permitir override ML hasta tener las guardas validadas.
if [ -f "${SCRIPT_DIR}/lib/mode-guards.sh" ]; then
    source "${SCRIPT_DIR}/lib/mode-guards.sh"
else
    mode_allowed_for_override() { return 1; }
fi

echo "╔═══════════════════════════════════════════════════════╗"
echo "║  🧠 AUTO-ADJUST STRATEGY ENGINE                       ║"
echo "╚═══════════════════════════════════════════════════════╝"
echo ""

# ════════════════════════════════════════════════════════
# PASO 0: CIRCUIT BREAKER GUARD
# ════════════════════════════════════════════════════════
CB_ALLOWED="true"
if [ -f "$GLOBAL_PAUSE_FILE" ]; then
    PAUSE_UNTIL=$(python3 -c "import json; print(json.load(open('$GLOBAL_PAUSE_FILE')).get('pause_until',''))" 2>/dev/null || echo "")
    if [ -n "$PAUSE_UNTIL" ]; then
        NOW=$(date '+%Y-%m-%d %H:%M:%S')
        if [[ "$NOW" < "$PAUSE_UNTIL" ]]; then
            CB_ALLOWED="false"
            echo "🛑 Circuit breaker activo hasta $PAUSE_UNTIL"
        else
            echo "✅ Circuit breaker expirado"
        fi
    fi
fi

# ════════════════════════════════════════════════════════
# PASO 1: EJECUTAR ANÁLISIS DE MERCADO
# ════════════════════════════════════════════════════════

echo "⏳ Paso 1/3: Analizando mercado..."
# --no-state/--no-alert: auto-adjust es dueño del state y de la notificación final.
if ! "${SCRIPT_DIR}/market-sentiment.sh" --no-state --no-alert; then
    echo "❌ Error: el analizador de mercado falló; se aborta sin cambios"
    exit 1
fi

if [ ! -f "$CONFIG_FILE" ]; then
    echo "❌ Error: No se generó el archivo de configuración"
    exit 1
fi

# Cargar configuración
source "$CONFIG_FILE"

AUTO_MODE="$MARKET_MODE"
AUTO_REASON="$MARKET_REASON"

echo ""
echo "✅ Mercado analizado: ${AUTO_MODE} (${AUTO_REASON})"
echo ""

# ════════════════════════════════════════════════════════
# PASO 1.5: COOLDOWN / HYSTERESIS
# ════════════════════════════════════════════════════════

FORCE_MODE="false"
if [ "$FORCE_RUN" = "true" ]; then
    echo "🔓 --force: se ignora el cooldown"
elif [ -n "$LAST_APPLIED_MODE" ] && [ -n "$LAST_APPLIED_TS" ]; then
    AGE_MIN=$(python3 -c "from datetime import datetime; fmt='%Y-%m-%d %H:%M:%S'; print(int((datetime.now()-datetime.strptime('$LAST_APPLIED_TS', fmt)).total_seconds()/60))" 2>/dev/null || echo "9999")
    if [ "$AUTO_MODE" = "$LAST_APPLIED_MODE" ]; then
        echo "🔁 Modo sin cambios: $AUTO_MODE"
    elif [ "$AGE_MIN" -lt "$COOLDOWN_MINUTES" ]; then
        echo "⏳ Cooldown activo: hace ${AGE_MIN} min desde el cambio a $LAST_APPLIED_MODE; se mantiene"
        AUTO_MODE="$LAST_APPLIED_MODE"
        AUTO_REASON="Cooldown: se mantiene $LAST_APPLIED_MODE"
        FORCE_MODE="true"
    else
        echo "✅ Cooldown expirado, se permite cambio"
    fi
else
    echo "ℹ️ Sin estado de modo previo; aplicando el detectado"
fi

MARKET_MODE="$AUTO_MODE"
MARKET_REASON="$AUTO_REASON"

# ════════════════════════════════════════════════════════
# PASO 2: ACTUALIZAR CONFIGURACIÓN DEL BOT
# ════════════════════════════════════════════════════════

echo "⏳ Paso 2/3: Actualizando configuración del bot..."

# Reusar valores de Paso 1; NO volver a consultar F&G
FG_VALUE="${FG_VALUE:-N/A}"
FG_CLASS="${FG_CLASS:-N/A}"

# Si circuit breaker activo, forzar modo defensivo
if [ "$CB_ALLOWED" = "false" ]; then
    echo "🛑 CB activo: forzando modo defensivo"
    MARKET_MODE="LATERAL"
    MARKET_REASON="Circuit breaker activo"
    TP1=1.5
    TP2=3.0
    TP3=5.0
    SL=3.5
    POSITION_SIZE=10
    TRAILING_STOP="false"
fi

# Sanity check de parámetros por modo
case "$MARKET_MODE" in
    BULL)
        if [ "$(echo "$POSITION_SIZE > 25" | bc -l 2>/dev/null || echo 0)" = "1" ]; then POSITION_SIZE=25; fi
        if [ "$(echo "$SL > 10" | bc -l 2>/dev/null || echo 0)" = "1" ]; then SL=10; fi
        ;;
    BEAR)
        if [ "$(echo "$POSITION_SIZE > 15" | bc -l 2>/dev/null || echo 0)" = "1" ]; then POSITION_SIZE=15; fi
        if [ "$(echo "$SL > 5" | bc -l 2>/dev/null || echo 0)" = "1" ]; then SL=5; fi
        ;;
    VOLATILE_BULL)
        [ "$POSITION_SIZE" -gt 20 ] && POSITION_SIZE=20
        if [ "$(echo "$SL > 10" | bc -l 2>/dev/null || echo 0)" = "1" ]; then SL=10; fi
        ;;
    VOLATILE_BEAR)
        if [ "$(echo "$POSITION_SIZE > 15" | bc -l 2>/dev/null || echo 0)" = "1" ]; then POSITION_SIZE=15; fi
        if [ "$(echo "$SL > 5" | bc -l 2>/dev/null || echo 0)" = "1" ]; then SL=5; fi
        ;;
    LATERAL|*)
        [ "$POSITION_SIZE" -gt 20 ] && POSITION_SIZE=20
        if [ "$(echo "$SL > 5" | bc -l 2>/dev/null || echo 0)" = "1" ]; then SL=5; fi
        ;;
esac

# Crear archivo de configuración dinámica
DYNAMIC_CONFIG="${SCRIPT_DIR}/dynamic-config.env"

cat > "$DYNAMIC_CONFIG" << EOF
# Dynamic Strategy Configuration
# Generated: $(date '+%Y-%m-%d %H:%M:%S')
# Market Mode: ${MARKET_MODE}

# Auto-Adjusted Parameters
export TP1=${TP1}
export TP2=${TP2}
export TP3=${TP3}
export STOP_LOSS=${SL}
export POSITION_SIZE=${POSITION_SIZE}
export TRAILING_STOP=${TRAILING_STOP}

# Scalping Mode (Lateral Market)
export SCALPING_ENABLED="true"
export SCALP_TARGET_PERCENT="1.0"
export SCALP_SL_PERCENT="2.5"

# Market Context
export MARKET_MODE="${MARKET_MODE}"
export MARKET_REASON="${MARKET_REASON}"
export BTC_PRICE="${BTC_PRICE}"
export RSI="${RSI}"
export FG_VALUE="${FG_VALUE}"
EOF

echo "✅ Configuración dinámica guardada: ${DYNAMIC_CONFIG}"
echo ""

# ════════════════════════════════════════════════════════
# PASO 3: VALIDACIÓN ML
# ════════════════════════════════════════════════════════

echo "⏳ Paso 3/3: Ejecutando ML validation..."

# FIX: Verificar edad de ML predictions antes de validar
ML_RESULT_FILE="${SCRIPT_DIR}/../ml/market-predictions.json"
MAX_AGE_MINUTES=120  # 2 horas máximo

if [ -f "$ML_RESULT_FILE" ]; then
    ML_AGE_MIN=$(python3 -c "
import json, datetime
d = json.load(open('$ML_RESULT_FILE'))
ts = datetime.datetime.fromisoformat(d['timestamp'])
age = (datetime.datetime.now() - ts).total_seconds() / 60
print(int(age))
" 2>/dev/null || echo "999")
    
    if [ "$ML_AGE_MIN" -gt "$MAX_AGE_MINUTES" ]; then
        echo "⚠️  ML predictions tienen ${ML_AGE_MIN} min (> ${MAX_AGE_MINUTES} min)"
        echo "   Actualizando predicciones primero..."
        "${SCRIPT_DIR}/update-ml-predictions.sh"
    else
        echo "✅ ML predictions frescas (${ML_AGE_MIN} min)"
    fi
fi

"${ML_VALIDATOR}"  # ML validator en crypto-bots/

# El validator ya no escribe dynamic-config.env; auto-adjust es el único escritor.
# No se re-lee aquí: la configuración sigue en memoria y se sincroniza al final
# con el modo final, la razón y los parámetros coherentes.

# ════════════════════════════════════════════════════════
# PASO 4: RESULTADO FINAL + OVERRIDE + NOTIFICACIÓN
# ════════════════════════════════════════════════════════

OVERRIDE=""
FINAL_MODE="$MARKET_MODE"
FINAL_REASON="$MARKET_REASON"
ML_CONFIDENCE="N/A"
ML_APPLIED="false"

if [ -f "$ML_RESULT_FILE" ]; then
    # ✅ Ensemble voting across ALL coins (no más BTC-only)
    ML_DATA=$(python3 -c "
import json, sys
with open('$ML_RESULT_FILE') as f:
    d = json.load(f)
predictions = d.get('predictions', {})
if not predictions:
    print('false|UNKNOWN|N/A|0|0.0|0.0')
    sys.exit(0)
mode_votes = {}
mode_confs = {}
for coin, pred in predictions.items():
    mode = pred.get('market_mode', pred.get('mode', pred.get('recommended_mode', 'UNKNOWN')))
    conf = pred.get('confidence', 0)
    mode_votes[mode] = mode_votes.get(mode, 0) + 1
    mode_confs.setdefault(mode, []).append(conf)
ensemble_mode = max(mode_votes.keys(), key=lambda m: (mode_votes[m], sum(mode_confs[m])/len(mode_confs[m])))
ensemble_conf = sum(mode_confs[ensemble_mode]) / len(mode_confs[ensemble_mode])
metrics = d.get('metrics', {})
f1_macro = metrics.get('f1_macro', d.get('model_accuracy', 0))
cv_mean = metrics.get('cv_mean', min(d.get('model_accuracy', 0), 0.95))
discrepancy = str(ensemble_mode != '$MARKET_MODE').lower()
print(f'{discrepancy}|{ensemble_mode}|{ensemble_conf*100:.0f}%|{int(ensemble_conf*100)}|{f1_macro}|{cv_mean}')
" 2>/dev/null || echo "false|UNKNOWN|N/A|0|0.0|0.0")
    [ -n "$ML_DATA" ] || ML_DATA="false|UNKNOWN|N/A|0|0.0|0.0"
    ML_DISCREPANCY=$(echo "$ML_DATA" | cut -d'|' -f1)
    ML_MODE=$(echo "$ML_DATA" | cut -d'|' -f2)
    ML_CONFIDENCE=$(echo "$ML_DATA" | cut -d'|' -f3)
    ML_CONF_NUM=$(echo "$ML_DATA" | cut -d'|' -f4)
    ML_F1_MACRO=$(echo "$ML_DATA" | cut -d'|' -f5)
    ML_CV_MEAN=$(echo "$ML_DATA" | cut -d'|' -f6)
    python3 -c "
import json
with open('$ML_RESULT_FILE') as f: d = json.load(f)
preds = d.get('predictions', {})
for coin, p in sorted(preds.items()):
    print(f'   {coin}: {p.get(\"market_mode\",\"?\")} ({p.get(\"confidence\",0)*100:.0f}%)')
" 2>/dev/null

    ML_GATE="false"
    if [ "$ML_DISCREPANCY" = "true" ] && [ "$ML_CONF_NUM" -gt 80 ] && [ "$(python3 -c "print($ML_F1_MACRO > 0.55)")" = "True" ] && [ "$(python3 -c "print($ML_CV_MEAN > 0.75)")" = "True" ]; then
        ML_GATE="true"
    fi

    # GUARDA DE RIESGO:
    # - Desde BEAR/VOLATILE_BEAR, el ML solo puede mantener BEAR/VOLATILE_BEAR.
    #   Nunca escalar a LATERAL/BULL/LATERAL_BULL/VOLATILE_BULL.
    # - LATERAL_BULL no es un modo permitido como override (allowlist).
    # El antiguo grep evaluaba $MARKET_MODE (el modo auto), no $ML_MODE, por eso
    # permitía LATERAL_BULL cuando el auto era VOLATILE_BEAR.
    if [ "$ML_GATE" = "true" ] && [ "$CB_ALLOWED" = "true" ] && mode_allowed_for_override "$MARKET_MODE" "$ML_MODE"; then
        FINAL_MODE="$ML_MODE"
        ML_APPLIED="true"
        OVERRIDE="✅ ML override aplicado"
        echo "🔁 Override ML aprobado (conf=$ML_CONFIDENCE, f1_macro=$ML_F1_MACRO, cv_mean=$ML_CV_MEAN)"
        if [ -f "$DYNAMIC_CONFIG" ]; then
            # Parámetros coherentes con el modo final (no solo el modo).
            case "$FINAL_MODE" in
                BULL)          MPL_TP1=3.0; MPL_TP2=6.0;  MPL_TP3=10.0; MPL_SL=4.0; MPL_POS=25; MPL_TRAIL=false ;;
                BEAR)          MPL_TP1=1.8; MPL_TP2=3.5;  MPL_TP3=5.5;  MPL_SL=2.5; MPL_POS=10; MPL_TRAIL=false ;;
                LATERAL_BULL)  MPL_TP1=3.0; MPL_TP2=6.0;  MPL_TP3=9.0;  MPL_SL=3.5; MPL_POS=20; MPL_TRAIL=false ;;
                VOLATILE_BULL) MPL_TP1=3.5; MPL_TP2=7.0;  MPL_TP3=12.0; MPL_SL=5.0; MPL_POS=15; MPL_TRAIL=true  ;;
                VOLATILE_BEAR) MPL_TP1=1.8; MPL_TP2=3.5;  MPL_TP3=5.5;  MPL_SL=2.5; MPL_POS=10; MPL_TRAIL=false ;;
                *)             MPL_TP1=1.5; MPL_TP2=3.0;  MPL_TP3=5.0;  MPL_SL=3.5; MPL_POS=10; MPL_TRAIL=false ;;
            esac
            sed -i -E "s/^export TP1=.*/export TP1=${MPL_TP1}/; s/^export TP2=.*/export TP2=${MPL_TP2}/; s/^export TP3=.*/export TP3=${MPL_TP3}/; s/^export STOP_LOSS=.*/export STOP_LOSS=${MPL_SL}/; s/^export POSITION_SIZE=.*/export POSITION_SIZE=${MPL_POS}/; s/^export TRAILING_STOP=.*/export TRAILING_STOP=${MPL_TRAIL}/" "$DYNAMIC_CONFIG"
            TP1=$MPL_TP1; TP2=$MPL_TP2; TP3=$MPL_TP3; SL=$MPL_SL; POSITION_SIZE=$MPL_POS
            FINAL_REASON="ML override: $ML_MODE desde $AUTO_MODE (conf $ML_CONFIDENCE)"
        fi
    else
        if [ "$ML_GATE" = "true" ]; then
            OVERRIDE="⛔ Override ML descartado: $ML_MODE no permitido desde $MARKET_MODE"
            echo "⛔ $OVERRIDE (conf=$ML_CONFIDENCE, f1_macro=$ML_F1_MACRO, cv_mean=$ML_CV_MEAN)"
        elif [ "$ML_DISCREPANCY" = "true" ]; then
            OVERRIDE="⚠️ Override ML descartado (métricas insuficientes)"
        else
            OVERRIDE="✅ ML de acuerdo"
        fi
        FINAL_REASON="$MARKET_REASON"
    fi
else
    OVERRIDE="⚠️ ML no disponible"
    FINAL_REASON="$MARKET_REASON"
fi

# Alinear market-mode.conf y dynamic-config.env con el modo final, la razón
# y los parámetros coherentes. No basta cambiar MARKET_MODE: si los TP/SL
# quedan del modo anterior, el bot opera con una config inconsistente.
# La razón puede contener "/" o "&" (p. ej. "EMA20/EMA50"), así que se
# escapa antes de usarla en sed; si no, sed falla y no se escribe la config.
ESC_REASON=$(printf '%s' "$FINAL_REASON" | sed -e 's/[\/&\\]/\\&/g')

if [ -f "$CONFIG_FILE" ]; then
    case "$FINAL_MODE" in
        BULL)          F_TP1=3.0; F_TP2=6.0;  F_TP3=10.0; F_SL=4.0; F_POS=25; F_TRAIL=false ;;
        BEAR)          F_TP1=1.8; F_TP2=3.5;  F_TP3=5.5;  F_SL=2.5; F_POS=10; F_TRAIL=false ;;
        LATERAL_BULL)  F_TP1=3.0; F_TP2=6.0;  F_TP3=9.0;  F_SL=3.5; F_POS=20; F_TRAIL=false ;;
        VOLATILE_BULL) F_TP1=3.5; F_TP2=7.0;  F_TP3=12.0; F_SL=5.0; F_POS=15; F_TRAIL=true  ;;
        VOLATILE_BEAR) F_TP1=1.8; F_TP2=3.5;  F_TP3=5.5;  F_SL=2.5; F_POS=10; F_TRAIL=false ;;
        *)             F_TP1=1.5; F_TP2=3.0;  F_TP3=5.0;  F_SL=3.5; F_POS=10; F_TRAIL=false ;;
    esac
    sed -i -E "s/^MARKET_MODE=.*/MARKET_MODE=\"$FINAL_MODE\"/; s/^MARKET_REASON=.*/MARKET_REASON=\"$ESC_REASON\"/; s/^TP1=.*/TP1=$F_TP1/; s/^TP2=.*/TP2=$F_TP2/; s/^TP3=.*/TP3=$F_TP3/; s/^SL=.*/SL=$F_SL/; s/^POSITION_SIZE=.*/POSITION_SIZE=$F_POS/; s/^TRAILING_STOP=.*/TRAILING_STOP=$F_TRAIL/" "$CONFIG_FILE"
fi

# La misma coherencia en dynamic-config.env (fuente del bot). Se actualizan
# las claves y se reemplazan las notas ML anteriores para no dejar trazas viejas.
if [ -f "$DYNAMIC_CONFIG" ]; then
    sed -i -E "s/^export MARKET_MODE=.*/export MARKET_MODE=\"$FINAL_MODE\"/; s/^export MARKET_REASON=.*/export MARKET_REASON=\"$ESC_REASON\"/; s/^export TP1=.*/export TP1=$F_TP1/; s/^export TP2=.*/export TP2=$F_TP2/; s/^export TP3=.*/export TP3=$F_TP3/; s/^export STOP_LOSS=.*/export STOP_LOSS=$F_SL/; s/^export POSITION_SIZE=.*/export POSITION_SIZE=$F_POS/; s/^export TRAILING_STOP=.*/export TRAILING_STOP=$F_TRAIL/" "$DYNAMIC_CONFIG"
    sed -i -E '/^# ML (Override|Confidence|Gate):/d' "$DYNAMIC_CONFIG"
    # Reemplazar el header (no borrarlo).
    sed -i -E "s/^# Market Mode:.*/# Market Mode: $FINAL_MODE/" "$DYNAMIC_CONFIG"
    echo "" >> "$DYNAMIC_CONFIG"
    if [ "$ML_APPLIED" = "true" ]; then
        echo "# ML Override: $ML_MODE desde $AUTO_MODE (conf $ML_CONFIDENCE)" >> "$DYNAMIC_CONFIG"
    else
        echo "# ML Override: no aplicado ($OVERRIDE)" >> "$DYNAMIC_CONFIG"
    fi
    echo "# ML Confidence: $ML_CONFIDENCE" >> "$DYNAMIC_CONFIG"
    echo "# ML Gate: f1_macro=$ML_F1_MACRO cv_mean=$ML_CV_MEAN" >> "$DYNAMIC_CONFIG"
fi

# La notificación debe mostrar los parámetros finales, no los del Paso 2.
TP1=$F_TP1; TP2=$F_TP2; TP3=$F_TP3; SL=$F_SL; POSITION_SIZE=$F_POS; TRAILING_STOP=$F_TRAIL

MSG_FINAL=""
if [ "$CB_ALLOWED" = "false" ]; then
    MSG_FINAL=$(printf "🧠 AUTO-ADJUST | Modo: %s (CB activo)\n📝 %s\n⚙️ TP1/2/3: +%s/%s/%s%% | SL: -%s%% | Pos: %s%%\n📊 BTC: \\$%s | RSI: %s | F&G: %s (%s) | ML: %s %s\n✅ Ajuste aplicado" "$FINAL_MODE" "$FINAL_REASON" "$TP1" "$TP2" "$TP3" "$SL" "$POSITION_SIZE" "$BTC_PRICE" "$RSI" "$FG_VALUE" "$FG_CLASS" "$ML_CONFIDENCE" "$OVERRIDE")
else
    MSG_FINAL=$(printf "🧠 AUTO-ADJUST | %s %s\n📝 %s\n⚙️ TP1/2/3: +%s/%s/%s%% | SL: -%s%% | Pos: %s%%\n📊 BTC: \\$%s | RSI: %s | F&G: %s (%s) | ML: %s\n✅ Ajuste aplicado" "$FINAL_MODE" "$OVERRIDE" "$FINAL_REASON" "$TP1" "$TP2" "$TP3" "$SL" "$POSITION_SIZE" "$BTC_PRICE" "$RSI" "$FG_VALUE" "$FG_CLASS" "$ML_CONFIDENCE")
fi

# Notificación única final: solo si el modo cambió o se aplicó un override.
# Evita alertas repetidas en cada run de 6h cuando el modo y la config son estables.
MODE_CHANGED="false"
if [ "$FINAL_MODE" != "$LAST_APPLIED_MODE" ]; then
    MODE_CHANGED="true"
fi

if [ -f "${SCRIPT_DIR}/notify.sh" ]; then
    source "${SCRIPT_DIR}/notify.sh"
fi
if [ "$MODE_CHANGED" = "true" ] || [ "$ML_APPLIED" = "true" ]; then
    if [ -f "${SCRIPT_DIR}/notify.sh" ]; then
        send_telegram "$MSG_FINAL"
    fi
else
    echo "ℹ️ Sin cambio de modo ($FINAL_MODE); no se envía notificación"
fi

echo ""
echo "╔═══════════════════════════════════════════════════════╗"
echo "║  ✅ AUTO-ADJUST COMPLETED                             ║"
echo "╚═══════════════════════════════════════════════════════╝"
echo ""
echo "📁 Configuración en: ${DYNAMIC_CONFIG}"
echo ""
echo "🔄 El bot usará esta configuración en la próxima ejecución"
echo ""

# ✅ JSONL: Log final de config apply
CONFIG_LOG="$WORKSPACE/logs/config-change-trace.log"
final_ts=$(date -u +"%Y-%m-%dT%H:%M:%SZ")
echo "{\"timestamp\":\"$final_ts\",\"event\":\"config.apply\",\"market_mode\":\"$FINAL_MODE\",\"override\":\"$OVERRIDE\",\"dynamic_config\":\"$DYNAMIC_CONFIG\"}" >> "$CONFIG_LOG" 2>/dev/null || true

# Actualizar market-predictions.json con el resultado final (auditoría/estado).
if [ -f "$ML_RESULT_FILE" ]; then
    python3 - "$ML_RESULT_FILE" "$AUTO_MODE" "$FINAL_MODE" "$ML_APPLIED" "$ML_MODE" "$ML_CONF_NUM" "$FINAL_REASON" "$OVERRIDE" <<'PY'
import json, sys
from datetime import datetime

path, auto_mode, final_mode, applied, ensemble_mode, ensemble_conf, reason, override = sys.argv[1:9]
try:
    with open(path) as f:
        d = json.load(f)
except Exception:
    d = {}
legacy_recommended = d.get("recommended_mode")
try:
    ensemble_conf = int(ensemble_conf)
except ValueError:
    pass
d.update({
    "recommended_mode": ensemble_mode,
    "btc_recommended_mode": legacy_recommended,
    "auto_mode": auto_mode,
    "ensemble_mode": ensemble_mode,
    "ensemble_confidence": ensemble_conf,
    "final_mode": final_mode,
    "final_reason": reason,
    "discrepancy": ensemble_mode != auto_mode,
    "applied_override": applied == "true",
    "override_reason": override,
    "override_message": override,
    "final_updated_at": datetime.now().isoformat(),
})
with open(path, "w") as f:
    json.dump(d, f, indent=2, ensure_ascii=False)
PY
fi

# El state/time se actualiza SOLO cuando el modo aplicado cambia. Si se
# refrescara cada run, el cooldown de 12h nunca expiraría.
if [ "$FINAL_MODE" != "$LAST_APPLIED_MODE" ] || [ -z "$LAST_APPLIED_TS" ]; then
    echo "$FINAL_MODE" > "$LAST_MODE_FILE"
    date '+%Y-%m-%d %H:%M:%S' > "$LAST_MODE_TIME_FILE"
    echo "🔄 Modo aplicado: ${LAST_APPLIED_MODE:-<nuevo>} → $FINAL_MODE"
else
    echo "✅ Modo sin cambios: $FINAL_MODE"
fi


# PASO 5: Regime-Aware Config Switch (per-coin-config bull/bear)
echo ""
echo "🔄 PASO 5/5: Regime config switch..."
"${SCRIPT_DIR}/switch-per-coin-config.sh" >> "$WORKSPACE/logs/auto-adjust.log" 2>&1 || echo "⚠️ Regime switcher failed (non-blocking)"

exit 0
