#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# ═══════════════════════════════════════════════════════════════════════════
# 🪙 PERROBOTILLO — COIN REPLACEMENT PIPELINE  (Issue #70)
#
# Identifica la moneda con peor PnL del mes y la reemplaza por una candidata,
# en modo dry-run (default, sin escribir) o --execute (requiere --confirm).
#
#   --candidate NEAR       Moneda candidata (requerido)
#   --old COIN             Moneda a reemplazar (default: la peor del mes)
#   --month 2026-11        Mes a evaluar (default: mes actual, CST)
#   --min-volume 50000000  Volumen USDT 24h mínimo de la candidata
#   --dry-run / --execute / --confirm
#
# Flujo de --execute:
#   1. Peor moneda del mes desde trade-history.json (solo trades del bot)
#   2. Validar candidata en Binance (par USDT + volumen)
#   3. Importar velas y reentrenar ML con el pipeline Jesse vigente
#   4. State file con 3 slots READY (crypto-bots/{COIN}-trade-state.json)
#   5. Per-coin config y enable/disable
#   6. Whitelist + listas hardcodeadas (dashboard y scripts)
#   7. Cron: NO se instala solo; se imprime la línea para agregar a mano
#   8. Reporte de cambios
# ═══════════════════════════════════════════════════════════════════════════

import argparse
import json
import os
import re
import subprocess
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

WORKSPACE = Path(os.path.expanduser("~/.openclaw/workspace"))
BOTS = WORKSPACE / "crypto-bots"
TRADES_FILE = BOTS / "trade-history.json"
SLOTS_SH = WORKSPACE / "crypto-trade-moneda-v3-slots.sh"
PER_COIN_ENV = BOTS / "per-coin-config.env"
VENV_JESSE = WORKSPACE / "venv-jesse/bin/python3"
JESSE_IMPORT = WORKSPACE / "research/jesse_import_candles.py"
JESSE_TRAIN = WORKSPACE / "research/jesse_ml_train.py"
COIN_LIST = ["BTC", "ETH", "BNB", "SOL", "LINK", "XRP", "AVAX", "ZEC"]
CST = timezone(timedelta(hours=-6))
DEFAULT_MIN_VOLUME = 15_000_000  # ~$12/orden: 15M USDT/día basta; permite 3 candidatas

# Archivos con listas hardcodeadas de monedas (formatos: python list / js array)
LIST_TARGETS = [
    (BOTS / "slot-health-manager.py", re.compile(r"(\bCOINS\s*=\s*\[)([^\]]*)(\])")),
    (WORKSPACE / "scripts/daily-report.py", re.compile(r"(\bCOINS\s*=\s*\[)([^\]]*)(\])")),
    (WORKSPACE / "dashboard/app.py", re.compile(r"(\b(?:coins|ON_CHAIN_COINS)\s*=\s*\[)([^\]]*)(\])")),
    (WORKSPACE / "dashboard/static/js/app.js",
     re.compile(r"((?:const\s+)?(?:coins|coinOrder)\s*=\s*\[)([^\]]*)(\])")),
]


# ---------------------------------------------------------------------------
def load_history():
    if not TRADES_FILE.exists():
        raise SystemExit("❌ trade-history.json no encontrado")
    return json.loads(TRADES_FILE.read_text())


def trades_of(data):
    """trade-history.json es un dict con 'trades'; aceptar también una lista."""
    return data.get("trades", []) if isinstance(data, dict) else (data or [])


def parse_ts(value):
    ts = str(value or "")
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        dt = None
        for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                dt = datetime.strptime(ts[:19] if len(ts) > 10 else ts, fmt)
                break
            except ValueError:
                pass
    if dt is None:
        return None
    return dt.replace(tzinfo=CST) if dt.tzinfo is None else dt


def pnl_by_coin(data, month):
    """PnL del mes por moneda: SOLO bots, todas las patas, campo pnlUSDT."""
    pnl, counts = defaultdict(float), defaultdict(int)
    for t in trades_of(data):
        if not isinstance(t, dict) or t.get("source") == "BINANCE_IMPORT":
            continue
        dt = parse_ts(t.get("closeTime") or t.get("timestamp") or "")
        if dt is None or dt.astimezone(CST).strftime("%Y-%m") != month:
            continue
        coin = str(t.get("symbol") or "").replace("USDT", "").upper()
        if coin not in COIN_LIST:
            continue
        try:
            pnl[coin] += float(t.get("pnlUSDT") or 0)
        except (TypeError, ValueError):
            pass
        counts[coin] += 1
    return pnl, counts


def worst_coin(pnl):
    return min(pnl, key=pnl.get) if pnl else None


def http_json(url, timeout=12):
    import urllib.request
    req = urllib.request.Request(url)
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return response.status, json.load(response)


