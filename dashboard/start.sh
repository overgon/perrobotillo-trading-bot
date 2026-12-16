#!/bin/bash
# ════════════════════════════════════════════════════════
# 🐕 PERROBOTILLO DASHBOARD - STARTUP SCRIPT
# ════════════════════════════════════════════════════════

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"
DASH_PY="/home/overgon/work/perrobotillo-trading-bot/venv/bin/python3"

echo "╔═══════════════════════════════════════════════════════╗"
echo "║  🐕 PERROBOTILLO DASHBOARD - CYBERPUNK EDITION       ║"
echo "╚═══════════════════════════════════════════════════════╝"
echo ""

# Check if Flask is installed
if ! "$DASH_PY" -c "import flask, requests, certifi" 2>/dev/null; then
    echo "⚠️  Flask/requests faltan en el venv. Instalando..."
    "$DASH_PY" -m pip install flask requests --quiet
fi

echo "✅ Flask installed"
echo ""
echo "🚀 Starting dashboard server..."
echo ""
echo "📡 ACCESS URLS:"
echo "   Local:   http://localhost:8080"
echo "   Network: http://192.168.3.215:8080"
echo ""
echo "⚠️  Press Ctrl+C to stop"
echo "═══════════════════════════════════════════════════════"
echo ""

# Start the dashboard
"$DASH_PY" app.py
