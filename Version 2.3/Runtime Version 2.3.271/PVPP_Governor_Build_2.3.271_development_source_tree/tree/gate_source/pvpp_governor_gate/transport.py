"""Linux Unix-domain HTTP foundation. TLS and client certificate validation are proxy duties."""
import json
import os
import re
import socket
import socketserver
import struct
import threading
from http.server import BaseHTTPRequestHandler
from pathlib import Path

from .gate import response

class UnixGate:
    def __init__(self, gate):
        self.gate = gate

    def __enter__(self):
        gate = self.gate

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.0'

            def setup(self):
                self.request.settimeout(2)
                super().setup()

            def log_message(self, *args):
                pass

            def _handle(self):
                _,uid,_ = struct.unpack('3i',self.request.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
                identities = self.headers.get_all('X-Governor-Principal',[])
                if uid != gate.config['ingress']['expected_proxy_uid'] or len(identities) != 1:
                    self._send(response('UNAUTHENTICATED',operating_mode=gate.wire_mode))
                    return
                lengths = self.headers.get_all('Content-Length',[])
                if self.headers.get_all('Transfer-Encoding') or len(lengths)>1 or (
                    lengths and not re.fullmatch(r'[0-9]{1,10}',lengths[0])
                ):
                    self._send(response('INVALID_INPUT',operating_mode=gate.wire_mode))
                    return
                length = int(lengths[0]) if lengths else 0
                if length > gate.config['limits']['body_bytes']:
                    self._send(response('REQUEST_TOO_LARGE',operating_mode=gate.wire_mode))
                    return
                if length and self.headers.get_content_type() != 'application/json':
                    self._send(response('UNSUPPORTED_MEDIA_TYPE',operating_mode=gate.wire_mode))
                    return
                raw = self.rfile.read(length)
                if len(raw) != length:
                    self._send(response('INVALID_INPUT',operating_mode=gate.wire_mode))
                    return
                self._send(gate.request(self.command,self.path,self.headers.items(),raw,principal=identities[0]))

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = do_HEAD = _handle

            def _send(self, result):
                status,data = result
                payload = json.dumps(data,separators=(',',':')).encode()
                self.send_response(status)
                self.send_header('Content-Type','application/json')
                self.send_header('Content-Length',str(len(payload)))
                self.end_headers()
                if self.command != 'HEAD':
                    self.wfile.write(payload)

        path = Path(gate.config['ingress']['socket_path'])
        if path.parent.stat().st_mode & 0o022:
            raise ValueError('socket directory must be private from other writers')
        self.server = socketserver.UnixStreamServer(str(path),Handler)
        self.path = path
        os.chmod(path,0o660)
        self.thread = threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.path.unlink(missing_ok=True)
