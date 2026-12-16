# #102 - 🐛 Auditoría crítica 2026-12-16: ML fail-closed, frescura, idempotencia y CB Rule 1

**Estado:** ✅ FIXED
**Reportado:** 2026-12-16 (auditoría)
**Fixeado:** 2026-12-16
**Labels:** `bug` `fixed` `high-priority` `audit` `verified`
**Archivo:** `.github/ISSUES/issue-102-audit-critical-2026-12-16.md`
**GitHub:** #102 — https://github.com/overgon/perrobotillo-trading-bot/issues/102
**Commit:** f2de0ad — rama `fix/audit-critical-2026-12-16`

## Descripción

Auditoría completa del sistema Perrobotillo (Binance Spot, Raspberry Pi 5, cron y dashboard) el 2026-12-16. Se arreglaron de raíz los issues críticos:

- ML validator sin gate de calidad/frescura y con fallback que aceptaba datos obsoletos.
- ML pipeline que guardaba modelos de baja calidad y fallaba con `TypeError`.
- Órdenes no idempotentes ante retry/crash (riesgo de comprar/vender duplicado).
- CB Rule 1 que contaba pérdidas viejas después de un reset.
- Límite diario que leía solo el esquema antiguo `.loss`.

## Solución

- **ML validator** (`ml/ml_validator_wrapper.py`): gate `test_score >= 0.55` / `samples >= 200`, frescura <= 60 min, predict de una fila sin relleno de features, y `ML_ALLOW_FALLBACK=0` por defecto (fail-closed).
- **ML pipeline** (`ml/ml_pipeline_optimized.py`): correcciones `load_data` (`hist_n`) y `y.astype(int)`; rechazo de modelos con baja calidad antes de guardar.
- **Órdenes** (`crypto-trade-moneda-v3-slots.sh`): `clientOrderId` determinista + consulta previa por `origClientOrderId` para idempotencia en buy/sell; `get_or_create_buy_intent`/`clear_buy_intent` por slot para sobrevivir al crash entre el fill y la escritura del estado.
- **CB Rule 1** (`crypto-bots/global-circuit-breaker.sh`): conteo de pérdidas en la ventana post-reset (`losses_24h`), no la ventana completa.
- **Límite diario**: lee `lossUSDT` (negativo), `loss_amount` y `loss` (positivos, esquemas antiguos) y toma el máximo absoluto.
- **Refresh** (`scripts/refresh-ml-data.py`): features 5m con `timestamp`/`label` (lookforward 12, threshold 0.003), escritura atómica y `--skip-fetch`/`--full`.

## Resultado / Tests

- `test_cb_rule1.sh`: PASS (11 pérdidas viejas + 1 nueva → OK; 4 nuevas tras reset → pausa 24h, `losses_24h=4`, `losses_24h_full=14`).
- `test_daily_limit.sh`: PASS (4 esquemas; emergency close y alerta).
- `test_order_idempotency.sh`: PASS (sell y buy; 1 POST cada uno, fill recuperado con mock 502).
- `test_buy_intent.sh`: PASS (ID/cantidad estables por slot, limpieza).
- `bash -n` / `py_compile`: OK en todos los archivos tocados.
- Retrain 2026-12-16: BTC 0.6266 (19,988 muestras), ETH 0.7065, BNB 0.7107, SOL 0.6866, XRP 0.6392 guardados; LINK 0.284, AVAX 0.353, ZEC 0.388 rechazados por el gate (artefactos viejos conservados).
- Wrapper con CB activo: bloquea por pausa; con CB movido: BTC `Aprobado:✅ SÍ`, 71.1%, LONG, 1.85%, accuracy 72.14%.
- Refresh con red: BTC 65,672 filas / 227 columnas, con `timestamp`/`label`.

## Pendientes (medios, no bloqueantes)

- CB: umbral de 6 pérdidas/24h dispara pausas por "patas" de 3 slots en 15 s; candidato a umbral monetario (−25 USDT) o ventana más larga.
- LINK/AVAX/ZEC: modelos rechazados por calidad (60 muestras); requieren más datos/retrain o exclusión del gate.
- `logs/dashboard-stderr.log` 90M (root) y `logs/notify.log` 46M; falta `logs/logrotate.conf` (cron lo referencia).
- `research/relabel_features.py` / refresh: `PYTHONPATH`/`__init__` cosmético; runtime OK.
- Warnings del refresh: skill `trading-signal` inexistente y cache de token audit corrupta (`Extra data: line 618 column 2`); no bloquean.
- `dashboard/grid-status.json` y backups/logs quedaron fuera del commit (generados/no versionar).

## Nota

Los cambios están en la rama `fix/audit-critical-2026-12-16` y el commit `f2de0ad`. Pendiente de PR/merge a `main` según el flujo del repo.