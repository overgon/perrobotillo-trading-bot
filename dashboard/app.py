#!/usr/bin/env python3
# ════════════════════════════════════════════════════════
# 🐕 PERROBOTILLO TRADING DASHBOARD - CYBERPUNK EDITION
# ════════════════════════════════════════════════════════
# Dashboard avanzado con tiempo real
# Autor: Perrobotillo 🐕
# ════════════════════════════════════════════════════════

from flask import Flask, render_template, jsonify, request, send_from_directory
import threading

_DASH_CACHE = {}
_DASH_CACHE_LOCK = threading.Lock()
from functools import wraps
import json
import os
import re
import subprocess
from datetime import datetime
import glob
import base64

_DASH_TTL = 5

def _set_mem_cache(key, value, ttl=_DASH_TTL):
    with _DASH_CACHE_LOCK:
        _DASH_CACHE[key] = {'value': value, 'ts': __import__('time').time(), 'ttl': ttl}

def _get_mem_cache(key):
    with _DASH_CACHE_LOCK:
        entry = _DASH_CACHE.get(key)
        if not entry:
            return None
        if __import__('time').time() - entry.get('ts', 0) > entry.get('ttl', _DASH_TTL):
            _DASH_CACHE.pop(key, None)
            return None
        return entry.get('value')

def get_mxn_rate():
    """Obtener tasa de cambio USDT/MXN en tiempo real de Binance con cache"""
    import os, time, json
    
    # Primero intentar leer del portfolio cache (si existe)
    portfolio_cache = "/tmp/portfolio_cache.json"
    if os.path.exists(portfolio_cache):
        try:
            with open(portfolio_cache) as f:
                cache = json.load(f)
                if 'mxn_rate' in cache:
                    rate = cache['mxn_rate']
                    print(f"💱 MXN rate from portfolio cache: ${rate:.4f}")
                    return rate
        except:
            pass
    
    cache_file = "/tmp/mxn_rate_cache.json"
    
    # Try cache first (5 minutes)
    if os.path.exists(cache_file):
        cache_age = time.time() - os.path.getmtime(cache_file)
        if cache_age < 300:  # 5 minutos
            with open(cache_file) as f:
                cached = json.load(f)
                rate = cached.get('rate', 17.5)
                print(f"💱 MXN rate from cache: ${rate:.4f} (age: {cache_age:.1f}s)")
                return rate
    
    # Fetch from Binance
    try:
        import requests
        response = requests.get('https://api.binance.com/api/v3/ticker/price?symbol=USDTMXN', timeout=2)
        rate = float(response.json().get('price', 17.5))
        
        # Save cache
        with open(cache_file, 'w') as f:
            json.dump({'rate': rate, 'timestamp': time.time()}, f)
        
        print(f"💱 MXN rate from Binance: ${rate:.4f}")
        return rate
    except Exception as e:
        print(f"⚠️ Error getting MXN rate: {e}, using fallback")
        # Fallback: usar ultimo cache aunque este viejo
        try:
            if os.path.exists(cache_file):
                with open(cache_file) as f:
                    cached = json.load(f)
                    return cached.get('rate', 17.5)
        except:
            pass
        return 17.5  # Fallback final


app = Flask(__name__)

# ════════════════════════════════════════════════════════
# 🔒 SECURITY - HIDE SERVER HEADERS
# ════════════════════════════════════════════════════════

@app.after_request
def hide_server_headers(response):
    """Ocultar headers del servidor por seguridad"""
    response.headers.pop('Server', None)
    response.headers.pop('X-Powered-By', None)
    # Cache headers para assets estáticos
    path = request.path
    if path.startswith('/static/'):
        response.headers['Cache-Control'] = 'public, max-age=300'
        response.headers['Expires'] = 'Thu, 01 Jan 2026 00:00:00 GMT'
    return response

WORKSPACE = os.path.expanduser("~/.openclaw/workspace")
CRYPTO_BOTS = f"{WORKSPACE}/crypto-bots"
CONFIG_FILE = f"{WORKSPACE}/config/capital-config.sh"
VERSION_FILE = f"{WORKSPACE}/VERSION"


