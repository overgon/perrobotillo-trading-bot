#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GUI de reemplazo de moneda para el dashboard de Perrobotillo (issue #70).

Expone análisis de la peor moneda del mes, 3 candidatas_evaluadas desde Binance
y una acción de aplicación protegida por guard de fecha y confirmación.
"""
import base64
import contextlib
import hashlib
import importlib.util
import json
import os
import re
import threading
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import requests
from flask import jsonify, render_template, request

CST = timezone(timedelta(hours=-6))
CURRENT_COINS = ["BTC", "ETH", "BNB", "SOL", "LINK", "XRP", "AVAX", "ZEC"]
# Universo curado: evita tokens apalancados (BTCUP/SOXLB/…) y memecoins
# sin historial útil que el screener masivo de Binance devuelve por volumen.
CANDIDATE_UNIVERSE = ["ADA", "TRX", "DOT", "LTC", "BCH", "UNI", "SUI",
                      "TON", "APT", "ARB", "OP", "NEAR", "ATOM", "XLM", "ETC",
                      "FIL", "INJ", "AAVE", "ALGO", "VET", "ICP", "HBAR", "QNT",
                      "RNDR", "FET", "TIA", "SEI"]
# Política del portfolio: meme coins quedan fuera del screener.
MEME_COINS = {"DOGE", "PEPE", "SHIB", "BONK", "WIF", "FLOKI", "MEME", "POPCAT"}
STABLES = {"USDC", "FDUSD", "TUSD", "USDP", "DAI", "PAX", "USDS", "PYUSD",
           "USDE", "USD1", "BFUSD", "XUSD", "USDT", "BUSD"}
MIN_VOLUME = 15_000_000  # filtro del screener; suficiente para órdenes de ~$12
ALLOW_FROM_DEFAULT = "2026-12-01"

_CANDIDATES_CACHE = {"ts": 0.0, "data": None, "error": None}
_ANALYSIS_CACHE = {}
_JOBS = {}
_JOBS_LOCK = threading.Lock()
_PIPELINE = None


def _pipeline(workspace):
    global _PIPELINE
    if _PIPELINE is None:
        path = Path(workspace) / "scripts" / "coin-replacement-pipeline.py"
        spec = importlib.util.spec_from_file_location("coin_replacement_pipeline", str(path))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _PIPELINE = module
    return _PIPELINE


def _binance(path, params=None, timeout=12):
    last = None
    for base in ("https://data-api.binance.vision", "https://api.binance.com"):
        try:
            response = requests.get(base + path, params=params or {}, timeout=timeout)
            if response.ok:
                return response.json()
            last = f"HTTP {response.status_code}"
        except Exception as exc:  # noqa: BLE001
            last = str(exc)
    raise RuntimeError(f"Binance no disponible: {last}")


def _rsi(closes, period=14):
    if len(closes) < period + 1:
        return 50.0
    deltas = [closes[i] - closes[i - 1] for i in range(-period, 0)]
    gains = sum(d for d in deltas if d > 0) / period
    losses = sum(-d for d in deltas if d < 0) / period or 1e-9
    return 100 - 100 / (1 + gains / losses)


def get_candidates(force=False):
    """Top 3 candidatas fuera del portfolio, con métricas y rationale."""
    now = time.time()
    if not force and _CANDIDATES_CACHE["data"] is not None and now - _CANDIDATES_CACHE["ts"] < 900:
        return _CANDIDATES_CACHE["data"], _CANDIDATES_CACHE["error"]

    try:
        tickers = _binance("/api/v3/ticker/24hr")
        wanted = {f"{c}USDT" for c in CANDIDATE_UNIVERSE
                  if c not in CURRENT_COINS and c not in MEME_COINS}
        pool = []
        for row in tickers:
            symbol = str(row.get("symbol") or "")
            if symbol not in wanted:
                continue
            coin = symbol[:-4]
            volume = float(row.get("quoteVolume") or 0)
            if volume < MIN_VOLUME:
                continue
            pool.append((coin, symbol, volume, float(row.get("lastPrice") or 0),
                         float(row.get("priceChangePercent") or 0)))
        pool.sort(key=lambda item: item[2], reverse=True)

        evaluated = []
        for coin, symbol, volume, ticker_price, change_24h in pool[:12]:
            try:
                klines = _binance("/api/v3/klines",
                                  {"symbol": symbol, "interval": "1d", "limit": 210})
                closes = [float(k[4]) for k in klines]
                highs = [float(k[2]) for k in klines]
                lows = [float(k[3]) for k in klines]
                price = closes[-1]
                ret_7d = (price / closes[-8] - 1) * 100 if len(closes) >= 8 else 0.0
                ret_30d = (price / closes[-31] - 1) * 100 if len(closes) >= 31 else 0.0
                sma50 = sum(closes[-50:]) / min(50, len(closes))
                sma200 = sum(closes[-200:]) / min(200, len(closes)) if len(closes) >= 200 else None
                atr_pct = (sum(highs[i] - lows[i] for i in range(-14, 0)) / 14 / price) * 100
                rsi = _rsi(closes)

                trend_up = sma200 is not None and price > sma50 > sma200
                reasons = []
                score = 0.0
                if ret_30d > 0:
                    score += 2
                    reasons.append(f"momento 30d +{ret_30d:.1f}%")
                else:
                    score -= 1
                    reasons.append(f"momento 30d {ret_30d:.1f}%")
                if trend_up:
                    score += 1
                    reasons.append("tendencia alcista (P>SMA50>SMA200)")
                else:
                    score -= 0.5
                    reasons.append("tendencia no confirmada")
                if 30 <= rsi <= 65:
                    score += 1
                    reasons.append(f"RSI {rsi:.0f} en rango")
                else:
                    score -= 0.5
                    reasons.append(f"RSI {rsi:.0f} fuera de rango")
                if atr_pct <= 6:
                    score += 1
                    reasons.append(f"ATR {atr_pct:.1f}% controlada")
                else:
                    score -= 0.5
                    reasons.append(f"ATR {atr_pct:.1f}% alta")
                score += min(volume / 1_000_000_000, 1.0)

                evaluated.append({
                    "symbol": coin, "pair": symbol, "price": round(price, 6),
                    "change_24h": round(change_24h, 2), "change_7d": round(ret_7d, 2),
                    "change_30d": round(ret_30d, 2), "rsi14": round(rsi, 1),
                    "atr_pct": round(atr_pct, 2), "volume_24h": round(volume),
                    "trend_up": trend_up, "score": round(score, 2),
                    "reasons": reasons,
                })
            except Exception:  # noqa: BLE001
                continue

        evaluated.sort(key=lambda item: item["score"], reverse=True)
        _CANDIDATES_CACHE.update({"ts": now, "data": evaluated[:3], "error": None})
    except Exception as exc:  # noqa: BLE001
        _CANDIDATES_CACHE.update({"ts": now, "data": [], "error": str(exc)})

    return _CANDIDATES_CACHE["data"], _CANDIDATES_CACHE["error"]


def _default_month():
    today = datetime.now(CST).date()
    return (today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")


def _guard():
    allow_from = os.environ.get("PERROBOTILLO_REPLACE_ALLOW_FROM", ALLOW_FROM_DEFAULT)
    try:
        allowed = datetime.now(CST).date() >= date.fromisoformat(allow_from)
    except ValueError:
        allowed = False
    test_mode = os.environ.get("PERROBOTILLO_REPLACE_TEST") == "1"
    return {
        "allowed": allowed or test_mode,
        "allow_from": allow_from,
        "test_mode": test_mode,
        "message": ("MODO PRUEBA: la aplicación corre en dry-run" if test_mode else
                    "Aplicación habilitada" if allowed else
                    f"Ejecución bloqueada hasta {allow_from} (se esperan resultados completos del mes anterior)"),
    }


def build_analysis(workspace, month, pipeline):
    data = json.loads((Path(workspace) / "crypto-bots" / "trade-history.json").read_text())
    pnl, counts = pipeline.pnl_by_coin(data, month)
    if not pnl:
        return None, "No hay trades del bot en ese mes"
    worst = min(pnl, key=pnl.get)
    candidates, cand_error = get_candidates()

    snapshot = {
        "month": month,
        "generated_at": datetime.now(CST).isoformat(),
        "worst": {"symbol": worst, "pnl": round(pnl[worst], 4), "legs": counts[worst]},
        "pnl_by_coin": {c: round(v, 4) for c, v in sorted(pnl.items())},
        "candidates": candidates,
        "candidate_error": cand_error,
        "guard": _guard(),
    }
    snapshot["id"] = hashlib.sha256(
        json.dumps(snapshot, sort_keys=True, default=str).encode()
    ).hexdigest()[:12]

    out = Path(workspace) / "crypto-bots" / "coin-replacement-analysis.json"
    tmp = out.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(snapshot, indent=2, default=str) + "\n")
    os.replace(tmp, out)
    return snapshot, None


def _job_view(job_id):
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        return dict(job) if job else None


def _run_job(workspace, job_id, snapshot, candidate, test_mode):
    pipeline = _pipeline(workspace)
    log_path = Path(workspace) / "logs" / f"coin-replacement-{job_id}.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    args = SimpleNamespace(
        candidate=candidate, old=snapshot["worst"]["symbol"], month=snapshot["month"],
        dry_run=test_mode, min_volume=MIN_VOLUME,
    )
    rc = 1
    try:
        with log_path.open("w") as handle:
            with contextlib.redirect_stdout(handle), contextlib.redirect_stderr(handle):
                rc = pipeline.apply(args)
    except Exception as exc:  # noqa: BLE001
        with log_path.open("a") as handle:
            handle.write(f"\nEXCEPCIÓN: {type(exc).__name__}: {exc}\n")
    with _JOBS_LOCK:
        job = _JOBS[job_id]
        job["status"] = "done" if rc == 0 else "failed"
        job["returncode"] = rc
        job["finished_at"] = datetime.now(CST).isoformat()
        job["log"] = log_path.read_text(errors="replace")[-8000:]


def register_routes(app, requires_auth, workspace):
    workspace = str(workspace)

    @app.route("/coin-replacement", endpoint="coin_replacement_home")
    @requires_auth
    def coin_replacement_home():
        return render_template("coin_replacement.html", default_month=_default_month(), guard=_guard())

    @app.route("/api/coin-replacement/analysis", endpoint="coin_replacement_analysis")
    @requires_auth
    def coin_replacement_analysis():
        month = request.args.get("month") or _default_month()
        if not re.fullmatch(r"\d{4}-\d{2}", month):
            return jsonify({"error": "month debe ser YYYY-MM"}), 400
        cached = _ANALYSIS_CACHE.get(month)
        if cached and time.time() - cached["ts"] < 300:
            return jsonify(cached["data"])
        try:
            snapshot, error = build_analysis(workspace, month, _pipeline(workspace))
        except Exception as exc:  # noqa: BLE001
            return jsonify({"error": str(exc)}), 500
        if error:
            return jsonify({"error": error}), 404
        _ANALYSIS_CACHE[month] = {"ts": time.time(), "data": snapshot}
        return jsonify(snapshot)

    @app.route("/api/coin-replacement/apply", methods=["POST"], endpoint="coin_replacement_apply")
    @requires_auth
    def coin_replacement_apply():
        payload = request.get_json(silent=True) or {}
        snapshot_id = str(payload.get("snapshot_id") or "")
        candidate = str(payload.get("candidate") or "").upper()
        confirmation = str(payload.get("confirmation") or "").upper()

        path = Path(workspace) / "crypto-bots" / "coin-replacement-analysis.json"
        if not path.exists():
            return jsonify({"error": "No hay análisis generado"}), 400
        snapshot = json.loads(path.read_text())
        if snapshot_id != snapshot.get("id"):
            return jsonify({"error": "El análisis cambió; vuelve a analizar"}), 409
        if candidate in MEME_COINS or candidate not in [c["symbol"] for c in snapshot.get("candidates", [])]:
            return jsonify({"error": "La candidata no está en el top 3 del análisis"}), 400
        if confirmation != candidate:
            return jsonify({"error": f"Escribe {candidate} para confirmar"}), 400

        guard = _guard()
        if not guard["allowed"]:
            return jsonify({"error": guard["message"], "guard": guard}), 403

        with _JOBS_LOCK:
            if any(job["status"] == "running" for job in _JOBS.values()):
                return jsonify({"error": "Ya hay una aplicación en curso"}), 409
            job_id = uuid.uuid4().hex[:8]
            _JOBS[job_id] = {
                "status": "running", "job_id": job_id, "candidate": candidate,
                "old": snapshot["worst"]["symbol"], "month": snapshot["month"],
                "test_mode": guard["test_mode"], "started_at": datetime.now(CST).isoformat(),
                "log": "",
            }

        thread = threading.Thread(
            target=_run_job, args=(workspace, job_id, snapshot, candidate, guard["test_mode"]),
            daemon=True,
        )
        thread.start()
        return jsonify({"job_id": job_id, "status": "running"}), 202

    @app.route("/api/coin-replacement/job/<job_id>", endpoint="coin_replacement_job")
    @requires_auth
    def coin_replacement_job(job_id):
        job = _job_view(job_id)
        if not job:
            return jsonify({"error": "job no encontrado"}), 404
        return jsonify(job)
