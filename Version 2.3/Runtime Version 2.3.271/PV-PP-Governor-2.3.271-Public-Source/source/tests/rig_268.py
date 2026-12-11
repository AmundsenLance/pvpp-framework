"""Build 2.3.268 test rig: the real Governor service (python -m pvpp_governor_service) started with the reference pack and the
Build 267 issuer, one process, a Unix socket, driven over HTTP as a configured principal. Linux only (SO_PEERCRED).
Author-run, non-independent. Reference test values only."""
import http.client, json, os, pathlib, socket, subprocess, sys, time

HERE = pathlib.Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parent
PATHS = [str(SRC), str(ROOT / "gate_source"), str(ROOT / "service_source"), str(ROOT / "pack_source"), str(ROOT / "authority_source")]
for p in PATHS + [str(HERE)]:
    if p not in sys.path: sys.path.insert(0, p)

import flow_267 as FL                                                          # noqa: E402
from pvpp_governor_gate.gate import _SCHEMA_SHA256                             # noqa: E402
from pvpp_domain_pack import service_factory as SF                             # noqa: E402
from pvpp_authority_ref import keygen                                          # noqa: E402

PROV = SF.F.PROV
ACTIONS = {"fin": ["finance.pay_invoice", "finance.read_ledger"], "com": ["comms.send_email"],
           "rec": ["records.read_record", "records.archive_record", "records.delete_record"]}
SEED = {"fin": "A1", "com": "A2", "rec": "A3"}
PRINCIPALS = {"agent": "agent-1", "provider": "prov-1", "host": "host-1", "reconciler": "rec-1", "probe": "probe-1"}


class RigError(RuntimeError):
    pass


class _UC(http.client.HTTPConnection):
    def __init__(self, path):
        super().__init__("localhost"); self._p = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX); self.sock.settimeout(30); self.sock.connect(self._p)


class Rig:
    """One Gate service over a Unix socket with the units in `units`. `window` is the issuer window in seconds, written beside each store."""

    def __init__(self, tmp, units=("fin", "com", "rec"), mode="advisory", states=None, window=None, tag="rig"):
        self.tmp = pathlib.Path(tmp); self.tmp.mkdir(parents=True, exist_ok=True); os.chmod(self.tmp, 0o700)
        self.units, self.mode, self.window, self.proc = list(units), mode, window, None
        self.sock = str(self.tmp / "gate.sock"); self.audit = self.tmp / "audit"; self.cfg_path = self.tmp / "gate.json"
        self.stores, self.seed, self.n = {}, {}, 0
        for u in self.units:
            st = (states or {}).get(u) or FL.first(SEED[u])["state"]
            self.seed[u] = st; store = str(self.tmp / f"{u}.db"); self.stores[u] = store
            with open(store + ".state.json", "w") as f: json.dump(st, f)
            keygen(store + ".issuer.key")
            if window is not None:
                with open(store + ".issuer.window", "w") as f: json.dump({"seconds": window}, f)
        self.write_config()

    def write_config(self):
        units = []
        for u in self.units:
            units.append({"unit_id": u, "governance_config_id": "gov-1", "adapter_id": "pack-1", "provider_id": "prov-1", "source_id": "host-1",
                          "store_path": self.stores[u], "profile": "GOVERNED", "permission_required": True, "public_key_refs": ["prov-1"],
                          "action_types": ACTIONS[u], "schema_sha256": _SCHEMA_SHA256, **SF.pins(u, self.stores[u])})
        cfg = {"config_version": 1, "operating_mode": self.mode,
               "ingress": {"mode": "UNIX_PEERCRED", "socket_path": self.sock, "expected_proxy_uid": os.getuid()},
               "audit": {"directory": str(self.audit)}, "units": units,
               "principals": [{"principal_id": "agent-1", "certificate_sha256": "a" * 64, "role": "agent", "units": self.units},
                              {"principal_id": "prov-1", "certificate_sha256": "c" * 64, "role": "provider", "units": self.units, "provider_id": "prov-1"},
                              {"principal_id": "host-1", "certificate_sha256": "d" * 64, "role": "host", "units": self.units, "source_id": "host-1"},
                              {"principal_id": "rec-1", "certificate_sha256": "e" * 64, "role": "reconciler", "units": self.units},
                              {"principal_id": "probe-1", "certificate_sha256": "b" * 64, "role": "probe", "units": []}]}
        with open(self.cfg_path, "w") as f: json.dump(cfg, f)

    def start(self):
        env = dict(os.environ, PYTHONPATH=":".join(PATHS))
        self.err = open(self.tmp / "service.stderr", "w")
        self.proc = subprocess.Popen([sys.executable, "-m", "pvpp_governor_service", "--config", str(self.cfg_path),
                                      "--factory", "pvpp_domain_pack.service_factory:factory"], env=env, stderr=self.err)
        t = time.time()
        while time.time() - t < 30 and not os.path.exists(self.sock):
            if self.proc.poll() is not None: raise RigError("service exited %s: %s" % (self.proc.returncode, (self.tmp / "service.stderr").read_text()[:400]))
            time.sleep(0.1)
        if not os.path.exists(self.sock): raise RigError("socket did not appear")
        time.sleep(0.3)
        return self

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try: self.proc.wait(10)
            except subprocess.TimeoutExpired: self.proc.kill(); self.proc.wait(5)
        if getattr(self, "err", None): self.err.close()

    def __enter__(self): return self.start()
    def __exit__(self, *a): self.stop()

    def key(self):
        self.n += 1
        return f"{int(time.time() * 1000):013d}.{os.getpid():08d}{self.n:014d}"

    def call(self, method, path, body=None, principal="agent-1", key="auto"):
        h = {"Governor-API-Version": "1", "X-Governor-Principal": principal}
        if method == "POST": h["Content-Type"] = "application/json"
        if key == "auto" and method == "POST": h["Idempotency-Key"] = self.key()
        elif key not in ("auto", None): h["Idempotency-Key"] = key
        c = _UC(self.sock)
        try:
            c.request(method, path, json.dumps(body) if body is not None else None, h)
            r = c.getresponse(); data = r.read()
        finally: c.close()
        try: js = json.loads(data)
        except Exception: js = {"_raw": data.decode("utf-8", "replace")}
        return r.status, js

    def audit_rows(self, name):
        p = self.audit / name
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []

    def store_rows(self, unit, sql):
        import sqlite3
        db = sqlite3.connect(self.stores[unit])
        try: return db.execute(sql).fetchall()
        finally: db.close()
