#!/bin/bash
# ════════════════════════════════════════════════════════
# 🐕 PERROBOTILLO DASHBOARD - WATCHDOG V2.1
# ════════════════════════════════════════════════════════
# Monitorea dashboard + ngrok y notifica fallas por Telegram
# Ejecución: Cada 1 minuto desde cron
# ════════════════════════════════════════════════════════

DASHBOARD_DIR="$HOME/.openclaw/workspace/dashboard"
LOG_FILE="$HOME/.openclaw/logs/dashboard-watchdog.log"
PID_FILE="/tmp/dashboard.pid"
PORT=8080
# Intérprete fijo: el venv del repo tiene flask + requests + certifi vigentes.
# `python3` del cron apunta a /usr/bin/python3 (sin flask) y el Python embebido
# de Hermes puede ser reemplazado por una actualización, dejando certifi roto.
DASH_PY="/home/overgon/work/perrobotillo-trading-bot/venv/bin/python3"
NGROK_LOG="$HOME/.openclaw/logs/ngrok-stdout.log"
TELEGRAM_SENT_FILE="/tmp/watchdog-telegram-sent.txt"

# Probe público rate-limited (default 1 vez/día). 0 = nunca.
# Los chequeos normales usan la API local del agente (127.0.0.1:4040),
# que NO pasa por el túnel y NO consume el límite mensual de 20k requests.
NGROK_PUBLIC_PROBE_INTERVAL="${NGROK_PUBLIC_PROBE_INTERVAL:-86400}"
NGROK_PUBLIC_PROBE_LAST="/tmp/ngrok-public-probe.last"
NGROK_727_ALERT_LAST="/tmp/ngrok-727-alert.last"

# ✅ BUG #9/#10 FIX: Source centralized notify.sh (Markdown parse_mode, --data-urlencode)
WORKSPACE="$HOME/.openclaw/workspace"
# Binario real dentro del repo (no existe /usr/local/bin/ngrok en esta máquina)
NGROK_BIN="$WORKSPACE/.ngrok/ngrok"
[ -x "$NGROK_BIN" ] || NGROK_BIN="$HOME/.ngrok/ngrok"
source "$WORKSPACE/crypto-bots/notify.sh" 2>/dev/null || true

log() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] $1" >> "$LOG_FILE"
    echo "$1"
}

