#!/bin/bash
# ════════════════════════════════════════════════════════
# 📊 Market Sentiment Analyzer
# ════════════════════════════════════════════════════════
# Detecta el estado del mercado y guarda la configuración
# Uso: ./market-sentiment.sh
# ════════════════════════════════════════════════════════

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORKSPACE="${SCRIPT_DIR}/.."
CONFIG_FILE="${SCRIPT_DIR}/market-mode.conf"

# Crear directorio de estado
STATE_DIR="${SCRIPT_DIR}/state"
mkdir -p "$STATE_DIR"

# Modificadores usados por auto-adjust-strategy.sh:
# --no-state: el auto-adjust es dueño del state/last-market-mode.txt (cooldown)
# --no-alert: el auto-adjust envía la notificación final única
UPDATE_STATE="true"
SEND_ALERT="true"
for arg in "$@"; do
    case "$arg" in
        --no-state) UPDATE_STATE="false" ;;
        --no-alert) SEND_ALERT="false" ;;
    esac
done

EMA_CACHE="${STATE_DIR}/ema-cache.env"
STATE_FILE="${STATE_DIR}/last-market-mode.txt"
LAST_MODE=""
if [ -f "$STATE_FILE" ]; then
    LAST_MODE=$(cat "$STATE_FILE" 2>/dev/null || echo "")
fi

echo "╔═══════════════════════════════════════════════════════╗"
echo "║  📊 MARKET SENTIMENT ANALYZER                         ║"
echo "╚═══════════════════════════════════════════════════════╝"
echo ""

# ════════════════════════════════════════════════════════
# OBTENER DATOS DEL MERCADO
# ════════════════════════════════════════════════════════

echo "⏳ Obteniendo datos del mercado..."

# Obtener precios y datos de BTC desde Binance
BTC_DATA=$(curl -s --max-time 10 "https://api.binance.com/api/v3/ticker/24hr?symbol=BTCUSDT")

if [ -z "$BTC_DATA" ]; then
    echo "❌ Error: No se pudo obtener datos de Binance"
    exit 1
fi

# Extraer datos
BTC_PRICE=$(echo "$BTC_DATA" | grep -o '"lastPrice":"[^"]*"' | cut -d'"' -f4)
BTC_CHANGE=$(echo "$BTC_DATA" | grep -o '"priceChangePercent":"[^"]*"' | cut -d'"' -f4)
BTC_VOLUME=$(echo "$BTC_DATA" | grep -o '"volume":"[^"]*"' | cut -d'"' -f4)

# Obtener Fear & Greed (API alternativa)
echo "   📊 Obteniendo Fear & Greed Index..."
FG_DATA=$(curl -s --max-time 5 "https://api.alternative.me/fng/" 2>/dev/null)

if [ -n "$FG_DATA" ]; then
    # Usar Python para parsing confiable
    FG_VALUE=$(echo "$FG_DATA" | python3 -c "import sys,json; print(json.load(sys.stdin)['data'][0]['value'])" 2>/dev/null)
    FG_CLASS=$(echo "$FG_DATA" | python3 -c "import sys,json; print(json.load(sys.stdin)['data'][0]['value_classification'])" 2>/dev/null)
    
    # Validar que se obtuvo un valor
    if [ -z "$FG_VALUE" ] || [ "$FG_VALUE" = "None" ]; then
        FG_VALUE=50
        FG_CLASS="Neutral"
    fi
else
    # Fallback: usar valor neutral
    FG_VALUE=50
    FG_CLASS="Neutral"
fi
echo "   ✅ F&G: ${FG_VALUE} (${FG_CLASS})"

# Obtener EMA20 y EMA50 (calculado simple con últimos 50 días)
echo "   Calculando EMAs..."
EMA_OK="false"
EMA_SOURCE="none"

EMA_DATA=$(curl -s --max-time 10 "https://api.binance.com/api/v3/klines?symbol=BTCUSDT&interval=1d&limit=50")

