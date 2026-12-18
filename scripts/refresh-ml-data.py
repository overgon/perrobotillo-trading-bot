#!/usr/bin/env python3
# ════════════════════════════════════════════════════════
# 🐕 PERROBOTILLO - REFRESH DE DATOS Y FEATURES
# ════════════════════════════════════════════════════════
# Descarga velas 5m nuevas desde Binance y regenera los CSVs de features
# con una columna `timestamp`. Sin esto el ML validator bloquea por
# frescura y el auto-retrain falla en vez de entrenar con datos viejos.
#
# Uso:
#   venv/bin/python3 scripts/refresh-ml-data.py
#   venv/bin/python3 scripts/refresh-ml-data.py --coins BTC,ETH
#   venv/bin/python3 scripts/refresh-ml-data.py --full
#
# Cron sugerido (hourly, antes del retrain semanal):
#   5 * * * * cd /home/overgon/.openclaw/workspace && \
#     venv/bin/python3 scripts/refresh-ml-data.py >> logs/refresh-ml-data.log 2>&1
# ════════════════════════════════════════════════════════

import os
import sys
import time
import argparse
from pathlib import Path
from datetime import datetime, timezone

import pandas as pd
import numpy as np

WORKSPACE = Path(os.path.expanduser('~/.openclaw/workspace'))
DATA_DIR = WORKSPACE / 'backtest' / 'data'
FEATURES_DIR = WORKSPACE / 'ml' / 'features'
COINS = ["BTC", "ETH", "BNB", "SOL", "LINK", "XRP", "AVAX", "ZEC"]
TIMEFRAME = '5m'
CANDLE_MS = 5 * 60 * 1000
LABEL_LOOKFORWARD = 12   # 1h en velas de 5m
LABEL_THRESHOLD = 0.003     # 0.3%


def log(msg: str) -> None:
    print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}", flush=True)


