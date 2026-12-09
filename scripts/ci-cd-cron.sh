#!/bin/bash
# ╔═══════════════════════════════════════════════════════════════════╗
# ║  CD PIPELINE — Perrobotillo + Jesse AI  (Issue #66)               ║
# ║  Wrapper NATIVO (sin Docker) para el Raspberry Pi.                ║
# ╚═══════════════════════════════════════════════════════════════════╝
#
# Uso:  ci-cd-cron.sh <daily|optimize|ml-retrain|outcome-retrain|deploy-gate>
#
#   daily       Mon-Sat 05:05 → backtest 90d + CI gate + alerta Telegram
#   optimize    Dom     03:00 → Optuna 50 trials
#   ml-retrain  Dom     05:00 → reentrenamiento RF por moneda (Jesse) + outcome
#   outcome-retrain     → solo el modelo de outcome + paridad/drift (issue #77)
#   deploy-gate Dom     07:00 → lee el gate y reporta (no auto-commit)
#
# Todas las salidas quedan en /home/overgon/.openclaw/logs/ci-cd-<fase>.log
# ═══════════════════════════════════════════════════════════════════

set -uo pipefail

WORKSPACE="${WORKSPACE:-$HOME/.openclaw/workspace}"
PYTHON="$WORKSPACE/venv-jesse/bin/python3"
OUTCOME_PY="$WORKSPACE/venv/bin/python3"   # tiene ccxt para el check de paridad
LOG_DIR="/home/overgon/.openclaw/logs"
LOG_FILE="$LOG_DIR/ci-cd-${1:-daily}.log"
NOTIFY="$WORKSPACE/crypto-bots/notify.sh"

# El gate corre en modo determinista (sin modelo ML), el mismo con el que se
# genero research/ci_baseline.json y el mismo que usa el CI de GitHub Actions.
export PERROBOTILLO_ML_DISABLE=1

PHASE="${1:-daily}"
mkdir -p "$LOG_DIR"

log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$LOG_FILE"; }

notify_telegram() {
    local key="$1" msg="$2"
    if [ -x "$NOTIFY" ]; then
        bash "$NOTIFY" "$key" "$msg" >>"$LOG_FILE" 2>&1 || log "⚠️  notify falló"
    else
        log "⚠️  notify.sh no encontrado: $NOTIFY"
    fi
}

# Paso 4 de #77: reentrenar el modelo de outcome, verificar paridad y drift.
# Se llama desde ml-retrain y desde la fase outcome-retrain (prueba/manual).
retrain_outcome() {
    local meta="$WORKSPACE/ml/outcome_features.json"
    local old_auc new_auc

    old_auc=$("$OUTCOME_PY" -c "import json;print(json.load(open('$meta')).get('pooled_auc',0))" 2>/dev/null || echo 0)
    log "▶ Reentrenamiento modelo de outcome (TP/SL, AUC previo $old_auc)"

    if ! "$PYTHON" research/train_outcome_model.py --save >>"$LOG_FILE" 2>&1; then
        log "❌ reentrenamiento del outcome falló"
        notify_telegram "ci-cd-outcome-error" "🚨 *CI/CD outcome* — reentrenamiento falló. Ver ci-cd-ml-retrain.log"
        return 1
    fi

    new_auc=$("$OUTCOME_PY" -c "import json;print(json.load(open('$meta')).get('pooled_auc',0))" 2>/dev/null || echo 0)
    log "✅ outcome reentrenado (AUC $old_auc → $new_auc)"

    if ! "$OUTCOME_PY" scripts/verify_outcome_model_parity.py --coin BTC >>"$LOG_FILE" 2>&1; then
        log "❌ paridad del outcome falló"
        notify_telegram "ci-cd-outcome-parity" "🚨 *CI/CD outcome* — paridad wrapper/entrenamiento rota. Revisar antes de operar."
        return 1
    fi

    if ! "$OUTCOME_PY" scripts/check-outcome-model-drift.py >>"$LOG_FILE" 2>&1; then
        log "❌ drift del outcome fuera de rango"
        notify_telegram "ci-cd-outcome-drift" "⚠️ *CI/CD outcome* — distribución de p o AUC degradada. Revisar ci-cd-ml-retrain.log"
        return 1
    fi

    # caida > 0.05 de AUC respecto al modelo anterior requiere revision humana
    if ! "$OUTCOME_PY" -c "import sys;sys.exit(0 if float(sys.argv[1]) >= float(sys.argv[2]) - 0.05 else 1)" "$old_auc" "$new_auc"; then
        log "⚠️ AUC cayó más de 0.05 ($old_auc → $new_auc)"
        notify_telegram "ci-cd-outcome-auc" "⚠️ *CI/CD outcome* — AUC cayó de $old_auc a $new_auc. Revisar antes de seguir."
        return 1
    fi
    return 0
}

