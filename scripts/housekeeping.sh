#!/bin/bash
# ════════════════════════════════════════════════════════
# 🐕 PERROBOTILLO - HOUSEKEEPING SCRIPT
# ════════════════════════════════════════════════════════
# Limpieza mensual de logs + alertas de espacio
# Ejecutar: 1ro de cada mes a las 01:00 AM
# ════════════════════════════════════════════════════════

LOGS_DIR="/home/overgon/.openclaw/logs"
LOG_FILE="/home/overgon/.openclaw/logs/housekeeping.log"
MAX_LOGS_MB=500
MAX_DISK_PERCENT=80

log() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] $1" | tee -a "$LOG_FILE"
}

# ✅ BUG #9/#10 FIX: Source centralized notify.sh (Markdown parse_mode, --data-urlencode)
WORKSPACE="$HOME/.openclaw/workspace"
source "$WORKSPACE/crypto-bots/notify.sh" 2>/dev/null || true

# ════════════════════════════════════════════════════════
# MAIN
# ════════════════════════════════════════════════════════

log "╔═══════════════════════════════════════════════════════╗"
log "║  🧹 HOUSEKEEPING - Limpieza Mensual                   ║"
log "╚═══════════════════════════════════════════════════════╝"

# 1. Verificar espacio actual
log ""
log "📊 Espacio actual de logs:"
du -sh "$LOGS_DIR" | tee -a "$LOG_FILE"

# 2. Eliminar logs .gz mayores a 7 días
log ""
log "🗑️  Eliminando logs comprimidos > 7 días..."
deleted_gz=$(find "$LOGS_DIR" -name "*.gz" -type f -mtime +7 -delete -print 2>/dev/null | wc -l)
log "✅ Eliminados: $deleted_gz archivos .gz viejos"

# 3. Eliminar logs normales mayores a 30 días
log ""
log "🗑️  Eliminando logs > 30 días..."
deleted_old=$(find "$LOGS_DIR" -name "*.log" -type f -mtime +30 -delete -print 2>/dev/null | wc -l)
log "✅ Eliminados: $deleted_old archivos .log viejos"

# Eliminar logs de ML > 14 días (son más verbosos)
log ""
log "🗑️  Eliminando logs de ML > 14 días..."
deleted_ml=$(find "$LOGS_DIR" -name "ml-*.log" -type f -mtime +14 -delete -print 2>/dev/null | wc -l)
log "✅ Eliminados: $deleted_ml archivos ml-*.log viejos"

# Eliminar auto-retrain.log > 14 días
log ""
log "🗑️  Eliminando auto-retrain.log > 14 días..."
deleted_auto_retrain=$(find "$LOGS_DIR" -name "auto-retrain.log" -type f -mtime +14 -delete -print 2>/dev/null | wc -l)
log "✅ Eliminados: $deleted_auto_retrain archivos auto-retrain.log viejos"

# 4. Mantener solo últimos 7 días de trade-*.log
log ""
log "🗑️  Limpiando trade-*.log antiguos (mantener últimos 7 días)..."
cd "$LOGS_DIR"
ls -t trade-*.log 2>/dev/null | tail -n +8 | xargs rm -f 2>/dev/null
remaining=$(ls trade-*.log 2>/dev/null | wc -l)
log "✅ Trade logs restantes: $remaining"

# Mantener solo últimas 1000 líneas de ml-retrain.log (rotar)
log ""
log "🗑️  Rotando logs de ML (mantener últimas 1000 líneas)..."
if [ -f "$LOGS_DIR/ml-retrain.log" ]; then
    tail -1000 "$LOGS_DIR/ml-retrain.log" > "$LOGS_DIR/ml-retrain.log.tmp" 2>/dev/null
    mv "$LOGS_DIR/ml-retrain.log.tmp" "$LOGS_DIR/ml-retrain.log" 2>/dev/null
    log "✅ ML retrain log rotado (últimas 1000 líneas)"
fi

# Rotar ml-retrain-cron.log (mantener últimas 500 líneas)
log ""
log "🗑️  Rotando ml-retrain-cron.log (mantener últimas 500 líneas)..."
if [ -f "$LOGS_DIR/ml-retrain-cron.log" ]; then
    tail -500 "$LOGS_DIR/ml-retrain-cron.log" > "$LOGS_DIR/ml-retrain-cron.log.tmp" 2>/dev/null
    mv "$LOGS_DIR/ml-retrain-cron.log.tmp" "$LOGS_DIR/ml-retrain-cron.log" 2>/dev/null
    log "✅ ML retrain cron log rotado (últimas 500 líneas)"
fi

# Rotar ml-integration.log (mantener últimas 2000 líneas - más crítico)
log ""
log "🗑️  Rotando ml-integration.log (mantener últimas 2000 líneas)..."
if [ -f "$LOGS_DIR/ml-integration.log" ]; then
    tail -2000 "$LOGS_DIR/ml-integration.log" > "$LOGS_DIR/ml-integration.log.tmp" 2>/dev/null
    mv "$LOGS_DIR/ml-integration.log.tmp" "$LOGS_DIR/ml-integration.log" 2>/dev/null
    log "✅ ML integration log rotado (últimas 2000 líneas)"
fi