def atomic_write_csv(df: pd.DataFrame, path: Path) -> None:
    """Escribir CSV sin dejar a medio camino si el proceso muere."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    df.to_csv(tmp, index=False)
    os.replace(tmp, path)


def read_data(coin: str) -> pd.DataFrame:
    path = DATA_DIR / f'{coin}_5m.csv'
    if not path.exists():
        return pd.DataFrame(columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
    df = pd.read_csv(path)
    if 'timestamp' not in df.columns:
        raise ValueError(f'{path} no tiene columna timestamp')
    df['timestamp'] = pd.to_datetime(df['timestamp'], errors='coerce')
    df = df.dropna(subset=['timestamp']).sort_values('timestamp')
    df = df.drop_duplicates(subset=['timestamp'], keep='last')
    return df.reset_index(drop=True)


def fetch_new_candles(coin: str, last_ts: pd.Timestamp | None) -> pd.DataFrame:
    """Descarga velas desde `last_ts` (excluyendo la última completa) hasta ahora."""
    import ccxt

    exchange = ccxt.binance({'enableRateLimit': True, 'timeout': 30000})
    since_ms = int(last_ts.timestamp() * 1000) if last_ts is not None else None
    now_ms = exchange.milliseconds()
    rows: list[list] = []

    # Si no hay histórico local, bajar 90 días para tener contexto.
    if since_ms is None:
        since_ms = now_ms - 90 * 24 * 60 * 60 * 1000

    while True:
        batch = exchange.fetch_ohlcv(f'{coin}/USDT', timeframe=TIMEFRAME, since=since_ms, limit=1000)
        if not batch:
            break
        rows.extend(batch)
        last_batch_ts = batch[-1][0]
        since_ms = last_batch_ts + 1
        if len(batch) < 1000 or since_ms >= now_ms:
            break
        time.sleep(max(0.1, exchange.rateLimit / 1000))

    if not rows:
        return pd.DataFrame(columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])

    df = pd.DataFrame(rows, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
    df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms', utc=True).dt.tz_localize(None)
    # Descartar la vela 5m en curso (incompleta): el bot no debe operar sobre
    # un candle que aún no cerró.
    complete_before = pd.Timestamp.now(tz=timezone.utc).tz_localize(None) - pd.Timedelta(minutes=5)
    df = df[df['timestamp'] <= complete_before]
    df = df.drop_duplicates(subset=['timestamp'], keep='last').sort_values('timestamp')
    return df.reset_index(drop=True)


def regenerate_features(coin: str) -> int:
    """Regenera ml/features/{coin}_features.csv con timestamp."""
    sys.path.insert(0, str(WORKSPACE / 'ml'))
    from feature_engine import FeatureEngineer

    data_file = DATA_DIR / f'{coin}_5m.csv'
    if not data_file.exists():
        raise FileNotFoundError(data_file)

    df = pd.read_csv(data_file, index_col='timestamp', parse_dates=True)
    df = df[~df.index.duplicated(keep='last')].sort_index()
    if len(df) < 100:
        raise ValueError(f'{coin}: solo {len(df)} velas, insuficiente para features')

    engineer = FeatureEngineer()
    feats = engineer.generate_all_features(df, coin)

    # El engine conserva el índice DatetimeIndex; asegurar timestamp explícito.
    if isinstance(feats.index, pd.DatetimeIndex):
        feats = feats.reset_index()
    elif 'timestamp' not in feats.columns:
        if len(feats) == len(df):
            feats = feats.copy()
            feats.insert(0, 'timestamp', df.index)
        else:
            raise ValueError(f'{coin}: no se pudo alinear timestamp con features')

    cols = ['timestamp'] + [c for c in feats.columns if c != 'timestamp']
    feats = feats[cols]

    # Label de objetivo: mismo criterio que research/relabel_features.py
    # (lookforward=12, threshold=0.3%). Las últimas 12 filas quedan con label
    # NaN (sin futuro) para que el predictivo use la vela más reciente; el
    # train las descarta por ~np.isnan(label).
    future_return = feats['close'].shift(-LABEL_LOOKFORWARD) / feats['close'] - 1
    labels = np.where(
        future_return > LABEL_THRESHOLD, 1,
        np.where(future_return < -LABEL_THRESHOLD, 2, 0)
    ).astype(float)
    labels[-LABEL_LOOKFORWARD:] = np.nan
    feats['label'] = labels

    atomic_write_csv(feats, FEATURES_DIR / f'{coin}_features.csv')
    return len(feats)


def main() -> int:
    parser = argparse.ArgumentParser(description='Refresca OHLCV 5m y features de Perrobotillo')
    parser.add_argument('--coins', default=','.join(COINS), help='Comas separadas (default: todas)')
    parser.add_argument('--full', action='store_true', help='Regenerar features aunque los datos no hayan cambiado')
    parser.add_argument('--skip-fetch', action='store_true', help='No descargar velas; solo regenerar features')
    args = parser.parse_args()

    coins = [c.strip().upper() for c in args.coins.split(',') if c.strip()]
    FEATURES_DIR.mkdir(parents=True, exist_ok=True)
    failures = []

    for coin in coins:
        try:
            log(f'=== {coin} ===')
            data_file = DATA_DIR / f'{coin}_5m.csv'
            old_df = read_data(coin) if data_file.exists() else pd.DataFrame()
            last_ts = old_df['timestamp'].iloc[-1] if len(old_df) else None

            if not args.skip_fetch:
                new_df = fetch_new_candles(coin, last_ts)
                if len(new_df):
                    combined = pd.concat([old_df, new_df], ignore_index=True)
                    combined = (combined.drop_duplicates(subset=['timestamp'], keep='last')
                                     .sort_values('timestamp')
                                     .reset_index(drop=True))
                    atomic_write_csv(combined, data_file)
                    log(f'{coin}: +{len(new_df)} velas nuevas (total {len(combined)})')
                else:
                    log(f'{coin}: sin velas nuevas')
            else:
                log(f'{coin}: --skip-fetch, usando datos locales')

            # Regenerar features si hubo datos nuevos o --full, o si el CSV
            # de features no tiene timestamp / está más viejo que los datos.
            feature_file = FEATURES_DIR / f'{coin}_features.csv'
            need_features = args.full or not feature_file.exists()
            if not need_features and len(old_df):
                try:
                    feats_head = pd.read_csv(feature_file, nrows=0)
                    if 'timestamp' not in feats_head.columns:
                        need_features = True
                    else:
                        last_feat = pd.read_csv(feature_file, usecols=['timestamp'])['timestamp'].iloc[-1]
                        last_feat = pd.to_datetime(last_feat, errors='coerce')
                        data_last = pd.to_datetime(old_df['timestamp'].iloc[-1], errors='coerce')
                        need_features = pd.isna(last_feat) or last_feat < data_last
                except Exception:
                    need_features = True

            if need_features:
                n = regenerate_features(coin)
                log(f'{coin}: features regeneradas ({n} filas, con timestamp)')
            else:
                log(f'{coin}: features al día')

        except Exception as exc:
            log(f'❌ {coin}: {exc}')
            failures.append(coin)

    if failures:
        log(f'❌ Terminado con fallos: {", ".join(failures)}')
        return 1
    log('✅ Refresh completado')
    return 0


if __name__ == '__main__':
    sys.exit(main())