cd "$WORKSPACE" || { log "❌ no existe $WORKSPACE"; exit 1; }

log "=== CD PIPELINE — fase: $PHASE — inicio ==="

case "$PHASE" in
  daily)
    OUT="$LOG_DIR/ci-backtest-latest.json"
    # 🔧 2026-11-19: ventana determinista. `--days 90` calcula el start como
    # "hoy - 90d" CON HORA; esa hora movia el resultado (mismo periodo registrado:
    # Sharpe 2.79 vs 2.01) y disparaba falsas regresiones. Ahora el start sale del
    # baseline (fecha explicita, medianoche) y solo crece el final.
    GATE_START=$("$PYTHON" -c "import json;print(json.load(open('$WORKSPACE/research/ci_baseline.json'))['period']['start'])" 2>/dev/null) || GATE_START=""
    if [ -n "$GATE_START" ]; then
        GATE_START_FLAG="--start $GATE_START"
        log "▶ Backtest (fee 0.15%, start fijo $GATE_START)"
    else
        GATE_START_FLAG="--days 90"
        log "▶ Backtest 90d (fee 0.15%) — ⚠️ sin period.start en el baseline"
    fi
    if ! "$PYTHON" research/run_full_backtest.py --symbol ALL $GATE_START_FLAG --slippage-bps 5 --out "$OUT" >>"$LOG_FILE" 2>&1; then
        log "❌ backtest falló"
        notify_telegram "ci-cd-daily-error" "🚨 *CI/CD daily* — backtest FALLÓ. Ver logs/ci-cd-daily.log"
        exit 1
    fi
    log "▶ CI gate"
    if "$PYTHON" research/ci_backtest_gate.py "$OUT" >>"$LOG_FILE" 2>&1; then
        log "✅ gate PASO"
        notify_telegram "ci-cd-daily-ok" "✅ *CI/CD daily* — gate PASO (backtest 90d, fee 0.15%). Revisar logs/ci-cd-daily.log"
    else
        rc=$?
        log "❌ gate REGRESIÓN (exit $rc)"
        notify_telegram "ci-cd-daily-regression" "⚠️ *CI/CD daily* — REGRESIÓN vs baseline. Revisar logs/ci-cd-daily.log"
        exit "$rc"
    fi
    ;;

  optimize)
    log "▶ Optuna 50 trials"
    "$PYTHON" research/optuna_custom.py >>"$LOG_FILE" 2>&1 \
        && log "✅ Optuna completo" \
        || { log "❌ Optuna falló"; notify_telegram "ci-cd-optimize-error" "🚨 *CI/CD optimize* — Optuna falló."; exit 1; }
    ;;

  ml-retrain)
    START="$(date -u -d '-2 years' +%Y-%m-%d)"
    END="$(date -u +%Y-%m-%d)"
    log "▶ Reentrenamiento ML ($START → $END)"
    if "$PYTHON" research/jesse_ml_train.py --coins ALL --start "$START" --end "$END" --model rf --fast --quiet >>"$LOG_FILE" 2>&1; then
        log "✅ Reentrenamiento completo"
        if ! retrain_outcome; then
            exit 1
        fi
        notify_telegram "ci-cd-retrain-ok" "🧠 *CI/CD ml-retrain* — modelos Jesse + outcome reentrenados ($START → $END)."
    else
        log "❌ Reentrenamiento falló"
        notify_telegram "ci-cd-retrain-error" "🚨 *CI/CD ml-retrain* — falló. Ver logs/ci-cd-ml-retrain.log"
        exit 1
    fi
    ;;

  outcome-retrain)
    if retrain_outcome; then
        notify_telegram "ci-cd-outcome-ok" "🧠 *CI/CD outcome* — modelo reentrenado, paridad y drift OK (issue #77)."
    else
        exit 1
    fi
    ;;

  deploy-gate)
    # A propósito NO hace commit/tag automático: publicar config en el bot en
    # producción sin revisión humana es inseguro. Solo reporta el estado.
    GATE="$LOG_DIR/ci-backtest-latest.json"
    if [ -f "$GATE" ]; then
        log "▶ Deploy gate (solo reporte)"
        "$PYTHON" research/ci_backtest_gate.py "$GATE" >>"$LOG_FILE" 2>&1 \
            && notify_telegram "ci-cd-deploy" "🚀 *CI/CD deploy-gate* — gate PASO. Pendiente aprobación humana para desplegar." \
            || notify_telegram "ci-cd-deploy" "⛔ *CI/CD deploy-gate* — gate NO aprobado. No se despliega."
    else
        log "⚠️  no hay resultado de gate ($GATE)"
    fi
    ;;

  *)
    echo "Uso: $0 <daily|optimize|ml-retrain|outcome-retrain|deploy-gate>" >&2
    exit 2
    ;;
esac

log "=== CD PIPELINE — fase: $PHASE — fin ==="
