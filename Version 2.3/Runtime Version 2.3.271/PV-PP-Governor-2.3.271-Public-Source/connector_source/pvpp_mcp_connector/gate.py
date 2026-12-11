"""Gate client: HTTP over the Gate's Unix socket, one request per connection, as a configured principal. It never raises on a refusal:
it returns (status, body). It raises GateDown only when no usable answer came back."""
import http.client, json, secrets, socket, time


class GateDown(Exception):
    def __init__(self, code, detail=""):
        super().__init__(f"{code} {detail}".strip()); self.code, self.detail = code, detail


class _Unix(http.client.HTTPConnection):
    def __init__(self, path, timeout):
        super().__init__("localhost", timeout=timeout); self._path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX); self.sock.settimeout(self.timeout); self.sock.connect(self._path)


class GateClient:
    def __init__(self, sock_path, principals, timeout):
        self.sock_path, self.principals, self.timeout = sock_path, principals, timeout

    def call(self, role, path, body):
        h = {"Governor-API-Version": "1", "X-Governor-Principal": self.principals[role], "Content-Type": "application/json",
             "Idempotency-Key": f"{int(time.time() * 1000):013d}.{secrets.token_urlsafe(24)}"}
        c = _Unix(self.sock_path, self.timeout)
        try:
            c.request("POST", path, json.dumps(body).encode(), h)
            r = c.getresponse(); data = r.read()
        except socket.timeout: raise GateDown("TIMEOUT")
        except (OSError, http.client.HTTPException) as e: raise GateDown("UNREACHABLE", type(e).__name__)
        finally: c.close()
        try: js = json.loads(data)
        except ValueError: raise GateDown("BAD_RESPONSE", f"HTTP {r.status}")
        if not isinstance(js, dict): raise GateDown("BAD_RESPONSE", f"HTTP {r.status}")
        return r.status, js

    def get(self, role, path):
        """A health probe: GET with no body and no idempotency key, as the configured principal for `role`."""
        h = {"Governor-API-Version": "1", "X-Governor-Principal": self.principals[role]}
        c = _Unix(self.sock_path, self.timeout)
        try:
            c.request("GET", path, None, h)
            r = c.getresponse(); data = r.read()
        except socket.timeout: raise GateDown("TIMEOUT")
        except (OSError, http.client.HTTPException) as e: raise GateDown("UNREACHABLE", type(e).__name__)
        finally: c.close()
        try: js = json.loads(data)
        except ValueError: raise GateDown("BAD_RESPONSE", f"HTTP {r.status}")
        if not isinstance(js, dict): raise GateDown("BAD_RESPONSE", f"HTTP {r.status}")
        return r.status, js