def validate_candidate(coin, min_volume):
    pair = f"{coin}USDT"
    last_error = None
    for base in ("https://data-api.binance.vision", "https://api.binance.com"):
        try:
            status, ticker = http_json(f"{base}/api/v3/ticker/price?symbol={pair}")
            if status != 200 or not ticker.get("price"):
                last_error = "sin precio"
                continue
            _, day = http_json(f"{base}/api/v3/ticker/24hr?symbol={pair}")
            volume = float(day.get("quoteVolume") or 0)
            if volume < min_volume:
                return False, pair, f"volumen bajo {volume:,.0f} < {min_volume:,.0f}", volume
            return True, pair, f"precio {ticker['price']} | volumen 24h {volume:,.0f}", volume
        except Exception as exc:  # noqa: BLE001
            last_error = str(exc)
    return False, pair, last_error or "par no disponible", None


def _append_to_list(match, token):
    current = match.group(2)
    if token.strip("'\"") in current:
        return match.group(0)
    sep = "" if current.rstrip().endswith(",") else ", "
    return match.group(1) + current.rstrip() + sep + token + match.group(3)


def update_coin_lists(new, price, write):
    """Agrega la candidata a whitelist, RANGES, case y listas de dashboard/scripts."""
    changed = []
    if SLOTS_SH.exists():
        text = SLOTS_SH.read_text()
        original = text

        def known(m):
            items = m.group(2)
            if f"'{new}'" in items:
                return m.group(0)
            return m.group(1) + (items.rstrip() + ("" if items.rstrip().endswith(",") else ",")) + f"'{new}'" + m.group(3)

        text = re.sub(r"(KNOWN_COINS\s*=\s*\{)([^}]*)(\})", known, text)
        # Rango de precio holgado para el helper de detección de símbolo.
        lo, hi = max(price * 0.4, 0.01), price * 3.0

        def ranges(m):
            items = m.group(2)
            if f"'{new}':" in items:
                return m.group(0)
            return m.group(1) + (items.rstrip() + ("" if items.rstrip().endswith(",") else ",")) + f"'{new}':({lo:.4g},{hi:.4g})" + m.group(3)

        text = re.sub(r"(RANGES\s*=\s*\{)([^}]*)(\})", ranges, text)
        text = re.sub(r"(BTC\|ETH\|BNB\|SOL\|ZEC\|LINK\|XRP\|AVAX)(\))", rf"\1|{new}\2", text)
        if text != original:
            changed.append(str(SLOTS_SH))
            if write:
                SLOTS_SH.write_text(text)

    for path, pattern in LIST_TARGETS:
        if not path.exists():
            continue
        text = path.read_text()
        new_text = pattern.sub(lambda m: _append_to_list(m, f"'{new}'"), text)
        if new_text != text:
            changed.append(str(path))
            if write:
                path.write_text(new_text)
    return changed


def write_state(new):
    template = json.loads((BOTS / "ZEC-trade-state.json").read_text())
    slot_template = template["slots"][0]
    slots = []
    for slot_id in (1, 2, 3):
        slot = dict(slot_template)
        slot.update({
            "slotId": slot_id, "status": "READY", "type": None, "orderId": None,
            "entryPrice": None, "quantity": None, "usdtSpent": None,
            "tp1Done": False, "tp2Done": False, "tp3Done": False,
            "timestamp": None, "feeBuy": None, "totalCost": None,
        })
        slots.append(slot)
    out = BOTS / f"{new}-trade-state.json"
    out.write_text(json.dumps({"symbol": new, "maxSlots": 3, "slots": slots}, indent=2) + "\n")
    return out


def update_per_coin_env(old, new):
    text = PER_COIN_ENV.read_text() if PER_COIN_ENV.exists() else ""
    appended = []
    if f"{new}_TP1=" not in text:
        appended += [
            f"{new}_TP1=2.5", f"{new}_TP2=5.0", f"{new}_TP3=7.5",
            f"{new}_STOP_LOSS=2.0", f"{new}_SL=2.0",
            f"{new}_POSITION_SIZE=10", f"{new}_ML_MIN_CONFIDENCE=40",
            f"{new}_ENABLED=true",
        ]
    if f"{old}_ENABLED=false" not in text:
        appended.append(f"{old}_ENABLED=false")
    if appended:
        with PER_COIN_ENV.open("a") as f:
            f.write(f"\n# Reemplazo {datetime.now(CST).isoformat()}\n" + "\n".join(appended) + "\n")
    return appended


def run_jesse(new):
    start = (datetime.now(CST) - timedelta(days=730)).strftime("%Y-%m-%d")
    end = datetime.now(CST).strftime("%Y-%m-%d")
    commands = [
        [str(VENV_JESSE), str(JESSE_IMPORT), "--coins", new, "--start", start, "--end", end],
        [str(VENV_JESSE), str(JESSE_TRAIN), "--coins", new, "--start", start,
         "--end", end, "--model", "rf", "--fast", "--quiet"],
    ]
    for command in commands:
        subprocess.run(command, check=True, cwd=str(WORKSPACE))
    return start, end