if [ -n "$EMA_DATA" ]; then
    EMA_READ=$(python3 << PYEOF
import json
import sys

try:
    data = json.loads('''$EMA_DATA''')
    closes = [float(k[4]) for k in data]
    if len(closes) < 50:
        raise ValueError(f"solo {len(closes)} velas")

    # EMA20
    ema20 = sum(closes[:20]) / 20
    for i in range(20, len(closes)):
        ema20 = (closes[i] * (2/21)) + (ema20 * (19/21))

    # EMA50
    ema50 = sum(closes[:50]) / 50
    for i in range(50, len(closes)):
        ema50 = (closes[i] * (2/51)) + (ema50 * (49/51))

    print(f"{ema20:.2f} {ema50:.2f}")
except Exception as exc:
    print(f"ERROR: {exc}", file=sys.stderr)
    sys.exit(1)
PYEOF
) || EMA_READ=""

    if [ -n "$EMA_READ" ]; then
        read EMA20 EMA50 <<< "$EMA_READ"
        if [ -n "$EMA20" ] && [ -n "$EMA50" ]; then
            EMA_OK="true"
            EMA_SOURCE="live"
            # Cachear los EMAs válidos: si la próxima consulta falla,
            # no caemos a EMA=price (que falseaba el BEAR).
            printf 'EMA20=%s\nEMA50=%s\nEMA_TS=%s\n' "$EMA20" "$EMA50" "$(date +%s)" > "$EMA_CACHE"
        fi
    fi
fi

if [ "$EMA_OK" != "true" ] && [ -f "$EMA_CACHE" ]; then
    # shellcheck disable=SC1090
    . "$EMA_CACHE"
    CACHE_AGE_H=$(( ( $(date +%s) - ${EMA_TS:-0} ) / 3600 ))
    if [ -n "$EMA20" ] && [ -n "$EMA50" ] && [ "$CACHE_AGE_H" -le 6 ]; then
        EMA_OK="true"
        EMA_SOURCE="cache"
        echo "   ⚠️  EMA no disponible en vivo; usando caché de $(date -d "@${EMA_TS:-0}" '+%Y-%m-%d %H:%M' 2>/dev/null || echo 'datos previos')"
    else
        echo "   ⚠️  Caché de EMA demasiado vieja (${CACHE_AGE_H}h); se mantendrá el modo anterior"
    fi
fi

if [ "$EMA_OK" != "true" ]; then
    echo "   ⚠️  No se pudieron obtener EMA20/EMA50; se mantendrá el modo anterior"
fi

# Calcular RSI (14 días)
echo "   Calculando RSI..."
RSI_DATA=$(curl -s --max-time 10 "https://api.binance.com/api/v3/klines?symbol=BTCUSDT&interval=1d&limit=20")

if [ -n "$RSI_DATA" ]; then
    RSI=$(python3 << PYEOF
import json

data = json.loads('''$RSI_DATA''')
closes = [float(k[4]) for k in data]

if len(closes) < 15:
    print(50)
    exit()

# Calcular RSI
gains = []
losses = []
for i in range(1, len(closes)):
    change = closes[i] - closes[i-1]
    if change > 0:
        gains.append(change)
        losses.append(0)
    else:
        gains.append(0)
        losses.append(abs(change))

# Promedio de 14 días
avg_gain = sum(gains[-14:]) / 14
avg_loss = sum(losses[-14:]) / 14

if avg_loss == 0:
    print(100)
else:
    rs = avg_gain / avg_loss
    rsi = 100 - (100 / (1 + rs))
    print(f"{rsi:.2f}")
PYEOF
)
else
    RSI=50
fi

echo ""
echo "📊 DATOS DEL MERCADO:"
echo "   Precio BTC: \$${BTC_PRICE}"
echo "   24h Change: ${BTC_CHANGE}%"
echo "   Fear & Greed: ${FG_VALUE} (${FG_CLASS})"
echo "   EMA20: \$${EMA20}"
echo "   EMA50: \$${EMA50}"
echo "   RSI: ${RSI}"
echo ""

# ════════════════════════════════════════════════════════
# DETERMINAR MODO DE MERCADO
# ════════════════════════════════════════════════════════

echo "🔍 Analizando modo de mercado..."

