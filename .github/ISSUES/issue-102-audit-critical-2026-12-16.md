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

## Estado de medios (2026-12-16)

- **CB Rule 1/3 con filtro monetario**: Rule 1 pausa 24h con 6+ losses o 4-5 losses con >= $25/24h; Rule 3 pausa 4h con 2+ losses/1h y >= $25/1h. 4 losses pequeñas (< $25) ya no pausan. `test_cb_rule1.sh` extendido a 5 casos (small OK, large 24h, hard 6 24h, hourly 4h, old+1 OK) → PASS.
- **Token audit cache**: `cache_audit` respalda el cache corrupto a `.corrupt.<ts>` y escribe atómicamente (temp + os.replace). `ml/tests/test_token_audit_cache.py` PASS. El cache real corrupto se respaldó en /tmp y se reinició vacío.
- **Logrotate**: config desplegada con state local (`-s .../logrotate.state`); cron/housekeeping/restore actualizados. Rotación forzada: dashboard-stderr 91M -> 255B + .gz 746K; notify 46M -> 0B + .gz 2.19M.
- **Auto-retrain**: guard anti-regresión (backup/restaurar), filtro `RETRAIN_COINS`, exclusión por defecto LINK/AVAX,ZEC. Retrain con datos frescos (2,008 samples): LINK 0.284, AVAX 0.371, ZEC 0.388 < 0.55; gate rechazó y se conservaron los artefactos viejos de 60 muestras. Corregido el resumen final en el caso todo-skip (NameError). Dry-run: 0 reentrenados, 1 saltado, 0 fallidos, exit 0.
- **BNB**: el rerun dejó el modelo fresco 0.5926/15,795; el pkl 0.7107/1814 anterior no estaba versionado (los .pkl no están en git), no recoverable. El guard compara contra el modelo actual para futuros reruns. BTC/ETH metadata actualizados.
- **Queda / no bloqueantes**: skill `trading-signal` ausente (warning del refresh); relabel/PYTHONPATH cosmético (runtime OK); CB global sigue pausado hasta 2026-12-17 10:20:01 (el nuevo filtro no lo desactiva).
- Commit de medios: `9c5be73`; este commit actualiza el tracker.

### Menores (2026-12-16)

- **relabel/PYTHONPATH**: añadidos `ml/__init__.py`/`research/__init__.py`; `python -m research.relabel_features --help`/imports OK; cosmético resuelto.
- **trading-signal**: skill externo no instalado; `ml/smart_money_signal.py` detecta el CLI faltante y devuelve neutrales con warning "skill no instalado"; test `ml/tests/test_smart_money_fallback.py` PASS. Para activar las features hay que instalar el skill de Binance Skill Hub; el refresh no falla y quedan neutrales.
- **grid-status/backups/logs**: `.gitignore` para `*.bak-*`/`jesse.log.*`/grid-status; `dashboard/grid-status.json` untracked (archivo local intacto; cron/start regenera). Generated/no versionar.
- **Tests**: smart money fallback PASS; relabel/refresh help/imports OK; py_compile/bash -n OK.
- **Queda**: skill externo para smart money (neutral hasta instalarlo); `dashboard/NGROK-TRAFFIC.md` (doc #41) fuera de #102.
- Commit de menores: `7383c68`; este commit actualiza el tracker.

## Nota

Los cambios están en la rama `fix/audit-critical-2026-12-16` y el commit `f2de0ad`. Pendiente de PR/merge a `main` según el flujo del repo.