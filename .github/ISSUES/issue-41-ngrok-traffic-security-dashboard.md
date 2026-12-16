# #41 - 🌐 ngrok 20k/mes, seguridad de APIs y mantenimiento del dashboard

**Estado:** 🟡 IN PROGRESS
**Reportado:** 2026-12-14 14:30 CST
**Labels:** `enhancement` `security` `dashboard` `priority:high`
**Archivo:** `.github/ISSUES/issue-41-ngrok-traffic-security-dashboard.md`  
**GitHub:** #101 — https://github.com/overgon/perrobotillo-trading-bot/issues/101

---

## 📋 Descripción

- ngrok plan free: **20.000 requests a endpoints HTTP/S al mes**.
- Dos watchdogs sondeaban la URL pública: `dashboard/watchdog.sh` cada 1 min
  (1.440/día) y `scripts/live-watchdog.sh` cada 30 min (480/día) →
  **1.920 req/día ≈ 57.600/mes**; el límite se agotaba en ~10,4 días.
- La cuenta ya está bloqueada: la URL pública devuelve **403 `ERR_NGROK_727`**
  ("límite mensual de requests alcanzado") desde el 2026-12-14. Hasta la
  renovación del ciclo de facturación no hay tráfico público por ngrok.
- Hallazgos adicionales:
  - `/api/status`, `/api/portfolio`, `/api/prices`, `/api/trades`,
    `/api/on-chain-gate`, el catch-all `/crypto-bots/<path:filename>` y el
    `POST /api/notify-tp` no exigían autenticación: cualquiera con la URL podía
    leer datos o descargar archivos de `crypto-bots/`.
  - `perrobotillo-dashboard.service` está en crash-loop: usa un Python sin
    Flask (`ModuleNotFoundError: flask`). El dashboard real corre manual con el
    venv y lo gestiona el watchdog.
  - El polling del frontend (TP cada 5 s con cache-buster) generaba hasta
    ~17.280 req/día si la pestaña estaba abierta.

---

## ✅ Cambios aplicados

### 1. Tráfico ngrok
- `dashboard/watchdog.sh`: chequeo normal por **API local del agente**
  (`127.0.0.1:4040/api/tunnels`) + proceso → **0 req públicos**. Probe público
  1/día, rate-limited, para detectar `ERR_NGROK_727`/502; no reinicia por
  límite; avisa y escribe `/tmp/ngrok-limit-hit`.
- `scripts/live-watchdog.sh`: chequeo local + marca de límite; alerta
  "límite alcanzado" en vez de dar ngrok por bien.
- `dashboard/app.py`: `/crypto-bots/tp-notifications.json` devuelve **200 `[]`**
  si el archivo aún no existe (antes 404 en cada sondeo).
- `dashboard/static/js/app.js`: TP 5s→**60s**, ML risk 90s→**600s** (10 min),
  datos/precios 5min→10min, y todos los polls se pausan si `document.hidden`
  (refresco al volver a visible). Segunda pasada con los límites reales del
  plan free para dejar margen.
- `dashboard/NGROK-TRAFFIC.md` (documentación del cálculo y estado).

### 2. Seguridad de APIs (aplicado)
- `@requires_auth` en: `/api/portfolio`, `/api/status`, `/api/on-chain-gate`,
  `/api/prices`, `/api/trades`, catch-all `/crypto-bots/<path:filename>`,
  `POST /api/notify-tp` y `POST /crypto-bots/tp-notifications.json`.
- `dashboard/watchdog.sh`: `check_dashboard` acepta **200 o 401** (401 = servidor
  up y pidió auth, normal tras proteger la API).
- `scripts/daily-report.py`: auth Basic desde
  `/home/overgon/.config/perrobotillo/dashboard-auth` (600, fuera del repo) para
  `/api/portfolio`; si falla, mantiene el fallback a snapshots.
- `/atom` y `/api/atom/*` quedan públicos (página demo separada).

---

## 🔒 Pendientes / observaciones

- [x] **Acceso remoto (decidido 2026-12-14):** NO se implementará Cloudflare
  ni Tailscale. Se confía en la reducción de polling (0 req automáticos +
  1 probe/día + pausa por visibilidad). Ticket abierto para verificar hasta que
  se restablezca el límite; si la verificación falla, se reevalúa.
- [ ] **Fix systemd:** cambiar `ExecStart` del unit al venv
  (`/home/overgon/work/perrobotillo-trading-bot/venv/bin/python3 -B app.py`) y
  validar. `systemctl disable/stop/restart` time out (manager no responde) y el
  unit es root-owned; aplicar con acceso root/otra vía. Mientras tanto, el
  dashboard corre manual (venv) y lo maneja el watchdog.
- [ ] **TP Monitor externo:** confirmar si consume `POST /api/notify-tp`; si sí,
  debe enviar Basic auth. No encontré callers en el repo ni en `/tmp/dashboard.log`.
- [ ] **Kiosco 24/7:** con la pestaña visible 24/7 el polling seguiría consumiendo
  cuota. Para pantalla siempre encendida, usar SSE/WebSocket o intervalos mayores.
  La pausa por visibilidad cubre segundo plano/pestaña oculta.
- [ ] **Recargar pestaña:** la pestaña abierta conserva el JS viejo (poll 5s)
  hasta recargar; el nuevo JS (60s/10min) se aplica al recargar.
- [ ] **Log duplicado:** `dashboard-watchdog.log` ~22 MB por duplicación
  stdout+cron. Considerar logrotate o quitar el `>>` del cron (el script ya
  escribe su log).
