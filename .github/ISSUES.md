# 📋 Issues Tracker - Perrobotillo Trading Bot

**Última actualización:** 2026-12-14

---

## 🔥 Issues Activos

### #40 - 🐛 ML Risk Detector usa racha de pérdidas GLOBAL en lugar de por moneda
**Estado:** ✅ FIXED  
**Reportado:** 2026-05-21 11:45 CST  
**Fixeado:** 2026-05-21 11:50 CST  
**Labels:** `bug` `ml` `risk-detector` `fixed`  
**Archivo:** `.github/ISSUES/issue-40-ml-risk-detector-global-streak.md`

**Descripción:**
El ML Risk Detector evaluaba el riesgo usando la racha de pérdidas global (todas las monedas) en lugar de por moneda específica. SOL fue pausado injustamente por pérdidas de BTC/ETH/LINK.

**Solución:**
Agregar filtrado por símbolo antes de calcular features de riesgo en `ml/ml-drawdown-check.sh`.

**Resultado:**
- SOL: HIGH_RISK → LOW_RISK (71.5% confianza)
- Todas las monedas ahora evaluadas individualmente

---

### #1 - 🐛 Dashboard muestra LATERAL cuando el modo real es BEAR
**Estado:** ✅ FIXED  
**Reportado:** 2026-05-16 12:26 CST  
**Fixeado:** 2026-05-16 12:35 CST  
**Labels:** `bug` `dashboard` `fixed`  
**Commit:** 9c8e887

**Descripción:**
El dashboard mostraba incorrectamente `LATERAL` en el MARKET_MODE, aunque el auto-adjust strategy había actualizado el modo a `BEAR`.

**Causa Raíz:**
El parser de `dynamic-config.env` no manejaba el prefijo `export ` (formato bash script).

**Solución:**
Agregar `.replace('export ', '')` en el parser de `dashboard/app.py`.

**Prevención Futura:**
- [ ] Agregar test unitario para parser de config files
- [ ] Validar que dashboard y bot tengan mismo estado en watchdog
- [ ] Alerta si hay discrepancia > 5 minutos

---

### 🔶 #41 - 🌐 ngrok 20k/mes, seguridad de APIs y mantenimiento del dashboard
**Estado:** 🟡 IN PROGRESS
**Reportado:** 2026-12-14 14:30 CST
**Labels:** `enhancement` `security` `dashboard` `priority:high`
**Archivo:** `.github/ISSUES/issue-41-ngrok-traffic-security-dashboard.md`
**GitHub:** #101 — https://github.com/overgon/perrobotillo-trading-bot/issues/101

**Descripción:**
El plan free de ngrok limita a 20.000 requests HTTP/S al mes. Dos watchdogs
sondeaban la URL pública (cada 1 min y cada 30 min): 1.920 req/día ≈
57.600/mes, agotando el límite en ~10,4 días. La cuenta ya está bloqueada con
`ERR_NGROK_727` (2026-12-14) hasta la renovación.

También se encontraron APIs/datos sin auth (`/api/status`, `/api/portfolio`,
`/api/prices`, `/api/trades`, `/api/on-chain-gate`, catch-all
`/crypto-bots/<path>`, `POST /api/notify-tp`) y un servicio systemd en
crash-loop por usar un Python sin Flask.

**Solución:**
- Watchdogs con chequeo local (127.0.0.1:4040) y probe público 1/día rate-limited;
  sin reinicios por límite.
- Frontend: TP 5s→60s, ML 90s→600s, datos/precios 5min→10min, pausa de polls con pestaña oculta.
- `tp-notifications.json` devuelve 200 [] en vez de 404.
- `@requires_auth` en 8 rutas de datos; watchdog acepta 200/401; daily-report
  usa auth desde archivo 600 fuera del repo.

**Resultado:**
- Automatización: 0 req públicos (antes ~1.920/día).
- Endpoints de datos: 401 sin auth, 200 con auth (verificado).
- daily-report obtiene portfolio con auth (2.564,24 USDT).
- Límites plan free revisados (2026-12-14): solo HTTP/S 20k/mes alcanzado;
  transferencia 123MB/1GB, concurrencia 0/100, rate 0/4k/min. Ajuste extra:
  TP 60s / ML 600s / datos 10min.

**Pendientes:**
- Acceso remoto: decidido NO Cloudflare/Tailscale; verificación hasta restauración (ticket abierto).
- Fix unit systemd (ExecStart al venv); systemctl time out en esta sesión.
- Confirmar TP Monitor externo en POST /api/notify-tp.
- Kiosco 24/7: SSE/WebSocket o intervalos mayores.
- Recargar pestaña para aplicar el nuevo JS (60s/10min).
- Log duplicado / rotación; decidir si /atom es público.

---

### ✅ #102 - 🐛 Auditoría crítica 2026-12-16: ML fail-closed, frescura, idempotencia y CB Rule 1
**Estado:** ✅ FIXED
**Reportado:** 2026-12-16 (auditoría)
**Fixeado:** 2026-12-16
**Labels:** `bug` `fixed` `high-priority` `audit` `verified`
**Archivo:** `.github/ISSUES/issue-102-audit-critical-2026-12-16.md`
**GitHub:** #102 — https://github.com/overgon/perrobotillo-trading-bot/issues/102
**Commit:** f2de0ad — rama `fix/audit-critical-2026-12-16`