# Verificar si el dashboard responde
check_dashboard() {
    local code
    code=$(curl -s -o /dev/null -w "%{http_code}" --connect-timeout 5 http://localhost:$PORT/api/status 2>/dev/null)
    # 200 = OK; 401 = servidor up y pidió auth (normal tras proteger la API)
    [ "$code" = "200" ] || [ "$code" = "401" ]
}

# Extraer URL pública de ngrok desde el log (sin depender del puerto 4040)
get_ngrok_url() {
    local url=""
    if [ -f "$NGROK_LOG" ]; then
        url=$(grep -oP 'url=\Khttps://[^ ]+' "$NGROK_LOG" 2>/dev/null | tail -1)
    fi
    if [ -z "$url" ]; then
        url=$(journalctl -u perrobotillo-ngrok.service --no-pager -n 50 2>/dev/null | grep -oP 'url=\Khttps://[^ ]+' | tail -1)
    fi
    echo "$url"
}

# ────────────────────────────────────────────────────────────────
# Verificación del túnel SIN consumir requests públicos.
# La API local del agente ngrok (127.0.0.1:4040) no pasa por el
# túnel HTTP/S, así que no cuenta contra el límite mensual de 20k.
# ────────────────────────────────────────────────────────────────
check_ngrok_local() {
    # Verificar si ngrok está corriendo
    if ! pgrep -x "ngrok" > /dev/null 2>&1; then
        return 1  # ngrok no está corriendo
    fi

    local tunnels_json
    tunnels_json=$(curl -s --max-time 5 http://127.0.0.1:4040/api/tunnels 2>/dev/null)

    if [ -n "$tunnels_json" ]; then
        # El túnel "dashboard" debe estar registrado y conectado en el agente
        if printf '%s' "$tunnels_json" | grep -qE '"name"[[:space:]]*:[[:space:]]*"dashboard"'; then
            return 0
        fi
        return 1  # Agente vivo pero el túnel no está registrado
    fi

    # Fallback: si la API local está deshabilitada (inspect: false),
    # validar por el log del agente (último arranque de túnel).
    if [ -f "$NGROK_LOG" ] && tail -n 300 "$NGROK_LOG" 2>/dev/null | grep -q 'started tunnel.*name=dashboard'; then
        log "⚠️ API local de ngrok no responde - validando por log (¿inspect: false?)"
        return 0
    fi

    return 1
}

# Probe público esporádico (default 1 vez/día) para detectar:
#   - límite mensual de la cuenta (ERR_NGROK_727)
#   - caídas del edge / 502 / 504
# No dispara reinicios; solo alerta. Está rate-limited para que no
# se convierta en el siguiente consumo masivo de cuota.
check_ngrok_public_probe() {
    local now last code raw body alert_last
    now=$(date +%s)
    last=$(cat "$NGROK_PUBLIC_PROBE_LAST" 2>/dev/null || echo 0)

    if [ "$last" -gt 0 ] && [ $((now - last)) -lt "$NGROK_PUBLIC_PROBE_INTERVAL" ]; then
        return 0  # aún no toca probe público
    fi
    echo "$now" > "$NGROK_PUBLIC_PROBE_LAST" 2>/dev/null || true

    local probe_url
    probe_url=$(get_ngrok_url 2>/dev/null)
    [ -z "$probe_url" ] && probe_url="https://knapsack-divinity-diffuser.ngrok-free.dev/"
    raw=$(curl -s -m 10 -w '\n%{http_code}' "$probe_url" 2>/dev/null)
    code=$(printf '%s' "$raw" | tail -n1)
    body=$(printf '%s' "$raw" | sed '$d')

    if printf '%s' "$body" | grep -qE 'ERR_NGROK_727|reached its HTTP requests limit'; then
        log "🚫 NGROK: límite mensual de requests alcanzado (ERR_NGROK_727). El túnel público no sirve tráfico hasta la renovación."
        echo "$(date '+%Y-%m-%d %H:%M:%S') ERR_NGROK_727" > /tmp/ngrok-limit-hit 2>/dev/null || true

        alert_last=$(cat "$NGROK_727_ALERT_LAST" 2>/dev/null || echo 0)
        if [ $((now - alert_last)) -ge 86400 ]; then
            echo "$now" > "$NGROK_727_ALERT_LAST" 2>/dev/null || true
            notify "NGROK_LIMIT" "**🚨 Límite mensual de ngrok alcanzado**

📅 $(date '+%Y-%m-%d %H:%M:%S')
🔗 Endpoint: $probe_url
⚠️ HTTP 403 con ERR_NGROK_727: la cuenta alcanzó el límite de 20k requests del mes.

**Estado:**
• Los sondeos automáticos ya NO usan el túnel público (0 requests).
• Solo el acceso manual a la URL consume cuota.
• El límite se renueva con el ciclo de facturación (revisa dashboard.ngrok.com/billing).

🐕 Perrobotillo Trading Bot"
        fi
        return 1
    fi

    case "$code" in
        200|401|403) log "✅ Ngrok tunnel ONLINE (probe público HTTP $code)"; rm -f /tmp/ngrok-limit-hit; return 0 ;;
        502|503|504|000) log "❌ Ngrok tunnel responde HTTP $code - SERVIDOR CAÍDO"; return 1 ;;
        *) log "⚠️ Ngrok tunnel HTTP inesperado: $code"; return 0 ;;
    esac
}

# Matar procesos del dashboard
kill_dashboard() {
    pkill -9 -f "python.*app.py" 2>/dev/null
    sleep 2
}

# Iniciar el dashboard
start_dashboard() {
    cd "$DASHBOARD_DIR"
    nohup "$DASH_PY" app.py > /tmp/dashboard.log 2>&1 &
    local pid=$!
    echo $pid > "$PID_FILE"
    log "✅ Dashboard iniciado (PID: $pid)"
    sleep 4

    if check_dashboard; then
        log "✅ Dashboard verificado - Respondiendo en puerto $PORT"
        return 0
    else
        log "❌ Dashboard no responde después de iniciar"
        return 1
    fi
}