# Convertir a float para comparaciones
BTC_PRICE_F=$(echo "$BTC_PRICE" | tr -d ',')
EMA20_F=$(echo "$EMA20" | tr -d ',')
EMA50_F=$(echo "$EMA50" | tr -d ',')
FG_VALUE_F=$(echo "$FG_VALUE" | tr -d ',')
RSI_F=$(echo "$RSI" | sed 's/[^0-9.]//g')

# Determinar modo
MARKET_MODE="LATERAL"
MARKET_REASON="RSI neutral, precio entre EMAs"

# Bear Market: FG < 55 Y precio < EMA20 Y precio < EMA50 Y RSI < 50
# Relajado de 40 a 55 con condiciones técnicas adicionales para detectar
# bearish momentum antes de que F&G entre en territorio extremo (< 40)
if [ "$FG_VALUE_F" -lt 55 ] 2>/dev/null && [ "$(echo "$BTC_PRICE_F < $EMA20_F" | bc -l 2>/dev/null)" = "1" ] && [ "$(echo "$BTC_PRICE_F < $EMA50_F" | bc -l 2>/dev/null)" = "1" ] && [ "$(echo "$RSI_F < 50" | bc -l 2>/dev/null)" = "1" ]; then
    MARKET_MODE="BEAR"
    MARKET_REASON="F&G < 55 + Precio < EMA20/EMA50 + RSI < 50"
    
# Bull Market: FG > 55 Y precio > EMA20 Y RSI > 50
elif [ "$FG_VALUE_F" -gt 55 ] 2>/dev/null && [ "$(echo "$BTC_PRICE_F > $EMA20_F" | bc -l 2>/dev/null)" = "1" ] && [ "$(echo "$BTC_PRICE_F > $EMA50_F" | bc -l 2>/dev/null)" = "1" ] && [ "$(echo "$RSI_F > 50" | bc -l 2>/dev/null)" = "1" ]; then
    MARKET_MODE="BULL"
    MARKET_REASON="F&G > 55 + Precio > EMA20/EMA50 + RSI > 50"
    
# Alta Volatilidad: RSI > 70 o RSI < 30
elif [ "$(echo "$RSI_F > 70" | bc -l 2>/dev/null)" = "1" ]; then
    MARKET_MODE="VOLATILE_BULL"
    MARKET_REASON="RSI > 70 (sobrecompra)"
    
elif [ "$(echo "$RSI_F < 30" | bc -l 2>/dev/null)" = "1" ]; then
    MARKET_MODE="VOLATILE_BEAR"
    MARKET_REASON="RSI < 30 (sobreventa)"
fi

# Si no hay EMA válida, NO se retiene el último modo: se aplica un
# fallback conservador con F&G/RSI. La caché fresca (<=6h) ya se usó arriba;
# si llegamos aquí, la caché está vieja o no existe.
if [ "$EMA_OK" != "true" ]; then
    if [ "$FG_VALUE_F" -lt 55 ] 2>/dev/null; then
        MARKET_MODE="BEAR"
        MARKET_REASON="EMA no disponible y caché >6h; fallback BEAR (F&G<55)"
    else
        MARKET_MODE="LATERAL"
        MARKET_REASON="EMA no disponible y caché >6h; fallback LATERAL"
    fi
    EMA20="N/A"
    EMA50="N/A"
elif [ "$EMA_SOURCE" = "cache" ]; then
    MARKET_REASON="${MARKET_REASON} [EMA desde caché]"
fi

echo "   🎯 MODO DETECTADO: ${MARKET_MODE}"
echo "   📝 Razón: ${MARKET_REASON}"
echo ""

# ════════════════════════════════════════════════════════
# GUARDAR CONFIGURACIÓN
# ════════════════════════════════════════════════════════

