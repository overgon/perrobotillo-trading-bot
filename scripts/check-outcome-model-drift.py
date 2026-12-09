#!/usr/bin/env python3
"""Vigilancia de degradacion del modelo de outcome (issue #77).

Lee la telemetria de logs/ml-rejections.csv (sin header:
timestamp,symbol,signal,confidence,outcome_p,reason) de los ultimos 7 dias y
verifica que la distribucion de p siga siendo sana. Tambien exige que el AUC
pooled del modelo guardado siga por encima del umbral con el que se integró.

Exit 0 = sano; exit 1 = degradacion / telemetria insuficiente.
"""
import csv
import datetime as dt
import json
import statistics
import sys
from pathlib import Path

WS = Path('/home/overgon/.openclaw/workspace')
CSV = WS / 'logs' / 'ml-rejections.csv'
META = WS / 'ml' / 'outcome_features.json'
DAYS = 7
MIN_AUC = 0.55
MIN_SAMPLES = 30

cutoff = (dt.datetime.now() - dt.timedelta(days=DAYS)).isoformat()
rows = []
if CSV.exists():
    with CSV.open(newline='') as f:
        rows = [r for r in csv.reader(f) if r and r[0] >= cutoff]

ps = []
for r in rows:
    if len(r) > 5:
        try:
            ps.append(float(r[5]))
        except ValueError:
            pass

summary = {'samples': len(ps), 'window_days': DAYS}
if not ps:
    print('❌ sin muestras de outcome p en los ultimos 7 dias', file=sys.stderr)
    sys.exit(1)

summary['p_min'] = round(min(ps), 4)
summary['p_mean'] = round(statistics.mean(ps), 4)
summary['p_max'] = round(max(ps), 4)
summary['p_std'] = round(statistics.pstdev(ps), 4) if len(ps) > 1 else 0.0
summary['buckets'] = {
    '<0.4': sum(1 for p in ps if p < 0.4),
    '0.4-0.6': sum(1 for p in ps if 0.4 <= p < 0.6),
    '>=0.6': sum(1 for p in ps if p >= 0.6),
}

auc = None
if META.exists():
    auc = float(json.loads(META.read_text()).get('pooled_auc') or 0.0)
summary['pooled_auc'] = round(auc, 4) if auc is not None else None

problems = []
if len(ps) < MIN_SAMPLES:
    problems.append(f'pocas muestras ({len(ps)} < {MIN_SAMPLES})')
if summary['p_std'] < 0.01:
    problems.append('p sin dispersion (modelo probablemente ciego)')
if not 0.25 <= summary['p_mean'] <= 0.75:
    problems.append(f'p medio fuera de rango ({summary["p_mean"]})')
if auc is None or auc < MIN_AUC:
    problems.append(f'AUC pooled {auc} < {MIN_AUC}')

print(json.dumps(summary, sort_keys=True))
if problems:
    for p in problems:
        print(f'❌ {p}', file=sys.stderr)
    sys.exit(1)
print('✅ outcome model sano')