def build_report(month, old, new, worst, pnl, validation, changed, cron_line):
    return "\n".join([
        "═══ 💰 REPORTE DE CAMBIO DE MONEDA ═══",
        f"📅 {datetime.now(CST).isoformat()}",
        f"📆 Mes evaluado: {month}",
        f"📉 Peor moneda: {worst} ({pnl.get(worst, 0):+.2f} USDT)",
        f"🔁 Reemplazo: {old} → {new}",
        f"✅ Candidata: {validation}",
        f"📝 Archivos actualizados: {', '.join(changed) if changed else '(ninguno)'}",
        "📋 Cron (MANUAL): " + cron_line,
        "✅ State file 3 slots READY + per-coin config + whitelist + dashboards/scripts",
    ])


def apply(args):
    data = load_history()
    pnl, counts = pnl_by_coin(data, args.month)
    worst = worst_coin(pnl)
    if worst is None:
        print("❌ No hay trades del bot en el mes indicado; no se puede elegir peor moneda")
        return 1

    old = args.old or worst
    new = args.candidate.upper()
    ok, pair, info, volume = validate_candidate(new, args.min_volume)
    price = None
    match = re.search(r"precio\s+([0-9.]+)", info or "")
    if match:
        price = float(match.group(1))
    if price is None:
        price = 1.0

    offset = (len(COIN_LIST) + 1) % 60
    cron_line = (f"{offset}-59/10 * * * * {WORKSPACE}/crypto-trade-moneda-v3-slots.sh {new} "
                 f">> {WORKSPACE}/logs/trading-{new}.log 2>&1")

    print(f"🔵 [pipeline] mes={args.month} peor={worst} old={old} new={new} dry_run={args.dry_run}")
    print("🔵 PnL del mes (bots):")
    for coin in sorted(pnl):
        print(f"     {coin}: {pnl[coin]:+.2f}  ({counts[coin]} patas)")
    print(f"🔵 Candidata {new} -> {pair}: {'VÁLIDA' if ok else 'INVÁLIDA'} — {info}")

    if args.dry_run:
        planned = update_coin_lists(new, price, write=False)
        print("🔵 Cambios que se aplicarían:")
        for path in planned:
            print("     " + path)
        print("     " + str(BOTS / f"{new}-trade-state.json"))
        print("     " + str(PER_COIN_ENV))
        print("🔵 ML: importar velas + jesse_ml_train.py (Jesse, no auto-retrain-v2.py)")
        print("🔵 (sin escribir nada)")
        print("\n" + build_report(args.month, old, new, worst, pnl, info, planned, cron_line))
        return 0 if ok else 1

    if not ok:
        print(f"❌ Candidata {new} inválida: {info}")
        return 1

    print("▶ Importando velas y reentrenando ML...")
    start, end = run_jesse(new)
    print(f"✅ ML listo ({start} → {end})")

    state_path = write_state(new)
    print(f"✅ State file: {state_path}")
    appended = update_per_coin_env(old, new)
    print(f"✅ Per-coin config: {len(appended)} líneas")
    changed = update_coin_lists(new, price, write=True)
    print(f"✅ Whitelist/listas: {len(changed)} archivos")
    print("⚠️ Cron NO instalado automáticamente (por seguridad):")
    print("   " + cron_line)

    report = build_report(args.month, old, new, worst, pnl, info, changed, cron_line)
    out = WORKSPACE / "reports" / f"coin-replacement-{new}-{datetime.now(CST):%Y%m%d-%H%M}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report + "\n")
    print(f"✅ Reporte: {out}\n")
    print(report)
    return 0


def main():
    ap = argparse.ArgumentParser(prog="coin-replacement-pipeline")
    ap.add_argument("--candidate", required=True, help="Moneda candidata (ej. NEAR)")
    ap.add_argument("--old", default=None, help="Moneda a reemplazar (default: peor del mes)")
    ap.add_argument("--month", default=datetime.now(CST).strftime("%Y-%m"), help="YYYY-MM")
    ap.add_argument("--min-volume", type=int, default=DEFAULT_MIN_VOLUME,
                    help="Volumen USDT 24h mínimo (default: 15000000)")
    ap.add_argument("--dry-run", action="store_true", help="Solo muestra (default)")
    ap.add_argument("--execute", action="store_true", help="Aplica cambios")
    ap.add_argument("--confirm", action="store_true", help="Confirma --execute no interactivo")
    args = ap.parse_args()
    args.dry_run = args.dry_run or not args.execute

    if args.execute and not (args.confirm or sys.stdin.isatty()):
        print("⚠️  --execute sin confirmación: usa --confirm o ejecútalo interactivamente")
        return 1
    return apply(args)


if __name__ == "__main__":
    sys.exit(main())