# Alerta crítica inmediata (sin rate limit): el dashboard caído no puede esperar.
send_telegram() {
    local message="$1"
    notify "WATCHDOG_CRITICAL" "$message"
}

# Reiniciar ngrok
restart_ngrok() {
    log "🔄 Reiniciando ngrok..."

    # Matar ngrok existente
    pkill -9 -x "ngrok" 2>/dev/null
    sleep 2

    # Iniciar ngrok con config file (inspect: false, tunnel nombrado "dashboard")
    "$NGROK_BIN" start dashboard --config=/home/overgon/.config/ngrok/ngrok.yml --log stdout --log-format term >> "$NGROK_LOG" 2>&1 &
    local ngrok_pid=$!
    log "✅ Ngrok iniciado (PID: $ngrok_pid) - inspect: false, tunnel: dashboard"

    # Esperar hasta 30s a que el tunnel responda, verificando el endpoint real
    local i=0 code="000"
    while [ $i -lt 6 ]; do
        sleep 5
        local url=$(get_ngrok_url)
        [ -z "$url" ] && url="https://knapsack-divinity-diffuser.ngrok-free.dev"
        code=$(curl -s -o /dev/null -w "%{http_code}" --connect-timeout 8 "$url" 2>/dev/null)
        if [ "$code" = "200" ] || [ "$code" = "401" ] || [ "$code" = "403" ]; then
            log "✅ Ngrok verificado - Tunnel activo (HTTP $code, $url)"
            return 0
        fi
        i=$((i+1))
    done

    log "❌ Ngrok no se pudo iniciar correctamente (último HTTP $code)"
    return 1
}