# Rotar auto-retrain.log (mantener últimas 500 líneas)
log ""
log "🗑️  Rotando auto-retrain.log (mantener últimas 500 líneas)..."
if [ -f "$LOGS_DIR/auto-retrain.log" ]; then
    tail -500 "$LOGS_DIR/auto-retrain.log" > "$LOGS_DIR/auto-retrain.log.tmp" 2>/dev/null
    mv "$LOGS_DIR/auto-retrain.log.tmp" "$LOGS_DIR/auto-retrain.log" 2>/dev/null
    log "✅ Auto retrain log rotado (últimas 500 líneas)"
fi

# ✅ ROTAR NUEVOS LOGS JSONL (2026-10-04)
log ""
log "🗑️  Rotando nuevos logs JSONL (mantener últimas 5000 líneas cada uno)..."

jsonl_logs=(
    "trade-slots.log"
    "order-placement-debug.log"
    "circuit-breaker-decisions.log"
    "auto-capital-adjust.log"
    "ml-prediction-input.log"
    "portfolio-balance-trace.log"
    "telegram-notification-delivery.log"
    "config-change-trace.log"
)

for jlog in "${jsonl_logs[@]}"; do
    if [ -f "$LOGS_DIR/$jlog" ]; then
        lines=$(wc -l < "$LOGS_DIR/$jlog")
        if [ "$lines" -gt 5000 ]; then
            tail -5000 "$LOGS_DIR/$jlog" > "$LOGS_DIR/$jlog.tmp" 2>/dev/null
            mv "$LOGS_DIR/$jlog.tmp" "$LOGS_DIR/$jlog" 2>/dev/null
            log "✅ $jlog rotado ($lines → 5000 líneas)"
        else
            log "✅ $jlog: $lines líneas (dentro de límite)"
        fi
    else
        log "⚪ $jlog: no existe aún"
    fi
done

# ✅ ELIMINAR LOGS JSONL > 60 días (más agresivo para JSONL)
log ""
log "🗑️  Eliminando logs JSONL > 60 días..."
for jlog in "${jsonl_logs[@]}"; do
    find "$LOGS_DIR" -name "$jlog" -type f -mtime +60 -delete 2>/dev/null
done
log "✅ JSONL logs antiguos eliminados"

# 5. Rotar logs manualmente (si logrotate está disponible)
log ""
LOGROTATE_CONF="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/docs/logrotate.conf"
if command -v logrotate &> /dev/null && [ -f "$LOGROTATE_CONF" ]; then
    log "🔄 Ejecutando logrotate..."
    logrotate -f -s "$LOGS_DIR/logrotate.state" "$LOGROTATE_CONF" 2>&1 | tee -a "$LOG_FILE"
    log "✅ Logrotate completado"
elif [ ! -f "$LOGROTATE_CONF" ]; then
    log "⚠️ No encontré $LOGROTATE_CONF - saltando rotación"
else
    log "⚠️ logrotate no instalado - saltando rotación"
fi

# 6. Calcular espacio después de limpieza
log ""
log "📊 Espacio después de limpieza:"
du -sh "$LOGS_DIR" | tee -a "$LOG_FILE"
logs_size_mb=$(du -sm "$LOGS_DIR" | cut -f1)

# 7. Verificar espacio en disco
disk_usage=$(df -h /home | awk 'NR==2 {print $5}' | sed 's/%//')
log ""
log "💾 Uso de disco: ${disk_usage}%"

# 8. Enviar alertas si es necesario
if [ "$logs_size_mb" -gt "$MAX_LOGS_MB" ]; then
    log ""
    log "🚨 ALERTA: Logs > ${MAX_LOGS_MB}MB (actual: ${logs_size_mb}MB)"
    
    notify "HOUSEKEEPING" "🚨 LOGS EXCEDIDOS - ${logs_size_mb}MB > ${MAX_LOGS_MB}MB límite
• Logs >30d eliminados
• .gz >7d eliminados
• Trade logs limitados a 7d
Revisar: du -sh ~/.openclaw/logs/* | sort -hr 🐕"
fi

if [ "$disk_usage" -gt "$MAX_DISK_PERCENT" ]; then
    log ""
    log "🚨 ALERTA: Disco > ${MAX_DISK_PERCENT}% (actual: ${disk_usage}%)"

    notify "HOUSEKEEPING" "🚨 DISCO LLENO - ${disk_usage}% uso
Límite: ${MAX_DISK_PERCENT}%
• Housekeeping ejecutado
• Logs antiguos eliminados
Revisar: du -ah /home | sort -rh | head -20 🐕"
fi

# 9. Resumen final
log ""
log "╔═══════════════════════════════════════════════════════╗"
log "║  ✅ HOUSEKEEPING COMPLETED                            ║"
log "╚═══════════════════════════════════════════════════════╝"
log ""
log "📊 RESUMEN:"
log "  • Logs .gz eliminados: $deleted_gz"
log "  • Logs viejos eliminados: $deleted_old"
log "  • Logs ML eliminados: $deleted_ml"
log "  • Auto-retrain eliminados: $deleted_auto_retrain"
log "  • Trade logs restantes: $remaining"
log "  • Tamaño final: ${logs_size_mb}MB"
log "  • Uso de disco: ${disk_usage}%"
log ""
log "📝 LOGS ROTADOS:"
log "  • ml-retrain.log → últimas 1000 líneas"
log "  • ml-retrain-cron.log → últimas 500 líneas"
log "  • ml-integration.log → últimas 2000 líneas"
log "  • auto-retrain.log → últimas 500 líneas"
log "  • JSONL logs → últimas 5000 líneas (8 logs)"
log "  • JSONL logs > 60d → eliminados"
log ""
