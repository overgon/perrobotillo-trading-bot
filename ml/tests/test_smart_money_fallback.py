#!/usr/bin/env python3
"""Verifica fail-soft del wrapper de smart money cuando falta el skill.

El skill de Binance Skill Hub (trading-signal) es externo: si no está
instalado, las features deben quedar neutrales y el refresh no fallar.
"""
import importlib.util
import os
import tempfile
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1] / "smart_money_signal.py"


def _load():
    spec = importlib.util.spec_from_file_location("sm_test", MODULE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_missing_skill_neutral():
    mod = _load()
    with tempfile.TemporaryDirectory() as tmp:
        mod.SKILL_DIR = os.path.join(tmp, "skills")
        mod.CACHE_FILE = os.path.join(tmp, "cache.json")
        features = mod.get_smart_money_features("BTC")
        assert features["smart_money_signal"] == 0, features
        assert features["smart_money_score"] == 0.0, features
        assert features["smart_money_count"] == 0, features
        assert features["confidence_boost"] == 0, features
    print("PASS: skill ausente -> features neutrales")


if __name__ == "__main__":
    test_missing_skill_neutral()