# Enviar alerta de ngrok (con rate limiting)
send_ngrok_alert() {
    local error_type="$1"
    local timestamp=$(date '+%Y-%m-%d %H:%M:%S')

    # Rate limiting: no enviar más de 1 alerta cada 10 minutos
    if [ -f "$TELEGRAM_SENT_FILE" ]; then
        local last_sent=$(cat "$TELEGRAM_SENT_FILE" 2>/dev/null)
        local now=$(date +%s)
        local diff=$((now - last_sent))

        if [ "$diff" -lt 600 ]; then
            log "📫 Alerta suprimida (rate limit: ${diff}s desde última alerta)"
            return 0
        fi
    fi

    # Guardar timestamp
    date +%s > "$TELEGRAM_SENT_FILE"

    # URL dinámica desde el log
    local current_url=$(get_ngrok_url)
    if [ -z "$current_url" ]; then
        current_url="knapsack-divinity-diffuser.ngrok-free.dev"
    fi

    # Enviar alerta
    local message="**🚨 NGROK FALLÓ**

📅 **Fecha:** $timestamp
🔧 **Error:** $error_type
🔗 **Endpoint:** $current_url

**Acciones tomadas:**
• Ngrok reiniciado automáticamente (inspect: false)
• Dashboard verificado

**Recomendación:**
Si el problema persiste, reiniciar la RPi5:
\`sudo reboot\`

🐕 Perrobotillo Trading Bot"

    notify "WATCHDOG_NGROK" "$message"
    log "📱 Alerta de ngrok enviada por Telegram"
}

# ════════════════════════════════════════════════════════
# MAIN
# ════════════════════════════════════════════════════════

log "╔═══════════════════════════════════════════════════════╗"
log "║  🐕 Dashboard Watchdog - Check                        ║"
log "╚═══════════════════════════════════════════════════════╝"

# 🔧 FIX 2026-11-18: evitar instancias duplicadas de ngrok. Dos agentes con el
# mismo tunnel dejan el acceso público respondiendo ERR_NGROK_6030 (el tunnel
# queda inutilizable). Se deja solo la primera instancia.
NGROK_COUNT=$(pgrep -x "ngrok" | wc -l)
if [ "$NGROK_COUNT" -gt 1 ]; then
    log "⚠️  Hay $NGROK_COUNT procesos ngrok - dejando solo uno"
    pgrep -x "ngrok" | tail -n +2 | xargs -r kill
    sleep 2
fi

# Verificar dashboard
if check_dashboard; then
    log "✅ Dashboard está ONLINE"
    dashboard_ok=true
else
    log "❌ Dashboard NO RESPONDE"
    dashboard_ok=false
fi

# Verificar ngrok por API local (0 requests públicos)
if check_ngrok_local; then
    log "✅ Ngrok agente/túnel ONLINE (check local)"
    ngrok_ok=true
else
    log "❌ Ngrok agente/túnel caído (check local)"
    ngrok_ok=false
fi

# Probe público esporádico (default 1/día): detecta límite de cuenta o caída
# del edge. No dispara reinicios; solo registra/alerta.
if [ "$ngrok_ok" = true ]; then
    check_ngrok_public_probe || true
fi

# Aviso si la cuenta alcanzó el límite mensual (lo detecta el probe diario)
if [ -f /tmp/ngrok-limit-hit ] && grep -q "$(date '+%Y-%m-%d')" /tmp/ngrok-limit-hit 2>/dev/null; then
    log "⚠️ Límite mensual de ngrok alcanzado (ERR_NGROK_727): el túnel público no sirve tráfico hasta la renovación. Solo acceso manual."
fi

# Acciones
if [ "$dashboard_ok" = true ] && [ "$ngrok_ok" = true ]; then
    log "✅ Todo operativo - No se requiere acción"

elif [ "$dashboard_ok" = false ] && [ "$ngrok_ok" = true ]; then
    # Solo dashboard caído
    log "🔧 Dashboard caído, ngrok OK - Reiniciando dashboard..."
    kill_dashboard

    if start_dashboard; then
        log "✅ Dashboard reiniciado exitosamente"
    else
        log "❌ ERROR: No se pudo reiniciar el dashboard"

        # Enviar alerta crítica
        send_telegram "**🚨 CRÍTICO: Dashboard CAÍDO**

📅 **Fecha:** $(date '+%Y-%m-%d %H:%M:%S')
❌ **Estado:** Dashboard no responde
🔧 **Acción:** Reinicio automático fallido

**Revisar:**
• Log: $HOME/.openclaw/logs/dashboard-watchdog.log
• Dashboard: /tmp/dashboard.log

🐕 Perrobotillo Trading Bot"
    fi

elif [ "$dashboard_ok" = true ] && [ "$ngrok_ok" = false ]; then
    # Solo ngrok falló (dashboard OK)
    log "🔧 Ngrok falló, dashboard OK - Reiniciando ngrok..."

    if restart_ngrok; then
        log "✅ Ngrok reiniciado exitosamente"
        # Enviar alerta informativa
        send_ngrok_alert "Ngrok se cayó pero se reinició automáticamente"
    else
        log "❌ ERROR: No se pudo reiniciar ngrok"
        # Enviar alerta
        send_ngrok_alert "Ngrok falló y NO se pudo reiniciar automáticamente"
    fi

elif [ "$dashboard_ok" = false ] && [ "$ngrok_ok" = false ]; then
    # Ambos cayeron
    log "🔧 Ambos cayeron - Reiniciando dashboard primero..."
    kill_dashboard

    if start_dashboard; then
        log "✅ Dashboard reiniciado"
        # Ahora intentar con ngrok
        log "🔧 Intentando reiniciar ngrok..."

        if restart_ngrok; then
            log "✅ Ngrok reiniciado"
            send_ngrok_alert "Dashboard y Ngrok cayeron, ambos reiniciados"
        else
            log "❌ Ngrok no se pudo reiniciar"
            send_ngrok_alert "Dashboard OK, pero Ngrok FALLÓ después de reinicio"
        fi
    else
        log "❌ Dashboard no se pudo reiniciar"
        send_telegram "**🚨 CRÍTICO: Sistema CAÍDO**

📅 **Fecha:** $(date '+%Y-%m-%d %H:%M:%S')
❌ **Estado:** Dashboard + Ngrok caídos
🔧 **Acción:** Reinicios fallidos

**Acción requerida:**
Reiniciar RPi5 manualmente:
\`sudo reboot\`

🐕 Perrobotillo Trading Bot"
    fi
fi

log ""
