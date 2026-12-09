#!/usr/bin/env python3
"""
Verifica la paridad de features del modelo de outcome (modulador de tamano).

Compara la probabilidad `p` que calcula el WRAPPER en produccion (leyendo velas
1h por ccxt) contra la del PIPELINE DE ENTRENAMIENTO (velas 5m del CSV) para la
MISMA vela 1h. Si difieren, el validador esta viendo otras features que las que
vio el modelo al entrenar y su `p` no significa lo que dice.

Las 16 features deben coincidir exactas. La unica diferencia admisible es
dist_ema200: el wrapper pide 500 velas 1h y el entrenamiento uso el historial
completo, asi que la EMA200 arrastra un warm-up (~1.8e-05 en la feature,
~0.0014 en p).

Uso (desde la raiz del repo):
    venv/bin/python3 scripts/verify_outcome_model_parity.py --coin BTC

Exit 0 = paridad; exit 1 = desalineamiento.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'ml'))
sys.path.insert(0, str(ROOT / 'research'))

# El wrapper pide 500 velas 1h y el entrenamiento usó el historial completo:
# dist_ema200 arrastra ~1.8e-05 y eso mueve p ~0.0014 (verificado en #77).
# 1e-3 daba falso negativo en ese caso conocido.
TOL = 2e-3


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--coin', default='BTC')
    ap.add_argument('--limit', type=int, default=500,
                    help='velas 1h que pide el wrapper (debe igualar a outcome_probability)')
    args = ap.parse_args()

    import pandas as pd
    import ccxt
    import joblib
    import ml_validator_wrapper as w
    from train_outcome_model import build_samples

    meta_p = ROOT / 'ml' / 'outcome_features.json'
    model_p = ROOT / 'ml' / 'outcome_model.pkl'
    if not meta_p.exists() or not model_p.exists():
        print(f"❌ falta {meta_p} o {model_p}; regenera con:")
        print("   venv/bin/python3 research/train_outcome_model.py --save")
        return 1

    # --- features del pipeline de entrenamiento (CSV 5m) ---
    feat = build_samples(args.coin).dropna(subset=['y'])
    feat['btc_ret_24h'] = feat.index.map(build_samples('BTC')['ret_24h'])
    row = feat.iloc[-1]
    ts = feat.index[-1]

    # --- mismo bar 1h servido por un ccxt simulado ---
    def load_1h(coin):
        df = pd.read_csv(ROOT / 'backtest' / 'data' / f'{coin}_5m.csv',
                         parse_dates=['timestamp']).sort_values('timestamp').set_index('timestamp')
        h = df.resample('1h').agg({'open': 'first', 'high': 'max', 'low': 'min',
                                   'close': 'last', 'volume': 'sum'}).dropna()
        return h.loc[:ts].iloc[-args.limit:]

    h = load_1h(args.coin)
    bh = load_1h('BTC')

    class FakeBinance:
        def __init__(self, *a, **k):
            pass

        def fetch_ohlcv(self, symbol, timeframe='1h', limit=500):
            src = h if symbol.startswith(args.coin) else bh
            out = src[['open', 'high', 'low', 'close', 'volume']].tail(limit)
            return [[int(t.timestamp() * 1000), o, hi, lo, c, v]
                    for t, (o, hi, lo, c, v) in zip(out.index,
                                                   out.itertuples(index=False, name=None))]

    ccxt.binance = FakeBinance
    p_wrapper = w.outcome_probability(args.coin)

    # --- p del pipeline de entrenamiento sobre las mismas features ---
    meta = json.loads(meta_p.read_text())
    model = joblib.load(model_p)
    X = pd.DataFrame([[row.get(f, 0.0) for f in meta['features']]], columns=meta['features'])
    p_train = float(model.predict_proba(X.to_numpy())[0][1])

    if p_wrapper is None:
        print("❌ el wrapper no devolvio probabilidad")
        return 1

    diff = abs(p_wrapper - p_train)
    print(f"coin        = {args.coin}")
    print(f"vela 1h     = {ts}")
    print(f"p wrapper   = {p_wrapper:.6f}")
    print(f"p train     = {p_train:.6f}")
    print(f"diff        = {diff:.6f}  (tol {TOL})")
    if diff > TOL:
        print("❌ features desalineadas entre el wrapper y el entrenamiento")
        return 1
    print("✅ paridad de features correcta")
    return 0


if __name__ == '__main__':
    sys.exit(main())