**Descripción:**
Auditoría completa del sistema (Binance Spot, Raspberry Pi 5, cron, dashboard) el 2026-12-16. Se arreglaron los issues críticos: ML validator sin gate de calidad/frescura y con fallback que aceptaba datos obsoletos; ML pipeline que guardaba modelos de baja calidad y fallaba con `TypeError`; órdenes no idempotentes ante retry/crash; CB Rule 1 que contaba pérdidas viejas después de un reset; y límite diario que leía solo el esquema antiguo `.loss`.

**Solución:**
- ML validator: gate `test_score>=0.55`/`samples>=200`, frescura 60 min, predict de una fila sin relleno, `ML_ALLOW_FALLBACK=0` por defecto.
- ML pipeline: correcciones `load_data`/`y` y rechazo de modelos de baja calidad antes de guardar.
- Órdenes: `clientOrderId` determinista + consulta previa por `origClientOrderId`; intent de compra por slot para sobrevivir al crash entre fill y estado.
- CB Rule 1: conteo en la ventana post-reset (`losses_24h`).
- Límite diario: lee `lossUSDT`/`loss_amount`/`loss` y toma el máximo absoluto.
- `scripts/refresh-ml-data.py`: features 5m con `timestamp`/`label` y escritura atómica.

**Resultado / Tests:**
- `test_cb_rule1.sh`: PASS (11 viejas + 1 nueva OK; 4 nuevas pausa 24h).
- `test_daily_limit.sh`: PASS (4 esquemas; emergency close/alerta).
- `test_order_idempotency.sh`: PASS (sell+buy, 1 POST, fill recuperado con mock 502).
- `test_buy_intent.sh`: PASS (ID/cantidad estables por slot).
- Retrain: BTC 0.6266, ETH 0.7065, BNB 0.7107, SOL 0.6866, XRP 0.6392 guardados; LINK/AVAX/ZEC rechazados por calidad.
- Refresh con red: BTC 65,672 filas / 227 columnas.

**Estado de medios (2026-12-16):** CB/token audit/logrotate fixed y testeados; LINK/AVAX/ZEC excluidas (retrain 0.284/0.371/0.388 < 0.55); BNB fresco 0.5926 (old pkl no versionado); quedan skill trading-signal/cosmético relabel. Commit `9c5be73`.

**Estado de menores (2026-12-16):** relabel/PYTHONPATH init files; trading-signal fail-soft/neutral con test; grid-status/backups/logs ignorados/untracked. Commit `7383c68`.

---

## 📊 Estadísticas

| Estado | Count |
|--------|-------|
| **Abiertos** | 3 |
| **En Progreso** | 1 |
| **Cerrados** | 3 |
| **Total** | 7 |

### Por Categoría
| Categoría | Count |
|-----------|-------|
| **Bugs** | 4 |
| **Features** | 0 |
| **Mejoras** | 3 |
| **Documentación** | 0 |

---

## 📝 Cómo Reportar un Issue

1. **Revisa issues existentes** - Busca si ya existe un issue similar
2. **Usa el template** - `.github/ISSUE_TEMPLATE/bug-report.md`
3. **Proporciona detalles** - Logs, screenshots, pasos para reproducir
4. **Etiqueta correctamente** - Usa labels apropiados
5. **Sigue el issue** - Responde a preguntas del equipo

---

## 🏷️ Labels Disponibles

| Label | Descripción |
|-------|-------------|
| `bug` | Algo no funciona correctamente |
| `dashboard` | Relacionado al dashboard web |
| `fixed` | Issue resuelto |
| `enhancement` | Mejora o feature request |
| `documentation` | Mejoras a documentación |
| `help wanted` | Se necesita ayuda |
| `priority:high` | Alta prioridad |
| `priority:critical` | Crítico, necesita atención inmediata |

---

## 🔄 Workflow de Issues

```
Reportado → Triaged → In Progress → Review → Fixed → Closed
```

### Estados:
1. **Reportado** - Issue nuevo, necesita revisión
2. **Triaged** - Revisado y etiquetado por el equipo
3. **In Progress** - Alguien está trabajando en ello
4. **Review** - Fix completado, necesita validación
5. **Fixed** - Fix mergeado a `main`
6. **Closed** - Issue cerrado (puede reabrirse si hay regresión)

---

## 📅 Historial de Issues

### Diciembre 2026
- **#41** - ngrok 20k/mes, seguridad de APIs y mantenimiento del dashboard 🔶 EN PROGRESO
- **#102** - Auditoría crítica 2026-12-16: ML fail-closed, frescura, idempotencia y CB Rule 1 ✅ FIXED

### Mayo 2026
- **#40** - ML Risk Detector usa racha GLOBAL ✅ FIXED
- **#1** - Dashboard MARKET_MODE incorrecto ✅ FIXED

---

<div align="center">

**🐕 Perrobotillo Trading Bot** - *"Nunca confiar, siempre verificar"*

[Crear Nuevo Issue](https://github.com/overgon/perrobotillo-trading-bot/issues/new/choose)

</div>
