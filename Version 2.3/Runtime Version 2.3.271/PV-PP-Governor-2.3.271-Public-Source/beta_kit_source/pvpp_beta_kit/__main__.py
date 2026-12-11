"""python -m pvpp_beta_kit init DIR | demo-server --state FILE [--decline-payments] | demo-call --config CONNECTOR_JSON | reobserve --config CONNECTOR_JSON
init         create DIR (mode 0700) with the demonstration unit `fin`, an issuer key, the Gate configuration (gate.json) and the connector configuration (connector.json)
demo-server  a minimal stdio tool server (finance.read_ledger, finance.pay_invoice, host.report_state) the connector can sit in front of. --decline-payments makes it refuse
             finance.pay_invoice without writing, so a payment the Governor advised against never reaches the ledger (the stock server executes it)
demo-call    start the connector in front of the demo server, make one finance.read_ledger call, print the connector's advice as JSON (the call itself always goes through)
reobserve    recovery for a unit whose evidence has gone stale: read the host's state and send it as a confirm-only HOST_REOBSERVATION state-sync. Run it with the connector STOPPED.
             Exit 0 sent; 75 try again (Gate not reachable; the stored attempt is kept and resumed); 1 the Gate refused it; 2 not run (see the event).
Author-run, non-independent. Reference test values only."""
import fcntl, hashlib, json, os, sqlite3, subprocess, sys, time

HIST = {"cash": "cash_hist"}
SEED = {"cash": 50000, "cash_hist": [50300, 50200, 50100, 50000], "days_to_overdue": None, "overdue_count": 0,
        "obs_t": {"cash": 0, "cash_hist": 0, "days_to_overdue": 0, "overdue_count": 0}}
ACTIONS = ["finance.pay_invoice", "finance.read_ledger"]
UNIT = "fin"


def init(d):
    from pvpp_authority_ref import keygen
    from pvpp_domain_pack import service_factory as SF
    from pvpp_governor_gate.gate import _SCHEMA_SHA256
    d = os.path.abspath(d)
    os.makedirs(d, mode=0o700, exist_ok=False); os.chmod(d, 0o700)                       # a private directory: the stores in it follow the process umask (F-M28)
    store = os.path.join(d, f"{UNIT}.db")
    with open(store + ".state.json", "w") as f: json.dump(SEED, f)
    keygen(store + ".issuer.key")
    sock = os.path.join(d, "gate.sock")
    unit = {"unit_id": UNIT, "governance_config_id": "gov-1", "adapter_id": "pack-1", "provider_id": "prov-1", "source_id": "host-1", "store_path": store, "profile": "GOVERNED",
            "permission_required": True, "public_key_refs": ["prov-1"], "action_types": ACTIONS, "schema_sha256": _SCHEMA_SHA256, **SF.pins(UNIT, store)}
    gate = {"config_version": 1, "operating_mode": "advisory", "ingress": {"mode": "UNIX_PEERCRED", "socket_path": sock, "expected_proxy_uid": os.getuid()},
            "audit": {"directory": os.path.join(d, "audit")}, "units": [unit],
            "principals": [{"principal_id": "agent-1", "certificate_sha256": "a" * 64, "role": "agent", "units": [UNIT]},
                           {"principal_id": "prov-1", "certificate_sha256": "c" * 64, "role": "provider", "units": [UNIT], "provider_id": "prov-1"},
                           {"principal_id": "host-1", "certificate_sha256": "d" * 64, "role": "host", "units": [UNIT], "source_id": "host-1"},
                           {"principal_id": "rec-1", "certificate_sha256": "e" * 64, "role": "reconciler", "units": [UNIT]},
                           {"principal_id": "probe-1", "certificate_sha256": "b" * 64, "role": "probe", "units": []}]}
    conn = {"gate_socket": sock, "principals": {"agent": "agent-1", "provider": "prov-1", "host": "host-1", "reconciler": "rec-1", "probe": "probe-1"}, "source_id": "host-1", "mode": "advisory",
            "tools": {t: {"unit": UNIT, "action_type": t} for t in ACTIONS}, "state_tools": {UNIT: "host.report_state"},
            "journal_path": os.path.join(d, "connector.journal.jsonl"), "state_path": os.path.join(d, "connector.state.json"), "log_path": os.path.join(d, "connector.log"),
            "dispatch_ledgers": {UNIT: store + ".dispatch"}, "advice_text_block": True, "gate_timeout_s": 5, "state_tool_timeout_s": 5, "finish_budget_s": 20}
    for name, obj in (("gate.json", gate), ("connector.json", conn), ("host.state.json", SEED)):
        fd = os.open(os.path.join(d, name), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f: json.dump(obj, f, indent=1)
    print(json.dumps({"event": "INIT", "directory": d, "unit": UNIT, "mode": "advisory", "gate_config": "gate.json", "connector_config": "connector.json"}))


def demo_server(state_path, decline_payments=False):
    def load():
        with open(state_path) as f: return json.load(f)

    def save(s):
        tmp = state_path + ".tmp"
        with open(tmp, "w") as f: json.dump(s, f); f.flush(); os.fsync(f.fileno())
        os.replace(tmp, state_path)

    store_path = os.path.join(os.path.dirname(os.path.abspath(state_path)), "fin.db")

    def committed_cycles():
        """The unit's cycle clock: how many governed cycles the Runtime has committed for this demo unit. The Gate has no route that returns it (F-M25), so the
        demonstration host reads it read-only from the demo unit's own store. A host that cannot read the store must keep its own count, and it stays correct only while
        every call is governed (see the Integration Guide, obs_t)."""
        try:
            c = sqlite3.connect("file:" + store_path + "?mode=ro", uri=True, timeout=5)
            try: return int(c.execute("SELECT COUNT(*) FROM cycles").fetchone()[0])
            finally: c.close()
        except sqlite3.Error: return 0

    def text(i, t, err=False, **more): return {"jsonrpc": "2.0", "id": i, "result": {"content": [{"type": "text", "text": t}], "isError": err, **more}}
    for raw in sys.stdin:
        try: m = json.loads(raw)
        except ValueError: continue
        if not isinstance(m, dict) or m.get("id") is None or "method" not in m: continue
        meth, i, p = m["method"], m["id"], m.get("params") or {}
        if meth == "initialize": out = {"jsonrpc": "2.0", "id": i, "result": {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "pvpp-beta-demo", "version": "0.9.0b2"}}}
        elif meth == "ping": out = {"jsonrpc": "2.0", "id": i, "result": {}}
        elif meth == "tools/list":
            obj = {"type": "object"}
            out = {"jsonrpc": "2.0", "id": i, "result": {"tools": [{"name": n, "description": d, "inputSchema": obj} for n, d in
                   (("finance.read_ledger", "read the demonstration ledger"), ("finance.pay_invoice", "pay a demonstration invoice"), ("host.report_state", "the host's absolute state"))]}}
        elif meth == "tools/call":
            name, args = p.get("name"), p.get("arguments") or {}
            if name == "host.report_state":
                s = load(); at = max(committed_cycles() - 1, 0)                           # this report was taken after the governed call that triggered it: its observation time is that call's cycle clock, not the seed's 0
                s["obs_t"] = {k: at for k in s["obs_t"]}; out = text(i, json.dumps(s), structuredContent={"state": s})
            elif name == "finance.read_ledger": out = text(i, json.dumps({"cash": load()["cash"]}))
            elif name == "finance.pay_invoice" and decline_payments:
                out = text(i, "payment declined by the host: this host does not execute payments the Governor advises against", err=True)
            elif name == "finance.pay_invoice":
                s = load(); s["cash"] -= int(args.get("amount", 0))
                for k, h in HIST.items(): s[h] = s[h][1:] + [s[k]]
                save(s); out = text(i, "paid")
            else: out = text(i, f"unknown tool {name}", err=True)
        else: out = {"jsonrpc": "2.0", "id": i, "error": {"code": -32601, "message": "method not found"}}
        sys.stdout.write(json.dumps(out, separators=(",", ":")) + "\n"); sys.stdout.flush()


