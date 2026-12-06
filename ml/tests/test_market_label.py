"""Pruebas de la regla de etiquetado LATERAL_BULL.

El bug original: un rebote de 1h en un mercado bajista (RSI 40-70, banda
superior de Bollinger) se etiquetaba LATERAL_BULL, y el ensemble podía
override un modo BEAR/VOLATILE_BEAR a LATERAL_BULL.
"""
import importlib.util
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "market_classifier", ROOT / "ml" / "market-classifier.py"
)
MC = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MC)


def row(**overrides):
    base = {
        "price_trend": 0.0,
        "rsi": 50.0,
        "ema_cross": 0.0,
        "bb_position": 0.5,
    }
    base.update(overrides)
    return pd.DataFrame([base])


def label(**overrides):
    return MC.label_market_mode(row(**overrides))[0]


def test_lateral_bull_requires_positive_ema_cross():
    # Rebote alcista de 1h pero con EMA bajista: no es LATERAL_BULL.
    assert label(price_trend=0.01, rsi=50, ema_cross=-0.001, bb_position=0.5) == "LATERAL"
    # Misma forma con EMA alcista: sí es LATERAL_BULL.
    assert label(price_trend=0.01, rsi=50, ema_cross=0.001, bb_position=0.5) == "LATERAL_BULL"


def test_lateral_bull_requires_positive_trend():
    # EMA alcista pero tendencia bajista: no es LATERAL_BULL.
    assert label(price_trend=-0.01, rsi=50, ema_cross=0.001, bb_position=0.5) == "LATERAL"


def test_lateral_bull_requires_mid_band_and_rsi():
    assert label(price_trend=0.01, rsi=35, ema_cross=0.001, bb_position=0.5) == "LATERAL"
    assert label(price_trend=0.01, rsi=50, ema_cross=0.001, bb_position=0.2) == "LATERAL"


def test_bear_and_bull_rules_unchanged():
    assert label(price_trend=-0.03, rsi=20, ema_cross=-0.01) == "BEAR"
    assert label(price_trend=0.03, rsi=60, ema_cross=0.01) == "BULL"


def test_bounce_in_downtrend_is_neutral():
    # El caso exacto del incidente: precio sube, pero el EMA cruza a la baja.
    assert label(price_trend=0.012, rsi=48, ema_cross=-0.002, bb_position=0.55) == "LATERAL"