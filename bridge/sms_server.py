"""Local web viewer for the phone's SMS: serves web/sms.html and a small JSON API on 127.0.0.1.

Run standalone:  python -m bridge.sms_server [--port 8766] [--open]
"""

import json
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import adb as adbmod
from . import sms as smsmod

WEB = Path(__file__).resolve().parent.parent / "web" / "sms.html"
DEFAULT_PORT = 8766

_lock = threading.Lock()
_adb: adbmod.Adb | None = None
_contacts: dict = {}
_contacts_at = 0.0
_threads_cache = {"at": 0.0, "data": None}


def _get_adb() -> adbmod.Adb:
    global _adb
    if _adb is None:
        _adb = adbmod.Adb()
    return _adb


def _contacts_cached(adb) -> dict:
    global _contacts, _contacts_at
    if time.time() - _contacts_at > 600 or not _contacts:
        _contacts = smsmod.fetch_contacts(adb)
        _contacts_at = time.time()
    return _contacts


DEFAULT_LIMIT = 5


def api_threads(limit: int = DEFAULT_LIMIT) -> dict:
    """Top conversations (newest first). limit=0 returns all of them."""
    with _lock:
        if _threads_cache["data"] is None or time.time() - _threads_cache["at"] >= 5:
            adb = _get_adb()
            if not adb.ensure(wait=2):
                raise ConnectionError("Phone not connected")
            try:
                contacts = _contacts_cached(adb)
                msgs = smsmod.fetch_messages(adb, since_ms=smsmod.now_ms() - 180 * 86400_000)
            finally:
                adbmod.release(adb)
            threads = smsmod.build_threads(msgs, contacts)
            for t in threads:
                t["display"] = t["name"] or smsmod.pretty_number(t["address"])
            data = {"threads": threads, "fetched_at": smsmod.now_ms()}
            _threads_cache.update(at=time.time(), data=data)
        all_threads = _threads_cache["data"]["threads"]
        out = all_threads if limit <= 0 else all_threads[:limit]
        return {"threads": out, "total_threads": len(all_threads),
                "fetched_at": _threads_cache["data"]["fetched_at"]}


def api_messages(thread_id: int, limit: int = DEFAULT_LIMIT) -> dict:
    """Messages in a conversation, oldest first. By default only the latest `limit`; limit=0 = all."""
    with _lock:
        adb = _get_adb()
        if not adb.ensure(wait=2):
            raise ConnectionError("Phone not connected")
        try:
            contacts = _contacts_cached(adb)
            msgs = smsmod.fetch_messages(adb, thread_id=thread_id)
        finally:
            adbmod.release(adb)
        total = len(msgs)
        if limit > 0:
            msgs = msgs[:limit]  # fetch is date DESC, so the first rows are the newest
        msgs.reverse()  # oldest first for display
        name = smsmod.contact_name(msgs[0]["address"], contacts) if msgs else ""
        return {"thread_id": thread_id, "messages": msgs, "total": total, "name": name,
                "address": smsmod.pretty_number(msgs[0]["address"]) if msgs else ""}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # quiet
        pass

    def _send(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self):
        if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
            return self._json({"error": "Use the Pairleaf link."}, 403)
        u = urlparse(self.path)
        if u.path.startswith("/api/"):
            key = self.headers.get("X-Pairleaf", "")
            if self.server.demo or not secrets.compare_digest(key.encode(), self.server.token.encode()):
                return self._json({"error": "Reopen Messages from Pairleaf."}, 403)
        try:
            if u.path in ("/", "/index.html"):
                self._send(200, WEB.read_bytes().replace(b'__MODE__', b'demo' if self.server.demo else b'live'), "text/html; charset=utf-8")
            elif u.path in ("/studio.js", "/demo.js", "/studio.css", "/leaf.svg"):
                mime = {".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml"}
                f = WEB.parent / u.path[1:]
                self._send(200, f.read_bytes(), mime[f.suffix] + "; charset=utf-8")
            elif u.path == "/api/threads":
                q = parse_qs(u.query)
                limit = int(q.get("limit", [str(DEFAULT_LIMIT)])[0])
                if limit < 0: raise ValueError
                self._json(api_threads(limit))
            elif u.path == "/api/messages":
                q = parse_qs(u.query)
                tid = int(q.get("thread_id", ["0"])[0])
                limit = int(q.get("limit", [str(DEFAULT_LIMIT)])[0])
                if tid <= 0 or limit < 0: raise ValueError
                self._json(api_messages(tid, limit))
            else:
                self._json({"error": "not found"}, 404)
        except ValueError:
            self._json({"error": "Invalid conversation or limit."}, 400)
        except ConnectionError as e:
            self._json({"error": str(e)}, 503)
        except Exception as e:
            self._json({"error": "Unable to read SMS. Check phone permissions and reconnect."}, 500)


def serve(port: int = DEFAULT_PORT, demo=False):
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    srv.daemon_threads = True
    srv.demo = demo
    srv.token = secrets.token_urlsafe(32)
    srv.url = f"http://127.0.0.1:{srv.server_port}/" + ("" if demo else "#" + srv.token)
    return srv


_start_lock = threading.Lock()


def start_in_background(port: int = DEFAULT_PORT):
    """Never send the browser to an unrelated process occupying the default port."""
    with _start_lock:
        srv = getattr(start_in_background, "_srv", None)
        if srv is None:
            try:
                srv = serve(port)
            except OSError:
                srv = serve(0)
            threading.Thread(target=srv.serve_forever, daemon=True, name="sms-server").start()
            start_in_background._srv = srv
        return srv.url


def main():
    import argparse
    import webbrowser
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--open", action="store_true")
    ap.add_argument("--demo", action="store_true", help="Sample messages only, no device access")
    a = ap.parse_args()
    with serve(a.port, demo=a.demo) as srv:
        if a.open:
            webbrowser.open(srv.url)
        else:
            print(f"Pairleaf Messages (keep link private) {srv.url}", flush=True)
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
