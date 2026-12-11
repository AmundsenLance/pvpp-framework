"""Build 2.3.268 fake Gate (TEST ONLY, standard library): a Unix-socket HTTP server that answers every request from a script, so the
connector's fail-open paths can be exercised for causes the real service will not produce on demand. Author-run, non-independent."""
import http.server, json, os, socketserver, threading, time


class _H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *a): pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0); body = self.rfile.read(n) if n else b""
        self.server.seen.append((self.path, self.headers.get("X-Governor-Principal"), body))
        mode = self.server.script
        if mode == "hang": time.sleep(30)
        status, payload = {"audit": (503, {"outcome": "DENIED", "code": "AUDIT_UNAVAILABLE", "request_id": "f1", "operating_mode": "ADVISORY"}),
                           "overload": (429, {"outcome": "DENIED", "code": "OVERLOADED", "request_id": "f2", "operating_mode": "ADVISORY"}),
                           "garbage": (200, None), "html": (500, None)}.get(mode, (500, None))
        data = b"<html>not json</html>" if payload is None else json.dumps(payload).encode()
        self.send_response(status); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(data))); self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST


class FakeGate:
    def __init__(self, sock, script):
        self.sock = sock
        if os.path.exists(sock): os.remove(sock)
        self.srv = socketserver.ThreadingUnixStreamServer(sock, _H); self.srv.script = script; self.srv.seen = []; self.srv.daemon_threads = True
        self.t = threading.Thread(target=self.srv.serve_forever, daemon=True)

    @property
    def seen(self): return self.srv.seen

    def __enter__(self): self.t.start(); return self

    def __exit__(self, *a):
        self.srv.shutdown(); self.srv.server_close()
