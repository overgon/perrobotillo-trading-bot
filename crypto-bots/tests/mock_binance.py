#!/usr/bin/env python3
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs

PORT = 18080
orders = {}
posts = []
lock = threading.Lock()
fail_first = True


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        global fail_first
        q = parse_qs(urlparse(self.path).query)
        cid = q.get('newClientOrderId', [''])[0]
        with lock:
            posts.append(cid)
            if cid not in orders:
                orders[cid] = {
                    'orderId': len(orders) + 1,
                    'clientOrderId': cid,
                    'status': 'FILLED',
                    'executedQty': q.get('quantity', ['0'])[0],
                    'price': '0',
                    'side': q.get('side', [''])[0],
                    'type': 'MARKET',
                }
            if fail_first and len(posts) == 1:
                fail_first = False
                # Simula timeout/502 DESPUÉS del fill: la orden existe, pero
                # la respuesta no llegó. El bot debe consultar por clientOrderId
                # y NO reenviar.
                self._send(502, {'code': -1000, 'msg': 'simulated ambiguous failure'})
                return
        self._send(200, orders[cid])

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == '/stats':
            self._send(200, {'posts': len(posts), 'orders': orders})
            return
        q = parse_qs(parsed.query)
        cid = q.get('origClientOrderId', [None])[0]
        if cid in orders:
            self._send(200, orders[cid])
        else:
            self._send(400, {'code': -2013, 'msg': 'Order does not exist.'})

    def log_message(self, *args):
        pass


HTTPServer(('127.0.0.1', PORT), Handler).serve_forever()