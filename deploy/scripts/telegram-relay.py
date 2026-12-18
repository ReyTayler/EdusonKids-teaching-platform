"""Private Telegram Bot API relay with a Worker primary and Xray fallback."""
import hashlib
import hmac
import json
import logging
import os
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import requests

TELEGRAM = 'https://api.telegram.org'
METHOD_PATH = re.compile(r'/bot([0-9]+:[A-Za-z0-9_-]+)/([A-Za-z][A-Za-z0-9]*)')
MAX_BODY = 2 * 1024 * 1024


class Routes:
    def __init__(self, worker, vpn):
        self.worker = worker
        self.vpn = vpn
        self.lock = threading.Lock()
        self.until = 0
        self.healthy = False

    def select(self, session, token):
        with self.lock:
            if time.monotonic() >= self.until:
                try:
                    result = session.get(
                        f'{self.worker}/bot{token}/getMe',
                        allow_redirects=False, timeout=(2, 2),
                    )
                    self.healthy = result.status_code == 200 and result.json().get('ok') is True
                except (requests.RequestException, ValueError, AttributeError):
                    self.healthy = False
                self.until = time.monotonic() + (15 if self.healthy else 30)
            return self.healthy

    def worker_failed(self):
        with self.lock:
            self.healthy = False
            self.until = time.monotonic() + 30


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def log_message(self, *_args):
        # Bot API URLs contain the token.
        pass

    def reply(self, status, data, content_type='application/json'):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def error(self, status, description):
        self.reply(status, json.dumps({
            'ok': False, 'error_code': status, 'description': description,
        }).encode())

    def forward(self):
        url = urlsplit(self.path)
        match = METHOD_PATH.fullmatch(url.path)
        if url.scheme or url.netloc or not match:
            return self.error(404, 'Not found')
        token, method = match.groups()
        digest = hashlib.sha256(token.encode()).hexdigest()
        if not hmac.compare_digest(digest, self.server.token_digest):
            return self.error(404, 'Not found')
        if self.headers.get('Transfer-Encoding'):
            return self.error(400, 'Unsupported transfer encoding')
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 <= length <= MAX_BODY:
                return self.error(413, 'Request too large')
            body = self.rfile.read(length) if length else None
        except (ValueError, TimeoutError):
            return self.error(400, 'Invalid request body')

        routes = self.server.routes
        with requests.Session() as session:
            session.trust_env = False
            primary = routes.select(session, token)
            base = routes.worker if primary else TELEGRAM
            proxies = {} if primary else {'https': routes.vpn}
            try:
                response = session.request(
                    self.command, base + self.path, data=body,
                    headers={'Content-Type': self.headers.get('Content-Type', 'application/json')},
                    timeout=(3, 50 if method == 'getUpdates' else 8),
                    proxies=proxies, allow_redirects=False,
                )
            except requests.RequestException as exc:
                if primary:
                    routes.worker_failed()
                logging.warning('Telegram %s transport failure (%s)',
                                'Worker' if primary else 'VPN', type(exc).__name__)
                return self.error(502, 'Telegram transport unavailable; delivery outcome unknown')

        # A Worker failure changes the route for the next request only.
        if primary and (response.status_code >= 500 or response.status_code == 404):
            routes.worker_failed()
        if 300 <= response.status_code < 400:
            if primary:
                routes.worker_failed()
            return self.error(502, 'Unexpected upstream redirect')
        logging.info('Telegram route=%s method=%s status=%s',
                     'worker' if primary else 'vpn', method, response.status_code)
        return self.reply(response.status_code, response.content,
                          response.headers.get('Content-Type', 'application/json'))

    do_GET = forward
    do_POST = forward


class Server(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        # Avoid tracebacks from client disconnects or malformed requests.
        logging.warning('Telegram relay connection aborted')


def main():
    logging.basicConfig(level=logging.INFO, format='%(levelname)s %(message)s')
    worker = os.environ['TELEGRAM_RELAY_WORKER']
    vpn = os.environ['TELEGRAM_RELAY_VPN']
    if not re.fullmatch(r'https://[a-z0-9.-]+[.]workers[.]dev', worker):
        raise ValueError('Invalid Worker origin')
    if not re.fullmatch(r'http://(?:[0-9]{1,3}[.]){3}[0-9]{1,3}:[0-9]{1,5}', vpn):
        raise ValueError('Invalid VPN proxy')
    digest = os.environ['TELEGRAM_RELAY_TOKEN_SHA256']
    if not re.fullmatch(r'[a-f0-9]{64}', digest):
        raise ValueError('Invalid token digest')
    with Server((os.getenv('TELEGRAM_RELAY_LISTEN', '127.0.0.1'), 18089), Handler) as server:
        server.token_digest = digest
        server.routes = Routes(worker, vpn)
        server.serve_forever()


if __name__ == '__main__':
    main()
