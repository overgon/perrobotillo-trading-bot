#!/usr/bin/env python3
"""Test: cache de token audit tolera JSON corrupto y escribe de forma atómica."""
import hashlib
import importlib.util
import json
import os
import tempfile
from pathlib import Path


def load_module():
    path = Path(__file__).resolve().parents[2] / "ml" / "token_audit_gate.py"
    spec = importlib.util.spec_from_file_location("token_audit_gate", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_corrupt_cache_is_backed_up_and_replaced():
    mod = load_module()
    with tempfile.TemporaryDirectory() as tmp:
        cache_path = os.path.join(tmp, "token_audit_cache.json")
        mod.CACHE_FILE = cache_path

        # JSON inválido: dos objetos concatenados (el síntoma "Extra data").
        with open(cache_path, "w") as f:
            f.write('{"a": 1}{"b": 2}')

        contract = "0x" + "11" * 32
        full_response = {
            "code": "000000",
            "data": {"has_result": True, "risk_level_num": 1, "riskLevelEnum": "LOW"},
        }
        mod.cache_audit(contract, full_response)

        with open(cache_path) as f:
            cache = json.load(f)
        assert isinstance(cache, dict), "el cache debe ser un objeto JSON"
        assert len(cache) == 1, "el cache debe reiniciarse con la nueva entrada"

        key = hashlib.md5(contract.lower().encode()).hexdigest()
        assert key in cache, "falta la entrada nueva"
        assert cache[key]["data"] == full_response

        backups = [p for p in os.listdir(tmp) if p.startswith("token_audit_cache.json.corrupt.")]
        assert backups, "el cache corrupto no fue respaldado"

        # La lectura devuelve el data interno que espera check_token_audit().
        cached = mod.load_cached_audit(contract)
        assert cached == full_response["data"], f"cache inválido: {cached!r}"


if __name__ == "__main__":
    test_corrupt_cache_is_backed_up_and_replaced()
    print("PASS: token audit cache corrupto -> backup + escritura atómica")