def get_bot_version():
    """Leer versión del archivo VERSION, fallback a git describe."""
    try:
        with open(VERSION_FILE) as f:
            return f.read().strip()
    except (FileNotFoundError, IOError):
        pass
    try:
        result = subprocess.run(
            ["git", "-C", WORKSPACE, "describe", "--tags", "--always", "--dirty"],
            capture_output=True, text=True, timeout=5
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    except Exception:
        pass
    return "unknown"

# ════════════════════════════════════════════════════════
# 🔒 SECURITY - HIDE SERVER HEADERS
# ════════════════════════════════════════════════════════

# ════════════════════════════════════════════════════════
# 📱 MOBILE VS DESKTOP ROUTING
# ════════════════════════════════════════════════════════

def is_mobile_device():
    """Detectar si el usuario está en dispositivo móvil"""
    user_agent = request.headers.get('User-Agent', '').lower()
    
    # Dispositivos móviles comunes
    mobile_keywords = [
        'mobile', 'android', 'iphone', 'ipad', 'ipod',
        'blackberry', 'windows phone', 'opera mini', 'iemobile'
    ]
    
    is_mobile = any(keyword in user_agent for keyword in mobile_keywords)
    
    print(f'📱 Device Detection: {"MOBILE" if is_mobile else "DESKTOP"} - {user_agent[:50]}')
    
    return is_mobile

# ════════════════════════════════════════════════════════
# 🔐 HTTP BASIC AUTH CONFIGURATION
# ════════════════════════════════════════════════════════

AUTH_FILE = f"{WORKSPACE}/dashboard/.htpasswd"

def check_auth(username, password):
    """Verificar credenciales comparando MD5 simple con .htpasswd"""
    import hashlib
    
    try:
        if not os.path.exists(AUTH_FILE):
            print(f"Auth error: file {AUTH_FILE} not found")
            return False
        
        with open(AUTH_FILE, 'r') as f:
            for line in f:
                line = line.strip()
                if not line or ':' not in line:
                    continue
                stored_user, stored_hash = line.split(':', 1)
                if stored_user == username:
                    # MD5 simple
                    calc = hashlib.md5(password.encode()).hexdigest()
                    return calc == stored_hash
        return False
    except Exception as e:
        print(f"Auth error: {e}")
        return False

def authenticate():
    """Retornar respuesta 401 con header WWW-Authenticate"""
    return (
        jsonify({'error': 'Authentication required'}),
        401,
        {'WWW-Authenticate': 'Basic realm="Perrobotillo Dashboard"'}
    )

def requires_auth(f):
    """Decorator para proteger rutas"""
    @wraps(f)
    def decorated(*args, **kwargs):
        auth = request.headers.get('Authorization')
        if not auth:
            return authenticate()
        
        try:
            auth_type, auth_string = auth.split(None, 1)
            if auth_type.lower() != 'basic':
                return authenticate()
            
            decoded = base64.b64decode(auth_string).decode('utf-8')
            username, password = decoded.split(':', 1)
            
            if not check_auth(username, password):
                return authenticate()
                
        except Exception as e:
            print(f"Auth decode error: {e}")
            return authenticate()
        
        return f(*args, **kwargs)
    return decorated

# 🪙 GUI de reemplazo de moneda (issue #70)
import sys as _sys
_sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from coin_replacement_gui import register_routes as _register_coin_replacement
_register_coin_replacement(app, requires_auth, WORKSPACE)

# ════════════════════════════════════════════════════════
# FUNCIONES DE DATOS
# ════════════════════════════════════════════════════════

def get_portfolio_value():
    """Obtener valor total del portfolio DESDE BINANCE (tiempo real) + CACHE"""
    import os, time, json, requests, hmac, hashlib
    
    cache_file = "/tmp/portfolio_cache.json"
    
    # 1. Try cache first (10 minutes)
    if os.path.exists(cache_file):
        cache_age = time.time() - os.path.getmtime(cache_file)
        if cache_age < 600:  # 10 minutos
            with open(cache_file) as f:
                cached = json.load(f)
                print(f"💰 Portfolio from cache (${cached.get('value', 0):.2f}) - age: {cache_age:.1f}s")
                return float(cached.get('value', 0))
    
    # 2. Try to fetch from Binance
    try:
        secrets_file = os.path.expanduser("~/.openclaw/secrets/binance.env")
        if not os.path.exists(secrets_file):
            print("⚠️  No binance.env, using snapshot")
            snapshot_file = f"{WORKSPACE}/portfolio-snapshot.json"
            if os.path.exists(snapshot_file):
                with open(snapshot_file, 'r') as f:
                    data = json.load(f)
                    return float(data.get('value', 0))
            return 0.0
        
        with open(secrets_file, 'r') as f:
            lines = f.readlines()
            API_KEY = None
            API_SECRET = None
            for line in lines:
                if line.startswith('BINANCE_API_KEY'):
                    API_KEY = line.split('=', 1)[1].strip().strip('"')
                elif line.startswith('BINANCE_SECRET_KEY'):
                    API_SECRET = line.split('=', 1)[1].strip().strip('"')
        if not API_KEY or not API_SECRET:
            print("❌ No se pudieron leer las claves de Binance del archivo")
            raise Exception("Missing API key or secret in binance.env")
        
        # 3. Get balance from Binance
        # Sincronizar timestamp con Binance para evitar -1021 / -2015 por desfase
        try:
            t = requests.get('https://api.binance.com/api/v3/time', timeout=2)
            server_ts = int(t.json().get('serverTime', 0) or 0)
        except Exception:
            server_ts = int(time.time() * 1000)
        params = f'recvWindow=60000&timestamp={server_ts}'
        signature = hmac.new(API_SECRET.encode(), params.encode(), hashlib.sha256).hexdigest()
        
        headers = {'X-MBX-APIKEY': API_KEY}
        url = f'https://api.binance.com/api/v3/account?{params}&signature={signature}'
        
        response = requests.get(url, headers=headers, timeout=3)
        data = response.json()
        
        if 'balances' not in data:
            raise Exception(f"Binance API error: {data}")
        
        # 4. Get current prices
        prices_url = 'https://api.binance.com/api/v3/ticker/price'
        prices_response = requests.get(prices_url, timeout=3)
        prices = {p['symbol']: float(p['price']) for p in prices_response.json()}
        
        # 5. Calculate total value in USDT
        total_usdt = 0.0
        
        for b in data['balances']:
            free = float(b['free'])
            locked = float(b['locked'])
            total = free + locked
            
            if total < 0.001:
                continue
            
            asset = b['asset']
            
            if asset in ['USDT', 'BUSD', 'USDC']:
                total_usdt += total
                continue
            
            symbol = f'{asset}USDT'
            if symbol in prices:
                total_usdt += total * prices[symbol]
        
        # 6. Save cache
        with open(cache_file, 'w') as f:
            json.dump({'value': total_usdt, 'timestamp': time.time()}, f)
        
        print(f"💰 Portfolio from Binance (${total_usdt:.2f})")
        return total_usdt
        
    except Exception as e:
        print(f"❌ Error getting portfolio from Binance: {e}")
        cache_value = None
        if os.path.exists(cache_file):
            try:
                with open(cache_file) as f:
                    cache_value = float(json.load(f).get('value', 0))
            except Exception:
                cache_value = None
        if cache_value:
            print(f"⚠️  Usando cache local de portfolio: ${cache_value:.2f}")
            return cache_value
        # Fallback to snapshot
        try:
            snapshot_file = f"{WORKSPACE}/portfolio-snapshot.json"
            if os.path.exists(snapshot_file):
                with open(snapshot_file, 'r') as f:
                    data = json.load(f)
                    return float(data.get('value', 0))
        except Exception:
            pass
        return 0.0

def get_trade_states():
    """Obtener estado de trades para todas las coins"""
    cached = _get_mem_cache('trade_states')
    if cached is not None:
        return cached
    coins = ['BTC', 'ETH', 'BNB', 'SOL', 'ZEC', 'LINK', 'XRP', 'AVAX']
    states = {}
    
    for coin in coins:
        state_file = f"{CRYPTO_BOTS}/{coin}-trade-state.json"
        if os.path.exists(state_file):
            try:
                with open(state_file, 'r') as f:
                    state = json.load(f)
                
                # Normalizar entryPrice inválido en slots ACTIVOS
                slots = state.get('slots', [])
                for slot in slots:
                    status = slot.get('status', 'READY')
                    entry_price = slot.get('entryPrice')
                    
                    # Si entryPrice es null, 0, 0E-8, string vacío o NO válido, usar precio actual
                    if status == 'ACTIVE':
                        try:
                            ep = float(entry_price) if entry_price is not None else 0
                        except (TypeError, ValueError):
                            ep = 0
                        
                        if ep <= 0:
                            # Precio centralizado desde cache para evitar N requests
                            try:
                                prices = _get_mem_cache('binance_prices') or {}
                                current_price = float(prices.get(f'{coin}USDT', 0) or 0)
                            except Exception:
                                current_price = 0
                            if current_price > 0:
                                slot['entryPrice'] = current_price
                                slot['entryPriceNormalized'] = True
                
                states[coin] = state
            except Exception as e:
                print(f"Error reading {coin} state: {e}")
                states[coin] = {"status": "error"}
        else:
            states[coin] = {"status": "no_data"}
    
    _set_mem_cache('trade_states', states, ttl=2)
    return states

def get_trade_history():
    """Obtener historial de trades"""
    cached = _get_mem_cache('trade_history')
    if cached is not None:
        return cached
    history_file = f"{CRYPTO_BOTS}/trade-history.json"
    if os.path.exists(history_file):
        try:
            with open(history_file, 'r') as f:
                data = json.load(f)
            trades = data.get('trades', [])
            trades = sorted(
                trades,
                key=lambda t: str(t.get('timestamp', '') or t.get('closeTime', '')),
                reverse=True
            )
            data['trades'] = trades
            # 🔧 DEFENSIVE: ensure totalTrades matches actual array length
            if data.get('totalTrades') != len(trades):
                print(f"  🔧 Consistency: totalTrades {data.get('totalTrades')} != len(trades) {len(trades)}, fixing")
                data['totalTrades'] = len(trades)
            _set_mem_cache('trade_history', data, ttl=5)
            return data
        except Exception as e:
            print(f"Error reading trade history: {e}")
    fallback = {
        "version": "1.0",
        "totalTrades": 0,
        "totalWins": 0,
        "totalLosses": 0,
        "netPnLUSDT": 0,
        "winRate": 0,
        "trades": []
    }
    _set_mem_cache('trade_history', fallback, ttl=5)
    return fallback

def get_grid_status():
    """🆕 Obtener status del Grid Trading Bot"""
    cached = _get_mem_cache('grid_status')
    if cached is not None:
        return cached
    grid_status_file = f"{WORKSPACE}/dashboard/grid-status.json"
    if os.path.exists(grid_status_file):
        try:
            with open(grid_status_file, 'r') as f:
                data = json.load(f)
                _set_mem_cache('grid_status', data, ttl=5)
                return data
        except Exception as e:
            print(f"Error reading grid status: {e}")
    fallback = {"status": "inactive", "totalBots": 0, "totalOrders": 0, "bots": {}}
    _set_mem_cache('grid_status', fallback, ttl=5)
    return fallback

def get_daily_pnl():
    """Calcular P&L de las últimas 24 horas + P&L no realizado de trades activos"""
    cached = _get_mem_cache('daily_pnl')
    if cached is not None:
        return cached
    try:
        from datetime import datetime, timedelta
        
        # Calcular fecha de hace 24 horas
        now = datetime.now()
        yesterday = now - timedelta(hours=24)
        
        total_pnl = 0.0
        pnl_by_coin = {}
        coins = ['BTC', 'ETH', 'BNB', 'SOL', 'ZEC', 'LINK', 'XRP', 'AVAX']
        for coin in coins:
            pnl_by_coin[coin] = 0.0
        
        # 1) PnL realizado desde trade-history.json
        history_file = f"{CRYPTO_BOTS}/trade-history.json"
        if os.path.exists(history_file):
            with open(history_file, 'r') as f:
                data = json.load(f)
                trades = data.get('trades', [])
                
                for trade in trades:
                    close_time_str = trade.get('closeTime') or trade.get('timestamp')
                    if not close_time_str:
                        continue
                    
                    try:
                        close_time = datetime.fromisoformat(str(close_time_str).replace('Z', '+00:00'))
                        # FIX: Strip timezone info to prevent naive/aware comparison errors
                        # All other trades use naive datetime strings; timezone-aware ones
                        # (e.g., "2026-10-14T17:37:01-06:00") cause TypeError when compared
                        # with datetime.now() (naive) in the 24h PnL window filter.
                        if close_time.tzinfo is not None:
                            close_time = close_time.replace(tzinfo=None)
                        if close_time >= yesterday:
                            symbol = trade.get('symbol', 'UNKNOWN') or 'UNKNOWN'
                            if not isinstance(symbol, str):
                                symbol = str(symbol)
                            pnl = float(trade.get('pnlUSDT', trade.get('pnl', 0)) or 0)
                            total_pnl += pnl
                            pnl_by_coin[symbol] = pnl_by_coin.get(symbol, 0.0) + pnl
                    except Exception as e:
                        print(f"Error parsing date {close_time_str}: {e}")
                        continue
        
        # 2) PnL no realizado desde slots activos, usando precios cacheados centralizados
        prices = _get_mem_cache('binance_prices') or {}
        if not prices:
            try:
                import requests
                prices = {p['symbol']: float(p['price']) for p in requests.get('https://api.binance.com/api/v3/ticker/price', timeout=2).json()}
                _set_mem_cache('binance_prices', prices, ttl=2)
            except Exception:
                prices = {}
        for coin in coins:
            price_now = float(prices.get(f'{coin}USDT', 0) or 0)
            if not price_now:
                continue
            state_file = f"{CRYPTO_BOTS}/{coin}-trade-state.json"
            if not os.path.exists(state_file):
                continue
            try:
                state = json.loads(open(state_file).read())
            except Exception:
                continue
            active_slots = [s for s in state.get('slots', []) if s.get('status') == 'ACTIVE']
            for slot in active_slots:
                entry = float(slot.get('entryPrice', 0) or 0)
                qty = float(slot.get('quantity', 0) or 0)
                if entry <= 0 or qty <= 0:
                    continue
                pnl = (price_now - entry) * qty
                pnl_by_coin[coin] = pnl_by_coin.get(coin, 0.0) + pnl
                total_pnl += pnl
        
        # 3) Fluctuación real del Spot desde spot-registry.json
        registry_file = f"{CRYPTO_BOTS}/spot-registry.json"
        if os.path.exists(registry_file):
            try:
                registry = json.loads(open(registry_file).read())
                base_usdt = float(registry.get('total_usdt', 0) or 0)
                base_mxn = float(registry.get('total_mxn', 0) or 0)
                prices_base = registry.get('prices_base') or registry.get('prices_now', {})
                base_assets = registry.get('assets_mxn_base') or [
                    {'symbol': a.get('symbol'), 'mxn': a.get('mxn', 0)}
                    for a in registry.get('assets', [])
                ]
                spot_prices = registry.get('prices_now', {})
                mxn_rate = base_mxn / base_usdt if base_usdt > 0 else 17.0
                base_mxn_map = {a.get('symbol'): float(a.get('mxn', 0) or 0) for a in base_assets}
                for asset in registry.get('assets', []):
                    symbol = asset.get('symbol')
                    if symbol not in coins or symbol == 'USDT':
                        continue
                    balance = float(asset.get('balance', 0) or 0)
                    if balance <= 0:
                        continue
                    price_base = float(prices_base.get(symbol, 0) or 0)
                    price_now = float(spot_prices.get(symbol, asset.get('price_now', 0)) or 0)
                    mxn_now = balance * price_now * mxn_rate
                    mxn_base = base_mxn_map.get(symbol, mxn_now)
                    diff = mxn_now - mxn_base
                    pnl_by_coin[symbol] = pnl_by_coin.get(symbol, 0.0) + diff / mxn_rate
                    total_pnl += diff / mxn_rate
            except Exception as e:
                print(f"[PNL] Error applying spot-registry fluctuation: {e}")
        
        print(f"📊 24H P&L calculado: ${total_pnl:.2f} USDT")
        print(f"📊 P&L por moneda: {pnl_by_coin}")
        
        result = (round(total_pnl, 2), {k: round(v, 2) for k, v in pnl_by_coin.items()})
        _set_mem_cache('daily_pnl', result, ttl=5)
        return result
    except Exception as e:
        print(f"Error calculating daily PnL: {e}")
        return 0.0, {}

def get_cashout_history():
    """Obtener historial de cashouts"""
    cashout_file = f"{CRYPTO_BOTS}/cashout-history.json"
    if os.path.exists(cashout_file):
        try:
            with open(cashout_file, 'r') as f:
                return json.load(f)
        except Exception as e:
            print(f"Error reading cashout history: {e}")
    
    return {"cashouts": [], "totalUSDT": 0, "totalMXN": 0}

def get_market_mode():
    """Obtener modo de mercado actual"""
    # Primero intentar dynamic-config.env (tiene ML overrides)
    config_file = f"{CRYPTO_BOTS}/dynamic-config.env"
    fallback_file = f"{CRYPTO_BOTS}/market-mode.conf"
    
    # Usar dynamic-config.env si existe (tiene config real que usa el bot)
    if not os.path.exists(config_file):
        config_file = fallback_file
    
    if os.path.exists(config_file):
        try:
            mode_data = {}
            with open(config_file, 'r') as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith('#') and '=' in line:
                        # Remover 'export ' si existe (bash script format)
                        line = line.replace('export ', '').strip()
                        key, value = line.split('=', 1)
                        mode_data[key.strip()] = value.strip().strip('"')
            return mode_data
        except Exception as e:
            print(f"Error reading market mode: {e}")
    
    return {"MARKET_MODE": "LATERAL", "TP1": "2.5", "TP2": "5.0", "TP3": "7.0", "SL": "5.0"}

def _load_circuit_breaker_status():
    """Leer estado del Circuit Breaker desde archivos de estado"""
    import time as _time
    
    # 1. Leer status del dashboard JSON (actualizado on-demand por global-circuit-breaker.sh)
    status = {
        'circuitBreakerActive': False,
        'status': 'NORMAL',
        'pauseUntil': None,
        'triggeredBy': None,
        'message': 'CB OFF',
        'countdown': None,
        'pauseHours': None
    }
    
    # Intentar leer global-pause-flag.json (fuente más confiable)
    pause_file = os.path.join(CRYPTO_BOTS, 'global-pause-flag.json')
    if os.path.exists(pause_file):
        try:
            with open(pause_file, 'r') as f:
                pause_data = json.load(f)
            
            pause_until_str = pause_data.get('pause_until')
            if pause_until_str:
                # Parsear y verificar si el pause aún es válido
                pause_until = datetime.fromisoformat(pause_until_str)
                now = datetime.now()
                remaining = (pause_until - now).total_seconds()
                
                if remaining > 0:
                    # CB activo
                    hours_left = remaining / 3600
                    next_trigger_hour = pause_until.hour
                    next_trigger_minute = pause_until.minute
                    
                    # Incluir timezone CST para JS new Date() (línea 637 de app.js)
                    try:
                        import pytz
                        cst = pytz.timezone('America/Mexico_City')
                        pause_until_cst = cst.localize(pause_until) if pause_until.tzinfo is None else pause_until
                        pause_until_str_cst = pause_until_cst.isoformat()
                    except ImportError:
                        # Si no hay pytz, usar el string tal cual (JS lo interpreta como local)
                        pause_until_str_cst = pause_until_str
                    
                    status.update({
                        'circuitBreakerActive': True,
                        'status': 'GLOBAL_PAUSE',
                        'pauseUntil': pause_until_str_cst,
                        'triggeredBy': pause_data.get('triggered_by', 'unknown'),
                        'message': f"🔴 CB ON - {pause_data.get('losses_24h', 0)} losses en 24h",
                        'losses24h': pause_data.get('losses_24h', 0),
                        'totalLoss': pause_data.get('total_loss', '0'),
                        'countdown': pause_until_str,
                        'countdown_seconds': int(remaining),
                        'pauseHours': round(hours_left, 1),
                        'next_adjustment': pause_until_str_cst
                    })
                # else: pause expiró, dejar estado NORMAL
                
        except Exception as e:
            print(f"Error reading pause flag: {e}")
    
    # También leer dashboard-circuit-breaker-status.json para metadata extra
    status_file = os.path.join(CRYPTO_BOTS, 'dashboard-circuit-breaker-status.json')
    if os.path.exists(status_file):
        try:
            with open(status_file, 'r') as f:
                data = json.load(f)
            # No sobreescribir campos del pause flag, pero usar como fallback
            if not status['circuitBreakerActive']:
                status.update({
                    'circuitBreakerActive': bool(data.get('circuitBreakerActive', False)),
                    'status': data.get('status', 'NORMAL'),
                    'pauseUntil': data.get('pauseUntil'),
                    'triggeredBy': data.get('triggeredBy'),
                    'message': data.get('message', 'CB OFF'),
                    'allowedOperations': data.get('allowedOperations', []),
                    'blockedOperations': data.get('blockedOperations', []),
                    'activatedAt': data.get('activatedAt')
                })
        except Exception as e:
            print(f"Error reading circuit breaker status: {e}")
    
    return status

# ════════════════════════════════════════════════════════
# 🔧 SANITIZADOR JSON (debe estar al nivel módulo, no dentro de jsonify)
# ════════════════════════════════════════════════════════
def _sanitize_json(obj):
    """Recursive sanitizer: convert all None values to empty strings for JSON-safe Flask jsonify"""
    if obj is None:
        return ''
    if isinstance(obj, dict):
        return {k: _sanitize_json(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize_json(v) for v in obj]
    return obj

# ════════════════════════════════════════════════════════
# 🛡️ ON-CHAIN GATE — FASE 5 Integration
# ════════════════════════════════════════════════════════

ON_CHAIN_COINS = ["BTC", "ETH", "BNB", "SOL", "ZEC", "LINK", "XRP", "AVAX"]
ON_CHAIN_GATE_PY = os.path.join(WORKSPACE, "ml", "on_chain_pre_trade_gate.py")
ML_RISK_SCRIPT = os.path.join(WORKSPACE, "ml", "ml-drawdown-check.sh")

def get_on_chain_status():
    """Obtener estado del on-chain gate para todas las monedas"""
    cached = _get_mem_cache('on_chain_status')
    if cached is not None:
        return cached

    import subprocess
    statuses = {}
    for coin in ON_CHAIN_COINS:
        try:
            result = subprocess.run(
                ["python3", ON_CHAIN_GATE_PY, coin],
                capture_output=True, text=True, timeout=30,
                cwd=WORKSPACE
            )
            output = result.stdout.strip()
            # 🔧 FIX: El gate Python outputa líneas de log (📦 cache, ℹ️ info)
            # ANTES del [DECISION] line, y el [DECISION] line contiene pipes.
            # El código viejo usaba output.split('|')[0] que capturaba TODAS las
            # log lines + "[WARN] BTC: Risk=3/5" como status — un string sucio que
            # el frontend no reconocía, mostrando UNKNOWN.
            # Solución: regex para extraer [DECISION] y JSON para el reason.
            decision_match = re.search(r'\[(\w+)\]', output)
            if decision_match:
                status = decision_match.group(1)
                # Extraer JSON (empieza en el primer '{') para details
                json_start = output.find('{')
                if json_start >= 0:
                    try:
                        gate_data = json.loads(output[json_start:])
                        ta_risk = gate_data.get('risk_level_num', 0)
                        buy_tax = gate_data.get('buy_tax', 0)
                        sell_tax = gate_data.get('sell_tax', 0)
                        risk_items = gate_data.get('risk_items', [])
                        sm_signal = gate_data.get('smart_money_signal', 0)
                        if risk_items:
                            risk_desc = '; '.join(
                                ri.get('title', '') for ri in risk_items
                            )
                            reason = f"Risk={ta_risk}/5 | SM={sm_signal:+d} | Tax={buy_tax}/{sell_tax}% | {risk_desc}"
                        else:
                            reason = f"Risk={ta_risk}/5 | SM={sm_signal:+d} | Tax={buy_tax}/{sell_tax}%"
                    except (json.JSONDecodeError, TypeError):
                        reason = output[output.rfind(']') + 1:].strip()[:120]
                else:
                    reason = output[decision_match.start():].strip()[:120]
            else:
                status = "UNKNOWN"
                reason = output[:200] if output else "No output from gate script"
            statuses[coin] = {"status": status, "reason": str(reason)}
        except Exception as e:
            statuses[coin] = {"status": "ERROR", "reason": str(e)}

    _set_mem_cache('on_chain_status', statuses, ttl=30)  # cache 30s (on-chain data changes slower)
    return statuses


def get_ml_risk_status():
    """Riesgo ML del drawdown checker por moneda (LOW/MEDIUM/HIGH).

    Se consulta en un endpoint propio, no en /api/status: el checker corre
    8 subprocesses y no debe frenar el refresh principal del dashboard.
    """
    cached = _get_mem_cache('ml_risk_status')
    if cached is not None:
        return cached

    import subprocess
    statuses = {}
    valid = {"LOW_RISK", "MEDIUM_RISK", "HIGH_RISK"}
    for coin in ON_CHAIN_COINS:
        try:
            result = subprocess.run(
                ["bash", ML_RISK_SCRIPT, coin],
                capture_output=True, text=True, timeout=30, cwd=WORKSPACE,
            )
            lines = [ln.strip() for ln in result.stdout.splitlines() if ln.strip()]
            parsed = None
            for line in reversed(lines):
                parts = line.split("|")
                if len(parts) >= 4 and parts[0] in valid:
                    parsed = parts
                    break
            if parsed:
                statuses[coin] = {
                    "risk": parsed[0],
                    "action": parsed[1],
                    "position": parsed[2],
                    "message": "|".join(parts[3:])[:160],
                }
            else:
                statuses[coin] = {
                    "risk": "ERROR", "action": "N/A", "position": "N/A",
                    "message": (lines[-1] if lines else result.stderr.strip())[:160] or "sin salida",
                }
        except Exception as e:
            statuses[coin] = {"risk": "ERROR", "action": "N/A", "position": "N/A", "message": str(e)[:160]}

    _set_mem_cache('ml_risk_status', statuses, ttl=60)
    return statuses

# ════════════════════════════════════════════════════════
# RUTAS
# ════════════════════════════════════════════════════════

@app.route('/')
@requires_auth
def index():
    if is_mobile_device():
        return render_template('mobile.html')
    else:
        return render_template('index.html')

@app.route('/api/portfolio')
@requires_auth
def api_portfolio():
    """API endpoint para valor del portfolio"""
    import os, json
    
    value = get_portfolio_value()
    
    # Leer tasa MXN del cache si existe
    mxn_rate = 17.5  # fallback
    cache_file = "/tmp/portfolio_cache.json"
    if os.path.exists(cache_file):
        try:
            with open(cache_file) as f:
                cache = json.load(f)
                mxn_rate = cache.get('mxn_rate', get_mxn_rate())
        except:
            mxn_rate = get_mxn_rate()
    else:
        mxn_rate = get_mxn_rate()
    
    return jsonify({
        'value': value,
        'value_mx': round(mxn_rate * value, 2),
        'mxn_rate': mxn_rate,
        'timestamp': datetime.now().isoformat()
    })

@app.route('/api/status')
@requires_auth
def api_status():
    """API endpoint para estado completo"""
    # Build status dict (NOT a jsonify — we add headers below)
    status = _api_status_data()
    response = jsonify(status)
    # 🔧 FIX: disable cache so frontend always sees fresh trade history
    response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate'
    response.headers['Pragma'] = 'no-cache'
    response.headers['Expires'] = '0'
    return response

@app.route('/api/on-chain-gate')
@requires_auth
def api_on_chain_gate():
    """API endpoint para on-chain gate status (FASE 5)"""
    cache_buster = request.args.get('_t', '')  # permitir force refresh desde frontend
    if cache_buster:
        _get_mem_cache.__wrapped__ if hasattr(_get_mem_cache, '__wrapped__') else _DASH_CACHE.pop('on_chain_status', None)
    
    return jsonify({
        'onChainGate': get_on_chain_status(),
        'timestamp': datetime.now().isoformat()
    })


@app.route('/api/ml-risk-status')
@requires_auth
def api_ml_risk_status():
    """Estado del ML Risk Detector por moneda (se refresca cada 60s)."""
    if request.args.get('_t'):
        _DASH_CACHE.pop('ml_risk_status', None)
    return jsonify({
        'mlRiskStatus': get_ml_risk_status(),
        'timestamp': datetime.now().isoformat()
    })


def _parse_env_file(filepath, strip_export=False):
    """Parse a .env file into a flat dict. Optionally strip 'export ' prefix."""
    result = {}
    if not os.path.exists(filepath):
        return result
    with open(filepath) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip()
            if strip_export and key.startswith("export "):
                key = key[7:].strip()
            # quitar comillas envolventes (el .env escribe SCALPING_ENABLED="true")
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
                val = val[1:-1]
            if key and val:
                result[key] = val
    return result


def _load_effective_config():
    """Resolve effective per-coin config from 3 sources.

    Resolution order (low → high):
      1. dynamic-config.env  (market-mode defaults + runtime params)
      2. market-mode.conf    (detected market mode params, overrides dynamic)
      3. per-coin-config.env (authoritative per-coin overrides)

    Returns dict: {
        "market_mode": "LATERAL",
        "market_reason": "...",
        "coins": {
            "BTC": {
                "effective": {"TP1": 3.0, "STOP_LOSS": 7.2, ...},
                "overrides": ["TP1", "STOP_LOSS", ...]  # keys overridden by per-coin
            },
            ...
        }
    }
    """
    bots_dir = os.path.join(os.path.dirname(__file__), "..", "crypto-bots")
    per_coin_path = os.path.normpath(os.path.join(bots_dir, "per-coin-config.env"))
    dynamic_path = os.path.normpath(os.path.join(bots_dir, "dynamic-config.env"))
    market_mode_path = os.path.normpath(os.path.join(bots_dir, "market-mode.conf"))

    per_coin = _parse_env_file(per_coin_path)
    dynamic = _parse_env_file(dynamic_path, strip_export=True)
    market = _parse_env_file(market_mode_path)

    # Build base runtime config (dynamic + market mode merged, market wins)
    base_config = {}
    base_config.update(dynamic)
    base_config.update(market)

    mm_name = base_config.get("MARKET_MODE", "LATERAL")
    mm_reason = base_config.get("MARKET_REASON", "")

    # Map base config keys to normalized names
    key_map = {
        "TP1": "TP1", "TP2": "TP2", "TP3": "TP3",
        "STOP_LOSS": "STOP_LOSS", "SL": "STOP_LOSS",
        "POSITION_SIZE": "POSITION_SIZE", "STOP_LOSS_PERCENT": "STOP_LOSS",
        "TP1_PERCENT": "TP1", "TP2_PERCENT": "TP2", "TP3_PERCENT": "TP3",
        "MAX_SLOTS": "MAX_SLOTS",
        "ML_MIN_CONFIDENCE": "ML_MIN_CONFIDENCE",
        "TRAILING_STOP": "TRAILING_STOP",
        "SCALPING_ENABLED": "SCALPING_ENABLED",
        "SCALP_TARGET_PERCENT": "SCALP_TARGET_PERCENT",
        "SCALP_SL_PERCENT": "SCALP_SL_PERCENT",
    }

    base_effective = {}
    for bk, norm in key_map.items():
        if bk in base_config:
            val = base_config[bk]
            try:
                base_effective[norm] = float(val)
            except (ValueError, TypeError):
                base_effective[norm] = val

    coin_names = ["BTC", "ETH", "BNB", "SOL", "ZEC", "LINK", "XRP", "AVAX"]
    int_keys = {"TP1", "TP2", "TP3", "STOP_LOSS", "POSITION_SIZE", "MAX_SLOTS", "ML_MIN_CONFIDENCE"}
    bool_keys = {"ENABLED", "TRAILING_STOP", "SCALPING_ENABLED"}

    coins_result = {}
    for coin in coin_names:
        per_coin_coin = {k.split("_", 1)[1]: v for k, v in per_coin.items()
                         if k.startswith(f"{coin}_") and "_" in k}

        effective = dict(base_effective)
        overrides = set()
        for field, val in per_coin_coin.items():
            norm = key_map.get(field, field)
            try:
                parsed = float(val) if norm in int_keys else val.lower() in ("true", "1", "yes") if norm in bool_keys else val
            except ValueError:
                parsed = val
            effective[norm] = parsed
            if field in key_map and key_map[field] in int_keys:
                overrides.add(norm)
            elif field in key_map:
                overrides.add(norm)

        if "ENABLED" in per_coin_coin:
            effective["ENABLED"] = per_coin_coin["ENABLED"].lower() in ("true", "1", "yes")
            overrides.add("ENABLED")

        # Merge param multipliers + effective config
        multipliers = _load_param_multipliers().get(coin, {})
        effective_with_ml = {}
        # Compute effective_with_ml: base × multiplier
        field_to_mult = {
            "TP1": "tp1_mult", "TP2": "tp2_mult", "TP3": "tp3_mult",
            "STOP_LOSS": "sl_mult", "POSITION_SIZE": "size_mult",
        }
        for field, mult_key in field_to_mult.items():
            if field in effective and mult_key in multipliers:
                mult = multipliers[mult_key]
                if isinstance(effective[field], (int, float)) and isinstance(mult, (int, float)):
                    dec = 0 if field in ("POSITION_SIZE", "MAX_SLOTS") else 1
                    effective_with_ml[f"{field}"] = round(effective[field] * mult, dec)

        coins_result[coin] = {
            "effective": effective,
            "overrides": sorted(overrides),
            "multipliers": multipliers,
            "effective_with_ml": effective_with_ml,
        }

    return {
        "market_mode": mm_name,
        "market_reason": mm_reason,
        "coins": coins_result,
    }


def _load_param_multipliers():
    """Load ML param multipliers from param-multipliers.json.

    This file is updated by param-multiplier-runtime.py (cron every 5min).
    Returns: {coin: {tp1_mult, tp2_mult, tp3_mult, sl_mult, size_mult}}
    """
    import os
    mult_path = os.path.join(
        os.path.dirname(__file__), "..", "ml", "param-multipliers.json"
    )
    mult_path = os.path.normpath(mult_path)
    if not os.path.exists(mult_path):
        return {}
    try:
        with open(mult_path) as f:
            data = json.load(f)
        coins_mult = data.get("coins", {})
        result = {}
        for coin, info in coins_mult.items():
            result[coin] = info.get("multipliers", {})
        return result
    except Exception:
        return {}


def _api_status_data():
    """Build the full status dict (pure dict, no jsonify)"""
    import time as _time
    _t0 = _time.time()
    _mark = lambda label: print(f"[PERF api_status] {label}: {_time.time()-_t0:.3f}s")
    portfolio_value = get_portfolio_value()
    trade_states = get_trade_states()
    trade_history = get_trade_history()
    daily_pnl, pnl_by_coin = get_daily_pnl()
    cashout_history = get_cashout_history()
    market_mode = get_market_mode()
    grid_status = get_grid_status()  # 🆕 Grid Trading Status
    
    # Calcular slots activos
    active_slots = 0
    ready_slots = 0
    
    for coin, state in trade_states.items():
        slots = state.get('slots', [])
        for slot in slots:
            status = slot.get('status', 'READY')
            if status == 'ACTIVE':
                active_slots += 1
            else:
                ready_slots += 1
    
    total_slots = active_slots + ready_slots
    
    # Verificar API Binance
    try:
        import requests
        test_url = 'https://api.binance.com/api/v3/ping'
        requests.get(test_url, timeout=2)
        api_binance = 'ok'
    except:
        api_binance = 'error'
    
    # Obtener IP pública
    try:
        import requests
        ip_response = requests.get('https://ifconfig.me', timeout=2)
        public_ip = ip_response.text.strip()
    except:
        public_ip = 'error'
    
    # Verificar Gateway (Hermes Agent)
    import socket
    gateway = 'error'
    hermes_pid = None
    try:
        import subprocess
        result = subprocess.run(['pgrep', '-f', 'hermes.*gateway', '-u', 'overgon'], capture_output=True, text=True, timeout=5)
        if result.returncode == 0:
            pids = result.stdout.strip().split('\n')
            for pid in pids:
                if pid.isdigit():
                    hermes_pid = pid
                    break
    except Exception:
        pass

    if hermes_pid:
        try:
            # Verificar socket del gateway
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.settimeout(2)
            s.connect('/home/overgon/.hermes/gateway.sock')
            s.close()
            gateway = 'ok'
        except Exception:
            try:
                # Fallback: verificar con curl si el socket HTTP está disponible
                import urllib.request
                req = urllib.request.Request('http://localhost/gateway/health')
                with urllib.request.urlopen(req, timeout=3) as resp:
                    if resp.status == 200:
                        gateway = 'ok'
            except Exception:
                gateway = 'error'
    else:
        gateway = 'n/a'
    from datetime import datetime, timedelta
    now = datetime.now()
    # Próxima hora múltiplo de 6 (0, 6, 12, 18)
    next_adjustment = ((now.hour // 6) + 1) * 6
    if next_adjustment >= 24:
        next_adjustment = 0
        next_date = now.date() + timedelta(days=1)
    else:
        next_date = now.date()
    
    next_adjustment_dt = datetime.combine(next_date, datetime.min.time().replace(hour=next_adjustment))
    time_until = next_adjustment_dt - now
    seconds_until = int(time_until.total_seconds())
    hours_until = seconds_until // 3600
    minutes_until = (seconds_until % 3600) // 60
    
    # 🔧 FIX ROOT CAUSE: _api_status_data() MUST return a plain dict (no jsonify)
    # Otherwise api_status() does jsonify(dict) OK, but if we return jsonify(...)
    # here, Flask wraps a Response inside a Response → TypeError 500
    return {
        'portfolio': {
            'value': portfolio_value,
            'value_mx': portfolio_value * get_mxn_rate(),
            'pnl_24h': round(daily_pnl, 2),
            'pnl_24h_percent': round((daily_pnl / portfolio_value * 100) if portfolio_value > 0 else 0, 2),
            'pnl_by_coin': {str(k) if k is not None else 'UNKNOWN': round(v, 2) for k, v in pnl_by_coin.items() if k is not None}
        },
        'slots': {
            'total': total_slots,
            'active': active_slots,
            'ready': ready_slots,
            'percentage': round((active_slots / total_slots * 100) if total_slots > 0 else 0, 1)
        },
        'grid': {
            'status': grid_status.get('status', 'inactive'),
            'totalBots': grid_status.get('totalBots', 0),
            'totalOrders': grid_status.get('totalOrders', 0),
            'bots': grid_status.get('bots', {}),
            'tradesExecuted': grid_status.get('tradesExecuted', 0),
            'totalPnL': grid_status.get('totalPnL', 0.00)
        },
        'pnl': {
            '24h': daily_pnl,
            '24h_percent': round((daily_pnl / portfolio_value * 100) if portfolio_value > 0 else 0, 2),
            'by_coin': pnl_by_coin
        },
        'history': {
            'total_trades': len(trade_history.get('trades', [])),  # 🔧 DEFENSIVE: use array length as truth
            'win_rate': round(
                sum(1 for t in trade_history.get('trades', []) if (t.get('pnlUSDT') is not None and isinstance(t.get('pnlUSDT'), (int, float)) and t['pnlUSDT'] > 0))
                / max(sum(1 for t in trade_history.get('trades', []) if (t.get('pnlUSDT') is not None and isinstance(t.get('pnlUSDT'), (int, float)))), 1)
                * 100,
                2
            ),
            'net_pnl': trade_history.get('netPnLUSDT', 0),
            'trades': (trade_history.get('trades', []) or []) if request.args.get('_force_full') else (trade_history.get('trades', []) or [])[:10]
        },
        'cashout': {
            'total_usdt': cashout_history.get('totalUSDT', 0),
            'total_mxn': cashout_history.get('totalMXN', 0)
        },
        'market_mode': market_mode,
        'tradeStates': trade_states,
        'system': {
            'api_binance': api_binance,
            'ip_whitelist': public_ip,
            'gateway': gateway
        },
        'auto_adjust': {
            'next_adjustment': next_adjustment_dt.isoformat(),
            'hours_until': hours_until,
            'minutes_until': minutes_until,
            'interval_hours': 6
        },
        'circuitBreakerStatus': _load_circuit_breaker_status(),
        'onChainStatus': get_on_chain_status(),
        'coin_configs': _load_effective_config(),
        'param_multipliers': _load_param_multipliers(),
        'version': get_bot_version(),
        'timestamp': now.isoformat()
    }

@app.route('/api/prices')
@requires_auth
def api_prices():
    """API endpoint para precios en tiempo real (OPTIMIZADO)"""
    try:
        import requests
        
        # Bulk ticker + filtrado local para evitar 400 de Binance con símbolos múltiples
        cached = _get_mem_cache('api_prices')
        if cached is not None:
            return jsonify(cached)
        
        url = 'https://api.binance.com/api/v3/ticker/24hr'
        response = requests.get(url, timeout=10)
        all_tickers = response.json()
        
        coins = ['BTC', 'ETH', 'BNB', 'SOL', 'ZEC', 'LINK', 'XRP', 'AVAX']
        prices = {}
        for ticker in all_tickers:
            symbol = ticker.get('symbol', '')
            coin = symbol.replace('USDT', '')
            if coin in coins:
                prices[coin] = {
                    'price': float(ticker.get('lastPrice', 0)),
                    'change_24h': float(ticker.get('priceChangePercent', 0)),
                    'volume': float(ticker.get('volume', 0)),
                    'high': float(ticker.get('highPrice', 0)),
                    'low': float(ticker.get('lowPrice', 0))
                }
        
        _set_mem_cache('api_prices', prices, ttl=5)
        return jsonify(prices)
        
    except Exception as e:
        print(f"Error getting prices: {e}")
        cached = _get_mem_cache('api_prices')
        if cached is not None:
            return jsonify(cached)
        return jsonify({'error': str(e)}), 500

@app.route('/api/trades')
@requires_auth
def api_trades():
    """API endpoint para historial de trades"""
    history = get_trade_history()
    return jsonify(history)

# ════════════════════════════════════════════════════════
# 🔊 TEST SOUND PAGE
# ════════════════════════════════════════════════════════

@app.route("/test-sound")
def test_sound():
    """Test page for cash register sound"""
    return render_template("test-sound.html")

@app.route('/atom')
def atom_page():
    return render_template('atom.html')

@app.route('/api/atom/price')
def api_atom_price():
    try:
        with open('/tmp/atom_price_check.json') as f:
            data = json.load(f)
        return jsonify(data)
    except Exception:
        return jsonify({'error':'no_price'}), 404

@app.route('/api/atom/events')
def api_atom_events():
    try:
        with open('/tmp/atom_events_watch.json') as f:
            data = json.load(f)
        return jsonify(data)
    except Exception:
        return jsonify({'error':'no_events'}), 404

@app.route('/api/atom/news')
def api_atom_news():
    try:
        with open('/tmp/atom_weekly_news.json') as f:
            data = json.load(f)
        return jsonify(data)
    except Exception:
        return jsonify({'error':'no_news'}), 404

@app.route('/crypto-bots/<path:filename>')
@requires_auth
def serve_crypto_bot_file(filename):
    """Servir archivos desde crypto-bots/ (reportes, notificaciones, etc.)"""
    if filename == 'tp-notifications.json' and not os.path.exists(
        os.path.join(WORKSPACE, 'crypto-bots', filename)
    ):
        # Sin archivo todavía: devolver [] en vez de 404. El frontend sondea
        # este endpoint cada 30s; un 404 repetido consume cuota de ngrok sin utilidad.
        return jsonify([])
    return send_from_directory(
        os.path.join(WORKSPACE, 'crypto-bots'),
        filename
    )

@app.route('/api/notify-tp', methods=['POST'])
@requires_auth
def notify_tp():
    """Endpoint para que TP Monitor notifique TP hits y active sonido en dashboard"""
    import os
    data = request.json
    coin = data.get('coin', 'UNKNOWN')
    slot_id = data.get('slot_id', 0)
    tp_type = data.get('tp', 'TP')
    pnl = data.get('pnl', 0)
    
    # Log para que el frontend pueda detectar y reproducir sonido
    log_file = os.path.join(WORKSPACE, 'crypto-bots', 'tp-notifications.json')
    
    notifications = []
    if os.path.exists(log_file):
        try:
            with open(log_file, 'r') as f:
                notifications = json.load(f)
        except:
            pass
    
    # Agregar nueva notificación
    notifications.append({
        'coin': coin,
        'slot_id': slot_id,
        'tp': tp_type,
        'pnl': pnl,
        'timestamp': datetime.now().isoformat(),
        'played': False  # Flag para que el frontend sepa que debe reproducir
    })
    
    # Mantener solo las últimas 10 notificaciones
    notifications = notifications[-10:]
    
    with open(log_file, 'w') as f:
        json.dump(notifications, f, indent=2)
    
    return jsonify({'status': 'ok', 'message': f'TP {tp_type} detected for {coin} Slot {slot_id}'})

@app.route('/crypto-bots/tp-notifications.json', methods=['POST'])
@requires_auth
def update_tp_notifications():
    """Endpoint para limpiar/actualizar notificaciones TP"""
    import os
    data = request.json or []
    
    log_file = os.path.join(WORKSPACE, 'crypto-bots', 'tp-notifications.json')
    
    # Guardar solo notificaciones no jugadas (limpieza)
    with open(log_file, 'w') as f:
        json.dump(data, f, indent=2)
    
    return jsonify({'status': 'ok', 'count': len(data)})



if __name__ == '__main__':
    print("╔═══════════════════════════════════════════════════════╗")
    print("║  🐕 PERROBOTILLO DASHBOARD - STARTING                 ║")
    print("╚═══════════════════════════════════════════════════════╝")
    print()
    print(f"📁 Workspace: {WORKSPACE}")
    print(f"🔐 Auth file: {AUTH_FILE}")
    print()
    print("🚀 Starting Flask server on port 8080...")
    print()
    app.run(host='0.0.0.0', port=8080, debug=False)