- [ ] **`/atom` público:** decidir si la página demo debe ser privada también.

---

## 🚦 Decisión y verificación (2026-12-14)

- **Decisión:** no se implementa Cloudflare Tunnel ni Tailscale. Con los límites
  reales, el único tope alcanzado es requests HTTP/S (20k/mes); transferencia,
  concurrencia y rate tienen margen. La reducción de polling (automation 0,
  1 probe/día, pausa por visibilidad; ahora TP 60s / 10min) debería ser
  suficiente para uso intermitente. Kiosco 24/7 sigue siendo el caso límite.
- **Ticket abierto a propósito:** se verificará hasta que se restablezca el
  límite mensual de ngrok.
- **Criterios de verificación:**
  - Tras la renovación, la URL pública debe responder 200/401 (no 727).
  - Consumo en dashboard.ngrok.com sin picos; los chequeos del watchdog deben
    seguir siendo locales (sin probes públicos fuera del diario).
  - Si el consumo se acelera o la URL no vuelve, reevaluar acceso remoto.

---

## 📊 Límites plan free (2026-12-14)

Según `dashboard.ngrok.com/billing` (requests HTTP/S 20k/20k alcanzado):

| Concepto | Uso / Límite | Estado |
|---|---|---|
| Requests HTTP/S endpoints/mes | 20k / 20k | **Limit Reached** |
| Transferencia out/mes | 122,99 MB / 1 GB | Good |
| Conexiones concurrentes | 0 / 100 | Good |
| HTTP/S connections por min | 0 / 4k | Good |
| Online endpoints | 1 / Unlimited | Good |
| Concurrent agents | 1 / 3 | Good |
| Tunnels por sesión | 1 / 3 (33%) | Good |
| Domains personalizados | 0 / 0 | Limit Reached (el free no incluye dominio custom) |

- El único tope alcanzado es **requests HTTP/S (20k/mes)**. Ancho de banda
  (123 MB/1 GB), concurrencia (100), rate (4k/min) y endpoints (1) están holgados.
- Reset: inicio de cada mes en UTC. Próximo: **2027-01-01 00:00 UTC**
  (2026-12-31 18:00 CST).
- Presupuesto: 20k/mes ≈ 667/día. Automatización: 0 + probe 1/día (~30/mes).
  Pestaña visible con TP 60s y datos/precios/ML 10min: ~1.870 req/día si nunca
  se oculta; ~624/día a 8 h/día; ~312/día a 4 h/día. Visitas manuales:
  ~8-10 req por carga.
- Uso intermitente (≤4 h/día visible) queda por debajo de 20k incluyendo
  visitas manuales. Kiosco 24/7 seguiría consumiendo ~56k/mes: requiere
  SSE/WebSocket, intervalos mayores o plan de pago.

---

## 🧪 Verificación

- `python3 -m py_compile dashboard/app.py scripts/daily-report.py` y
  `bash -n dashboard/watchdog.sh`: OK.
- Endpoints de datos: **sin auth 401**, con auth **200**
  (`/api/status`, `/api/portfolio`, `/api/prices`, `/api/trades`,
  `/api/on-chain-gate`, `/crypto-bots/tp-notifications.json`, `/`).
- `POST /api/notify-tp` sin auth → 401 (no escribe notificaciones).
- `scripts/daily-report.py`: `get_dashboard_auth()` OK y
  `get_portfolio_total()` devuelve 2.564,24 USDT / 50.810,42 MXN con auth.
- Watchdog: "Dashboard ONLINE" con 401 aceptado; live-watchdog sin cambios
  (estado `ngrok_limit`).
- Navegador LAN (192.168.3.118) recibe **200** en
  `/crypto-bots/tp-notifications.json` (envía credenciales Basic cacheadas).

---

## 📝 Archivos modificados

| Archivo | Cambios |
|---|---|
| `dashboard/app.py` | `@requires_auth` en 8 rutas; `tp-notifications.json` devuelve `[]` 200 |
| `dashboard/watchdog.sh` | chequeo local, probe público 1/día, `check_dashboard` 200/401, aviso de límite |
| `scripts/live-watchdog.sh` | chequeo local + marca `/tmp/ngrok-limit-hit` |
| `dashboard/static/js/app.js` | TP 60s, ML 600s, datos/precios 10min, pausa por visibilidad |
| `scripts/daily-report.py` | auth Basic desde archivo 600 |
| `dashboard/NGROK-TRAFFIC.md` | doc de tráfico/estado |
| `/home/overgon/.config/perrobotillo/dashboard-auth` | credencial 600 (fuera del repo) |

---

## ✅ Checklist

- [x] Ticket creado en GitHub #101
- [x] Optimización de tráfico ngrok (watchdogs locales + probe diario)
- [x] Reducción de polling del frontend (60s/10min + pausa visibilidad)
- [x] `tp-notifications.json` 200 `[]` (sin 404)
- [x] Protección de APIs/datos y consumidores locales
- [x] (decidido) No Cloudflare/Tailscale; verificación hasta restauración
- [ ] Verificación tras restauración: URL sin 727 y consumo estable
- [ ] Fix unit systemd (ExecStart venv)
- [ ] Verificar TP Monitor externo /api/notify-tp
- [ ] SSE/WebSocket o intervalos para kiosco 24/7
- [ ] Log rotation / limpiar log duplicado
- [ ] Decidir `/atom` público vs privado

---

<div align="center">

**🐕 Perrobotillo Trading Bot** - *"Nunca confiar, siempre verificar"*

</div>