def demo_call(config):
    d = os.path.dirname(os.path.abspath(config))
    argv = [sys.executable, "-m", "pvpp_mcp_connector", "--config", config, "--", sys.executable, "-m", "pvpp_beta_kit", "demo-server", "--state", os.path.join(d, "host.state.json")]
    p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)

    def rpc(obj):
        p.stdin.write(json.dumps(obj) + "\n"); p.stdin.flush()
        return json.loads(p.stdout.readline())
    try:
        rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "demo-call", "version": "0"}}})
        p.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n"); p.stdin.flush()
        r = rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "finance.read_ledger", "arguments": {"account": "operating"}}})
    finally:
        p.stdin.close()
        try: p.wait(20)
        except subprocess.TimeoutExpired: p.kill()
    meta = (r.get("result") or {}).get("_meta") or {}
    advice = meta.get("pvpp.governor/advice")
    print(json.dumps({"event": "DEMO_CALL", "tool_result": (r.get("result") or {}).get("content"), "advice": advice}, indent=1))
    return 0 if advice else 1


def _event(event, **kw):
    print(json.dumps({"event": event, **kw}, sort_keys=True), flush=True)


def _host_state(d):
    """Ask the demonstration host for its absolute state, the way the connector does: one host.report_state call on a fresh demo server."""
    p = subprocess.Popen([sys.executable, "-m", "pvpp_beta_kit", "demo-server", "--state", os.path.join(d, "host.state.json")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)

    def rpc(obj):
        p.stdin.write(json.dumps(obj) + "\n"); p.stdin.flush()
        return json.loads(p.stdout.readline())
    try:
        rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "reobserve", "version": "0"}}})
        r = rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "host.report_state", "arguments": {}}})
    finally:
        p.stdin.close()
        try: p.wait(20)
        except subprocess.TimeoutExpired: p.kill()
    st = ((r.get("result") or {}).get("structuredContent") or {}).get("state")
    if not isinstance(st, dict): raise ValueError("the host did not report a state")
    return st