# Configurar parámetros según modo
case $MARKET_MODE in
    "BULL")
        TP1=3.0
        TP2=6.0
        TP3=10.0
        SL=4.0
        POSITION_SIZE=25
        TRAILING="true"
        ;;
    "BEAR")
        TP1=1.8
        TP2=3.5
        TP3=5.5
        SL=2.5
        POSITION_SIZE=10
        TRAILING="false"
        ;;
    "VOLATILE_BULL")
        TP1=3.5
        TP2=7.0
        TP3=12.0
        SL=5.0
        POSITION_SIZE=15
        TRAILING="true"
        ;;
    "VOLATILE_BEAR")
        TP1=1.8
        TP2=3.5
        TP3=5.5
        SL=2.5
        POSITION_SIZE=10
        TRAILING="false"
        ;;
    *)  # LATERAL (default)
        TP1=2.5
        TP2=5.0
        TP3=7.0
        SL=2.5
        POSITION_SIZE=15
        TRAILING="false"
        ;;
esac

# Guardar configuración
cat > "$CONFIG_FILE" << EOF
# Market Mode Configuration
# Generated: $(date '+%Y-%m-%d %H:%M:%S')

MARKET_MODE="${MARKET_MODE}"
MARKET_REASON="${MARKET_REASON}"

# Trading Parameters
TP1=${TP1}
TP2=${TP2}
TP3=${TP3}
SL=${SL}
POSITION_SIZE=${POSITION_SIZE}
TRAILING_STOP=${TRAILING}

# Market Data
BTC_PRICE=${BTC_PRICE}
BTC_CHANGE=${BTC_CHANGE}
FG_VALUE=${FG_VALUE}
FG_CLASS="${FG_CLASS}"
EMA20=${EMA20}
EMA50=${EMA50}
RSI=${RSI}

# Timestamp
LAST_UPDATE=$(date +%s)
EOF

# Per-coin overrides: se copian a market-mode.conf para que el bot los lea
if [ -f "${SCRIPT_DIR}/per-coin-config.env" ]; then
    echo "" >> "$CONFIG_FILE"
    echo "# Per-coin overrides (desde per-coin-config.env)" >> "$CONFIG_FILE"
    grep -E '^[A-Z]{2,5}_(TP1|TP2|TP3|STOP_LOSS|SL|POSITION_SIZE|ML_MIN_CONFIDENCE|TRAILING_STOP)=' "${SCRIPT_DIR}/per-coin-config.env" >> "$CONFIG_FILE"
fi

echo "✅ Configuración guardada en: ${CONFIG_FILE}"
echo ""

# ════════════════════════════════════════════════════════
# MOSTRAR RESUMEN
# ════════════════════════════════════════════════════════

echo "╔═══════════════════════════════════════════════════════╗"
echo "║  🎯 CONFIGURACIÓN APLICADA                            ║"
echo "╚═══════════════════════════════════════════════════════╝"
echo ""
echo "   Modo: ${MARKET_MODE}"
echo ""
echo "   TP1: +${TP1}%"
echo "   TP2: +${TP2}%"
echo "   TP3: +${TP3}%"
echo "   SL: -${SL}%"
echo "   Position Size: ${POSITION_SIZE}%"
echo "   Trailing Stop: ${TRAILING}"
echo ""
echo "✅ Market sentiment analysis completed"

# Enviar alerta por Telegram si cambió el modo (solo si no se pidió --no-alert)
if [ "$SEND_ALERT" = "true" ] && [ -n "$LAST_MODE" ] && [ "$LAST_MODE" != "$MARKET_MODE" ]; then
    echo ""
    echo "⚠️  CAMBIO DE MODO DETECTADO: ${LAST_MODE} → ${MARKET_MODE}"
    
    # Enviar alerta por Telegram
    if [ -f "${WORKSPACE}/lib/send-telegram.sh" ]; then
        source "${WORKSPACE}/lib/send-telegram.sh"
        send_telegram "🚨 CAMBIO DE MODO: ${LAST_MODE} → ${MARKET_MODE}
Razón: ${MARKET_REASON}
TP1/TP2/TP3: +${TP1}%/+${TP2}%/+${TP3}% | SL: -${SL}% | Pos: ${POSITION_SIZE}% 🐕"
    fi
fi

# Guardar modo actual (--no-state lo deja en auto-adjust-strategy.sh)
if [ "$UPDATE_STATE" = "true" ]; then
    echo "$MARKET_MODE" > "$STATE_FILE"
fi

exit 0
