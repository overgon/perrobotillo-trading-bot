# Optimización de tráfico ngrok (límite 20k requests/mes)

## Situación detectada (2026-12-14)

- Límite del plan free: **20.000 requests a endpoints HTTP/S al mes**.
- Dos watchdogs sondeaban la URL pública cada cierto tiempo:

| Job | Frecuencia | Requests/día |
|---|---|---|
| `dashboard/watchdog.sh` (cron) | cada 1 min | 1.440 |
| `scripts/live-watchdog.sh` (cron) | cada 30 min | 480 |
| **Total** | | **1.920/día** |

1.920 × 30 = **57.600 requests/mes**. El límite de 20k se agotaba en ~10,4 días.

De hecho, la cuenta ya estaba bloqueada el 2026-12-14: la URL pública devuelve
`403` con `ERR_NGROK_727` ("This ngrok account has reached its HTTP requests
limit for the month"). El túnel público no sirve tráfico hasta la renovación
del ciclo de facturación.

## Límites del plan free (2026-12-14)

Según `dashboard.ngrok.com/billing`:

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

## Cambios aplicados

### 1. `dashboard/watchdog.sh`
- `check_ngrok_local()` verifica el túnel por la **API local del agente**
  (`http://127.0.0.1:4040/api/tunnels`) y por proceso. Esa API no pasa por el
  túnel público y **no consume** la cuota.
- `check_ngrok_public_probe()` es un probe público **rate-limited (1/día por
  defecto)** que solo sirve para detectar `ERR_NGROK_727` o caídas de edge
  (502/504/000). No reinicia ngrok; solo registra/alerta.
- Si el probe ve 200/401/403 normales, borra la marca de límite.
- Ya **no** hace `curl` a la URL pública en cada ejecución (antes: 1440/día).

### 2. `scripts/live-watchdog.sh`
- Verifica el túnel por la API local (`/api/tunnels`) en vez de hacer una
  petición pública cada 30 min. **0 requests públicos.**
- Lee `/tmp/ngrok-limit-hit` (escrito por el probe diario) y avisa
  "límite mensual alcanzado" en lugar de dar ngrok por recuperado.

### 3. `dashboard/app.py`
- `/crypto-bots/tp-notifications.json` devuelve `[]` con HTTP 200 cuando el
  archivo aún no existe. Antes devolvía 404 en cada sondeo (el frontend lo
  consultaba cada 5 s), es decir, hasta ~17.280 404/día si la página estaba
  abierta.

### 4. `dashboard/static/js/app.js`
- Sondeo de notificaciones TP/SL: **5 s → 60 s** (segunda pasada con los
  límites reales; la primera reducción fue 5 s → 30 s).
- ML risk: **90 s → 600 s** (10 min; el endpoint corre 8 subprocessos).
- Datos/precios: **5 min → 10 min**.
- Todos los polls ahora saltan si la pestaña está oculta
  (`document.hidden`); al volver a visible refrescan de inmediato.
  Antes, una pestaña abierta en segundo plano seguía pidiendo cada 5 s.

## Tráfico esperado ahora

- Automatización (cron): **0 requests públicos**. Solo usa
  `http://127.0.0.1:8080` y `http://127.0.0.1:4040`.
- Probe diario de detección: **1 request/día (~30/mes)**.
- Acceso manual al dashboard: HTML + assets (~8-10 requests por visita).
- Pestaña abierta y visible: ~60 s para notificaciones + 10 min para
  datos/precios/ML (~1.870 requests/día si nunca se oculta). Con la pestaña
  en segundo plano o pantalla bloqueada: **0**.
- Si el dashboard se deja abierto 24/7 en una pantalla (kiosk), el polling
  seguiría consumiendo cuota; para ese caso conviene SSE/WebSocket o
  intervalos mayores. El caso normal (consultas manuales) queda muy por debajo
  del límite.

## Verificación hecha

- `bash -n` en ambos watchdogs: OK.
- `node --check app.js` y `py_compile app.py`: OK.
- Watchdog: log contiene "check local" y no ejecuta probe cuando aún no toca
  (rate-limit de 24 h).
- `live-watchdog`: detecta `ngrok_limit` vía `/tmp/ngrok-limit-hit`.
- Local: `curl /crypto-bots/tp-notifications.json` → `200 []`.
- El JS servido contiene las guardas `document.hidden` y los nuevos intervalos
  (60s TP / 600s ML / 600s datos y precios).

## Notas

- **Decisión (2026-12-14):** no se implementará Cloudflare/Tailscale. Con los
  límites reales, solo HTTP/S 20k/mes está alcanzado; transferencia, concurrencia
  y rate tienen margen. La reducción de polling (TP 60s, 10 min, pausa por
  visibilidad) debería ser suficiente para uso intermitente; kiosco 24/7 sigue
  siendo el caso límite. El ticket #101/#41 queda abierto para verificar hasta
  que se restablezca el límite. Si la verificación falla, reevaluar acceso remoto.
- **Seguridad:** `/api/status` y `/api/portfolio` no tienen `@requires_auth`
  (solo `/` y `/api/ml-risk-status` la tienen). Con el túnel publico, cualquiera
  que conozca la URL podría leer datos del portfolio cuando la cuenta no esté
  bloqueada. Recomendado protegerlas y adaptar el watchdog local para enviar
  el auth. Pendiente de aprobación explícita.
- El servicio systemd `perrobotillo-dashboard.service` está en crash-loop porque
  usa un Python sin Flask (el integrado de Hermes); el dashboard real corre como
  proceso manual con el venv y lo gestiona el watchdog. Arreglo: apuntar
  `ExecStart` al venv (`.../venv/bin/python3 app.py`). No se aplica automático
  porque `systemctl stop/restart` time out en esta sesión.