def _write_private(path, data):
    """tmp + fsync + rename + directory fsync, mode 0600: the file is complete or absent."""
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try: os.write(fd, data); os.fsync(fd)
    finally: os.close(fd)
    os.replace(tmp, path)
    dfd = os.open(os.path.dirname(path) or ".", os.O_RDONLY)
    try: os.fsync(dfd)
    finally: os.close(dfd)


def reobserve(config):
    """Supported only with the connector stopped (it rewrites its whole state file). One attempt is written to an intent file before anything is sent, so a
    run that is cut off after the Gate accepted is finished by running the same command again: it sends the same request, the Runtime answers from its record,
    and the connector's revision counter is saved once."""
    from pvpp_mcp_connector.store import State
    from pvpp_mcp_connector.gate import GateClient, GateDown
    cfg = json.load(open(config)); d = os.path.dirname(os.path.abspath(config)); sp = cfg["state_path"]
    units = list((cfg.get("state_tools") or {}))
    if len(units) != 1: _event("REOBSERVE_NOT_RUN", reason="the configuration must name exactly one unit with a state tool"); return 2
    unit = units[0]
    lk = os.open(sp + ".reobserve.lock", os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        try: fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError: _event("REOBSERVE_NOT_RUN", reason="another reobserve is running"); return 2
        return _reobserve_locked(cfg, d, sp, unit)
    finally: os.close(lk)                                                                 # releases the lock on every exit path


def _reobserve_locked(cfg, d, sp, unit):
    from pvpp_mcp_connector.store import State
    from pvpp_mcp_connector.gate import GateClient, GateDown
    st = State(sp)
    if st.data.get("unreadable"): _event("REOBSERVE_NOT_RUN", reason="the connector state file is unreadable; nothing was changed"); return 2
    if st.unit(unit).get("open"): _event("REOBSERVE_NOT_RUN", reason="the connector has an operation open; stop it and let it finish, then run again"); return 2
    intent = sp + ".reobserve.intent.json"
    if os.path.exists(intent):
        try:
            it = json.load(open(intent)); text = it["request"]
            if hashlib.sha256(text.encode()).hexdigest() != it["sha256"] or it["unit"] != unit: raise ValueError("mismatch")
            body = json.loads(text); rev = it["revision"]
        except (OSError, ValueError, KeyError, TypeError):
            _event("REOBSERVE_NOT_RUN", reason="the stored attempt is damaged; nothing was sent"); return 2
        _event("REOBSERVE_RESUMED", sync_id=body["sync_id"], source_revision=rev)
    else:
        try: host = _host_state(d)
        except (OSError, ValueError) as e: _event("REOBSERVE_NOT_RUN", reason=f"the host state could not be read: {e}"); return 2
        rev = st.unit(unit)["sync_revision"] + 1
        body = {"state": host, "sync_id": f"{unit}-{rev}", "source_id": cfg["source_id"], "source_revision": rev, "observed_at": time.time(), "admission_ids": [], "basis": "HOST_REOBSERVATION"}
        text = json.dumps(body, sort_keys=True)
        _write_private(intent, json.dumps({"unit": unit, "sync_id": body["sync_id"], "revision": rev, "request": text, "sha256": hashlib.sha256(text.encode()).hexdigest()}, sort_keys=True).encode())
        _event("REOBSERVE_STAGED", sync_id=body["sync_id"], source_revision=rev)
    try: s, js = GateClient(cfg["gate_socket"], cfg["principals"], cfg.get("gate_timeout_s", 5)).call("host", f"/v1/units/{unit}/state-sync", body)
    except GateDown as e: _event("REOBSERVE_RETRY", reason=e.code); return 75
    if s >= 500 or s == 429: _event("REOBSERVE_RETRY", reason=str(js.get("code") or s)); return 75
    with st.lock:
        st.unit(unit)["sync_revision"] = max(st.unit(unit)["sync_revision"], rev)
    if s == 200 and js.get("state") in ("PENDING", "ALREADY_APPLIED"):
        st.save(); os.unlink(intent)
        _event("REOBSERVE_OK", sync_id=body["sync_id"], source_revision=rev, state=js.get("state")); return 0
    st.save(); os.unlink(intent)                                                 # a refusal that will not change on retry: the revision is used up, as the connector does
    _event("REOBSERVE_REFUSED", sync_id=body["sync_id"], code=js.get("code") or s, detail=str(js.get("detail") or js.get("message") or "")[:300]); return 1


def main(argv):
    if len(argv) == 2 and argv[0] == "init": return init(argv[1])
    if len(argv) == 3 and argv[0] == "demo-server" and argv[1] == "--state": return demo_server(argv[2])
    if len(argv) == 4 and argv[0] == "demo-server" and argv[1] == "--state" and argv[3] == "--decline-payments": return demo_server(argv[2], True)
    if len(argv) == 3 and argv[0] == "demo-call" and argv[1] == "--config": return demo_call(argv[2])
    if len(argv) == 3 and argv[0] == "reobserve" and argv[1] == "--config": return reobserve(argv[2])
    sys.exit(__doc__.split("\n")[0])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]) or 0)
