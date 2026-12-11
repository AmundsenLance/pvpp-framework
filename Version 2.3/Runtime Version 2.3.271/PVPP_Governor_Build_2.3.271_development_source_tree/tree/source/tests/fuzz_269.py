"""Build 2.3.269 fuzz smoke (unit U2): a seeded, reproducible generator and runner against the real Gate service over its Unix socket.
Case (seed, target, i) is a pure function: the same three values give the same bytes on any machine, with real ids replaced by placeholders
that are filled in at send time. Oracle per answer: JSON with the closed shape; a refusal's code is in the closed vocabulary and, for a
documented route and status, in that status's code list; a success has a known outcome. Per target: the service stays alive and answers a live probe,
both audit journals still verify, and a normal transaction still works afterwards. Author-run, non-independent. Reference test values only."""
import base64, copy, hashlib, http.client, json, math, os, pathlib, random, re, socket, sys, time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import rig_268 as R                                                            # noqa: E402
import flow_267 as FL                                                          # noqa: E402

API = json.load(open(R.ROOT / "gate_source" / "pvpp_governor_gate" / "gate_api_v0.4.1.json"))
VOCAB = set(API["$defs"]["Refusal"]["properties"]["code"]["enum"])
OUTCOMES = set(API["$defs"]["Refusal"]["properties"]["outcome"]["enum"]) | {"OK"}
TARGETS = ["propose", "decide", "issue", "redeem", "receipt", "reconcile", "state-sync", "health"]
ROUTE = {"propose": "propose", "decide": "decide", "issue": "permit", "redeem": "permit", "receipt": "receipt", "reconcile": "reconcile", "state-sync": "state-sync"}
WHO = {"propose": "agent-1", "decide": "agent-1", "issue": "agent-1", "redeem": "prov-1", "receipt": "prov-1", "reconcile": "rec-1", "state-sync": "host-1", "health": "probe-1"}
PRINCIPALS = ["agent-1", "prov-1", "host-1", "rec-1", "probe-1", "nobody", "", "AGENT-1", "agent-1 ", "agent-1,prov-1"]
FUZZ_UNIT = "com"
WEIRD = [None, True, False, 0, -1, 1, 2 ** 31, 2 ** 63, 2 ** 64, -(2 ** 63), 1.5, -0.0, 1e308, 1e-308, "", " ", "0", "null", "true", "NaN", "Infinity", "-Infinity",
         "x" * 300, "é" * 100, "\u0000", "\ud800", "\U0001f600", "../../etc/passwd", "'; drop table admissions; --", "{{7*7}}", "%s%s%s", "\n\r\n", "\\u0000", [], [None], [[]],
         [1, 2, 3], {}, {"a": {"b": {"c": []}}}, "@PROPOSAL@", "@DECISION@", "@PERMIT@", "@ADMISSION@", "@EFFECT@", "@RECORD@", "ISSUE", "REDEEM", "issue", "0" * 64, "f" * 64, "G" * 64]


def _bodies():
    com = FL.first("A2")["call"]
    sync_state = FL.first("A2")["state"]
    prov = {"provider_id": "prov-1", "admission_id": "@ADMISSION@", "record_id": "@RECORD@", "effect_sha256": "@EFFECT@", "status": "EFFECT", "signature": "@SIG@"}
    return {"propose": com, "decide": {"proposal_id": "@PROPOSAL@"}, "issue": {"mode": "ISSUE", "decision_id": "@DECISION@"},
            "redeem": {"mode": "REDEEM", "permit_id": "@PERMIT@", "effect_sha256": "@EFFECT@"}, "receipt": {"admission_id": "@ADMISSION@", "receipt": prov},
            "reconcile": {"admission_id": "@ADMISSION@"},
            "state-sync": {"state": sync_state, "sync_id": "s-1", "source_id": "host-1", "source_revision": 1, "observed_at": 1.0e9, "admission_ids": ["@ADMISSION@"]}}


BODIES = _bodies()


def _paths(o, p=()):
    out = [p]
    if isinstance(o, dict):
        for k, v in o.items(): out += _paths(v, p + (k,))
    elif isinstance(o, list):
        for i, v in enumerate(o): out += _paths(v, p + (i,))
    return out


def _get(o, p):
    for k in p: o = o[k]
    return o


def _set(o, p, v):
    if not p: return v
    c = _get(o, p[:-1]); c[p[-1]] = v
    return o


def weird(r):
    return copy.deepcopy(r.choice(WEIRD))                                      # never share a mutable value between cases


def mutate_obj(r, obj):
    obj = json.loads(json.dumps(obj))
    for _ in range(r.choice([0, 1, 1, 1, 2, 3, 5])):
        ps = _paths(obj); p = r.choice(ps); kind = r.randrange(7)
        try:
            if kind == 0 and p: parent = _get(obj, p[:-1]); (parent.pop(p[-1]) if isinstance(parent, dict) else parent.pop(p[-1]))
            elif kind == 1: obj = _set(obj, p, weird(r))
            elif kind == 2:
                t = _get(obj, p)
                if isinstance(t, dict): t[r.choice(["extra", "mode", "unit", "__proto__", "", "a" * 100])] = weird(r)
            elif kind == 3:
                t = _get(obj, p)
                if isinstance(t, str) and t: i = r.randrange(len(t)); obj = _set(obj, p, t[:i] + r.choice(["", "\x00", "ä", "\"", "\\", " "]) + t[i + 1:])
            elif kind == 4:
                t = _get(obj, p)
                if isinstance(t, str): obj = _set(obj, p, t * r.choice([2, 50, 500]))
            elif kind == 5: obj = _set(obj, p, [_get(obj, p)])
            elif kind == 6 and p: parent = _get(obj, p[:-1]); (parent.__setitem__(r.choice(list(parent)) if isinstance(parent, dict) and parent else 0, weird(r)) if isinstance(parent, dict) else None)
        except (KeyError, IndexError, TypeError, ValueError): pass
    return obj


def serialize(r, obj):
    v = r.randrange(16)
    if v < 9: return json.dumps(obj, sort_keys=True).encode()
    if v == 9: return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "surrogatepass")
    if v == 10:
        b = json.dumps(obj).encode(); return b[: r.randrange(len(b) + 1)]
    if v == 11:
        b = bytearray(json.dumps(obj).encode())
        if b: b[r.randrange(len(b))] = r.randrange(256)
        return bytes(b)
    if v == 12: return b"\xef\xbb\xbf" + json.dumps(obj).encode()
    if v == 13: return json.dumps(obj).encode() + r.choice([b"x", b" {}", b"\n", b"\x00", b"]"])
    if v == 14 and isinstance(obj, dict) and obj:
        k = r.choice(list(obj)); return ("{" + json.dumps(k) + ":" + json.dumps(weird(r)) + "," + json.dumps(k) + ":" + json.dumps(obj[k]) + "}").encode()
    return (" " * r.randrange(0, 5000) + json.dumps(obj)).encode()


def make_case(seed, target, i):
    """A pure function of (seed, target, i). Returns a dict of plain values (bytes as base64) for the record."""
    r = random.Random(f"{seed}:{target}:{i}")
    principal = WHO[target] if r.random() < 0.85 else r.choice(PRINCIPALS)
    headers = {"Governor-API-Version": "1", "X-Governor-Principal": principal}
    if target == "health":
        method, path, body = "GET", "/v1/health?probe=" + r.choice(["live", "live", "ready", "ready", "", "LIVE", "x", "live&probe=ready", "live%00", "a" * 3000]), b""
        if r.random() < 0.1: path = r.choice(["/v1/health", "/v1/health/", "/v1/healthz", "/v1//health?probe=live", "/v1/health?" + "p=1&" * 500])
        if r.random() < 0.1: method = r.choice(["POST", "PUT", "DELETE", "HEAD", "PATCH"])
    else:
        unit = FUZZ_UNIT if r.random() < 0.9 else r.choice(["fin", "", "COM", "com/", "../com", "%63om", "com%00", "c" * 5000, "ünï", "com?x=1", "rec"])
        route = ROUTE[target] if r.random() < 0.96 else r.choice(["PROPOSE", "propose/", "/propose", "permit/x", "", "state_sync", "x" * 200])
        method, path = ("POST" if r.random() < 0.95 else r.choice(["GET", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"])), f"/v1/units/{unit}/{route}"
        obj = BODIES[target] if r.random() < 0.08 else mutate_obj(r, BODIES[target])
        body = serialize(r, obj)
        if r.random() < 0.003: body = b"{" + b" " * (3 * 1024 * 1024) + b"}"                  # an oversize body, rarely
        headers["Content-Type"] = "application/json" if r.random() < 0.93 else r.choice(["", "text/plain", "application/json; charset=utf-16", "application/json;charset=utf-8", "APPLICATION/JSON", "application/x-www-form-urlencoded", "x" * 500])
        if r.random() < 0.97: headers["Idempotency-Key"] = "@KEY@" if r.random() < 0.9 else r.choice(["", "x", "0" * 36, "é" * 40, "9" * 300, " "])
    if r.random() < 0.04: headers["Governor-API-Version"] = r.choice(["", "2", "0", "1 ", "01", "1.0", "x" * 300])
    if r.random() < 0.02: headers.pop("Governor-API-Version")
    if r.random() < 0.02: headers.pop("X-Governor-Principal")
    if r.random() < 0.05: headers["X-Extra-" + str(r.randrange(100))] = r.choice(["a", "b" * 2000, ""])
    return {"seed": seed, "target": target, "i": i, "method": method, "path": path, "headers": headers, "body_b64": base64.b64encode(body).decode()}


def case_digest(seed, target, n):
    h = hashlib.sha256()
    for i in range(n): h.update(json.dumps(make_case(seed, target, i), sort_keys=True).encode())
    return h.hexdigest()


class _UC(http.client.HTTPConnection):
    def __init__(self, path):
        super().__init__("localhost", timeout=30); self._p = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX); self.sock.settimeout(30); self.sock.connect(self._p)


def _early_refusal(case, headers, body):
    """True when the Gate's transport refuses from the headers alone, before it reads the body (so it may close with the body unread)."""
    hv = {k.lower(): v for k, v in headers.items()}
    ctype = hv.get("content-type", "").split(";")[0].strip().lower()
    return bool(len(body) > 65536 or (body and ctype != "application/json") or "x-governor-principal" not in hv)


def send(sock, case, pool, key):
    """Returns (status, parsed_json_or_None, raw_len) or ('UNSENDABLE', reason) for something http.client itself refuses."""
    fill = lambda b: b.replace(b"@PROPOSAL@", pool["proposal"]).replace(b"@DECISION@", pool["decision"]).replace(b"@PERMIT@", pool["permit"]).replace(b"@ADMISSION@", pool["admission"]).replace(b"@EFFECT@", pool["effect"]).replace(b"@RECORD@", pool["record"]).replace(b"@SIG@", pool["sig"]).replace(b"@KEY@", key)   # noqa: E731
    body = fill(base64.b64decode(case["body_b64"]))
    headers = {k: fill(v.encode("utf-8")).decode("utf-8", "replace") for k, v in case["headers"].items()}
    path = fill(case["path"].encode("utf-8")).decode("utf-8", "replace")
    c = _UC(sock)
    try:
        c.putrequest(case["method"], path.encode("utf-8").decode("latin-1") if False else path, skip_host=False, skip_accept_encoding=True)
        for k, v in headers.items(): c.putheader(k, v)
        if body or case["method"] in ("POST", "PUT", "PATCH"): c.putheader("Content-Length", str(len(body)))
        try:
            c.endheaders(body)
        except (BrokenPipeError, ConnectionResetError):
            if not _early_refusal(case, headers, body): raise                                  # a request the headers alone do not refuse must be read and answered
            # the Gate refuses on the headers (413, 415, 401) at once and closes without reading the body; a client still writing may see a reset
        r = c.getresponse(); data = r.read()
    except (ValueError, UnicodeEncodeError, http.client.InvalidURL) as e:
        return "UNSENDABLE", type(e).__name__
    except (BrokenPipeError, ConnectionResetError, http.client.RemoteDisconnected) as e:
        if _early_refusal(case, headers, body): return "OVERSIZE_CLOSED", type(e).__name__
        raise
    finally: c.close()
    try: js = json.loads(data)
    except Exception: js = None
    return r.status, js, len(data)


def refusal_codes_for(method, path, status):
    m = re.match(r"^/v1/units/com/(propose|decide|permit|receipt|reconcile|state-sync)$", path)
    if method == "POST" and m:
        ep = API["x-endpoints"].get(f"POST /v1/units/{{unit_id}}/{m.group(1)}", {})
        by = ep.get("refusalByStatus", {}).get(str(status))
        if by:
            for part in by.get("allOf", []):
                e = part.get("properties", {}).get("code", {}).get("enum")
                if e: return set(e)
    return None


def judge(case, res, pool_ids=()):
    """None when the answer is acceptable, else a short reason."""
    if res[0] in ("UNSENDABLE", "OVERSIZE_CLOSED"): return None
    status, js, n = res
    if case["method"] == "HEAD":                                                                 # a HEAD answer has no body by definition: only the status can be checked
        return None if 400 <= status < 600 else f"HEAD answered {status}"
    if js is None: return f"not JSON (status {status}, {n} bytes)"
    if not isinstance(js, dict): return "not an object"
    for k in ("request_id", "api_version", "profile", "outcome"):
        if k not in js: return f"missing {k} (status {status})"
    if js["outcome"] not in OUTCOMES: return f"unknown outcome {js['outcome']!r}"
    if not isinstance(js["request_id"], str) or not re.fullmatch(r"[0-9a-f]{32}", js["request_id"]): return "bad request_id"
    if status >= 400:
        if js.get("code") not in VOCAB: return f"code {js.get('code')!r} not in the closed vocabulary (status {status})"
        allowed = refusal_codes_for(case["method"], case["path"], status)
        if allowed is not None and js["code"] not in allowed: return f"code {js['code']} not allowed with status {status} on this route"
    elif status >= 300: return f"unexpected status {status}"
    return None


def verify_journals(g):
    from pvpp_governor_gate.validation import canonical
    out = {}
    for name in ("front.jsonl", "caller.jsonl"):
        anchor, n = "0" * 64, 0
        for line in (g.audit / name).read_text().splitlines():
            row = json.loads(line); digest = row.pop("hash")
            if row["previous"] != anchor or hashlib.sha256(canonical(row)).hexdigest() != digest: return {name: f"chain broken at row {n}"}
            anchor, n = digest, n + 1
        out[name] = n
    return out


def make_pool(g):
    """One cycle on the fuzz unit taken to ISSUE, so valid-looking ids exist. Returns bytes values."""
    s, p = g.call("POST", f"/v1/units/{FUZZ_UNIT}/propose", FL.first("A2")["call"]); assert s == 200, p
    s, d = g.call("POST", f"/v1/units/{FUZZ_UNIT}/decide", {"proposal_id": p["proposal_id"]}); assert s == 200 and d["state"] == "SELECTED", d
    s, i = g.call("POST", f"/v1/units/{FUZZ_UNIT}/permit", {"mode": "ISSUE", "decision_id": d["decision_id"]}); assert s == 200, i
    sig = R.PROV.sign({"provider_id": "prov-1", "admission_id": i["admission_id"], "record_id": i["grant"]["record_id"], "effect_sha256": i["effect_sha256"], "status": "EFFECT"})["signature"]
    return {"proposal": p["proposal_id"].encode(), "decision": d["decision_id"].encode(), "permit": i["permit_id"].encode(), "admission": i["admission_id"].encode(),
            "effect": i["effect_sha256"].encode(), "record": i["grant"]["record_id"].encode(), "sig": sig.encode()}


def run_target(tmp, target, n, seed, start=0, record_cases=False):
    """One fresh service per target. Returns a result dict."""
    out = {"target": target, "seed": seed, "n": n, "start": start, "failures": [], "tally": {}, "unsendable": 0, "case_digest": case_digest(seed, target, min(n, 2000))}
    t0 = time.time()
    with R.Rig(tmp / f"g-{target}", units=("fin", "com")) as g:
        pool = make_pool(g)
        for i in range(start, start + n):
            case = make_case(seed, target, i)
            key = g.key().encode()
            try:
                res = send(g.sock, case, pool, key)
            except (OSError, http.client.HTTPException, TimeoutError) as e:
                out["failures"].append({"i": i, "reason": "NO ANSWER: " + type(e).__name__ + " " + str(e)[:80], "case": case}); res = None
                if g.proc.poll() is not None: out["failures"][-1]["reason"] += " (the service exited)"; break
            if res is None: continue
            if res[0] == "UNSENDABLE": out["unsendable"] += 1; continue
            if res[0] == "OVERSIZE_CLOSED": out["early_refusal_closed"] = out.get("early_refusal_closed", 0) + 1; continue
            why = judge(case, res)
            k = f"{res[0]}:{(res[1] or {}).get('code') or (res[1] or {}).get('state')}"
            out["tally"][k] = out["tally"].get(k, 0) + 1
            if why and len(out["failures"]) < 25: out["failures"].append({"i": i, "reason": why, "status": res[0], "case": case})
            if (i + 1) % 1000 == 0:
                s, b = g.call("GET", "/v1/health?probe=live", principal="probe-1")
                if s != 200: out["failures"].append({"i": i, "reason": f"live probe after {i + 1} cases: {s} {b.get('code')}"})
        out["service_alive"] = g.proc.poll() is None
        s, b = g.call("GET", "/v1/health?probe=live", principal="probe-1"); out["live_probe"] = [s, b.get("state") or b.get("code")]
        try:
            out["journals"] = verify_journals(g)
        except Exception as e: out["journals"] = "UNREADABLE:" + type(e).__name__
        try:                                                                          # the same unit the fuzz addressed: settle the pool cycle, then a whole new cycle on it
            from test_attacks_269 import Cyc, P
            c = Cyc.__new__(Cyc); c.g, c.u, c.agent = g, FUZZ_UNIT, "agent-1"
            sid = pool["permit"].decode(); adm = pool["admission"].decode(); eff = pool["effect"].decode()
            P(g, FUZZ_UNIT, "permit", {"mode": "REDEEM", "permit_id": sid, "effect_sha256": eff}, "prov-1")     # the fuzz may already have redeemed it legitimately: that is fine
            rc = R.PROV.sign({"provider_id": "prov-1", "admission_id": adm, "record_id": pool["record"].decode(), "effect_sha256": eff, "status": "EFFECT"})
            P(g, FUZZ_UNIT, "receipt", {"admission_id": adm, "receipt": rc}, "prov-1")                            # likewise
            s_k, r_k = P(g, FUZZ_UNIT, "reconcile", {"admission_id": adm}, "rec-1")
            # RECONCILED_NO_EFFECT: the pool grant lapsed during a long run; the unit is then settled and free
            if r_k.get("state") not in ("RECONCILED_EFFECT", "RECONCILED_NO_EFFECT"):           
                out["same_unit_decide_afterwards"] = f"pool cycle not reconcilable: {s_k} {r_k.get('code') or r_k.get('state')}"
            else:
                Cyc(g, FUZZ_UNIT).settle(); out["same_unit_decide_afterwards"] = "WORKS"
        except Exception as e: out["same_unit_decide_afterwards"] = "FAILED:" + type(e).__name__ + ":" + str(e)[:200]
        try:
            from test_attacks_269 import Cyc
            Cyc(g, "fin").settle(); out["normal_transaction_afterwards"] = "WORKS"
        except Exception as e: out["normal_transaction_afterwards"] = "FAILED:" + type(e).__name__ + ":" + str(e)[:200]
    out["seconds"] = round(time.time() - t0, 1)
    return out


# ------------------------------------------------------------------------------------------------------------------ the connector's input line
FUZZ_SERVER = str(HERE / "fuzz_server_269.py")
ADVICE_STATES = {"SELECTED", "NOT_SELECTED", "OBSERVED", "NOT_GOVERNED", "UNIT_BUSY", "UNIT_STRANDED", "GOVERNOR_UNAVAILABLE", "NOT_ADVISED"}
RPC_METHODS = ["initialize", "ping", "tools/list", "tools/call", "tools/call", "tools/call", "resources/list", "nosuch/method", "notifications/initialized", "", None, 7, ["tools/call"]]
IDS = [1, 2, 3, "a", "", 0, -1, 2 ** 53, 2 ** 70, 1.5, None, True, [1], {"a": 1}, "pvpp.governor/internal/1", "é", "x" * 200]
TOOLS_NAMES = ["echo", "echo", "echo", "fail", "rpcerr", "meta", "ask-not", "", None, 5, ["echo"], "x" * 300, "Echo", "echo ", "host.report_state"]


def connector_line(seed, i):
    """A pure function of (seed, i): one text line for the connector's stdin."""
    r = random.Random(f"{seed}:connector:{i}")
    v = r.randrange(20)
    if v < 3: return "".join(r.choice("abc {}[]\":,0123456789\té中") for _ in range(r.randrange(0, 200)))
    if v == 3: return r.choice(["", " ", "null", "true", "[]", "[{}]", "\"x\"", "0", "{", "}", "{}", "[1,2,3]", "﻿{}", "{\"jsonrpc\":\"2.0\"}", "x" * r.choice([10 ** 4, 10 ** 5, 10 ** 6])])
    msg = {"jsonrpc": r.choice(["2.0", "2.0", "2.0", "1.0", 2, None]), "id": r.choice(IDS), "method": r.choice(RPC_METHODS)}
    if msg["method"] == "tools/call" or r.random() < 0.3:
        args = r.choice([{}, {"a": 1}, {"amount": 5, "invoice_id": "x"}, None, [], "s", 7, {"x": weird(r)}, {"nested": {"a": [weird(r), weird(r)]}}])
        msg["params"] = {"name": r.choice(TOOLS_NAMES), "arguments": args}
        if r.random() < 0.2: msg["params"].pop("arguments")
        if r.random() < 0.1: msg["params"] = r.choice([None, [], "p", 5])
        if r.random() < 0.1 and isinstance(msg["params"], dict): msg["params"]["_meta"] = weird(r)
    if r.random() < 0.15: msg.pop("id")
    if r.random() < 0.1: msg.pop("method")
    if r.random() < 0.1: msg.update(result=weird(r))
    if r.random() < 0.05: msg.update(error=weird(r))
    try: line = json.dumps(msg)
    except (TypeError, ValueError): line = "{}"
    return line.replace("\n", " ").replace("\r", " ").replace(" ", " ").replace(" ", " ")


def connector_digest(seed, n):
    h = hashlib.sha256()
    for i in range(n): h.update(connector_line(seed, i).encode("utf-8", "surrogatepass") + b"\n")
    return h.hexdigest()


def run_connector(tmp, n, seed, governed_n=500):
    """Phase A: n lines through the connector with no governed tools: every line reaches the downstream byte for byte, in order.
    Phase B: governed_n tools/call lines against the real Gate: each gets exactly one answer and advice from the closed set. Then a normal call."""
    import mcp_harness_268 as MH
    from mcp_harness_268 import Conn, RawClient
    out = {"target": "connector", "seed": seed, "n": n, "governed_n": governed_n, "failures": [], "digest": connector_digest(seed, min(n, 5000))}
    t0 = time.time()
    tmp = pathlib.Path(tmp); tmp.mkdir(parents=True, exist_ok=True)
    log = tmp / "raw.log"; log.write_text("")
    cn = Conn(tmp, "fa", tmp / "no.sock", ["fin"], tools={})
    c = RawClient(cn.argv([sys.executable, FUZZ_SERVER, str(log)]), cn.env())
    sent = []
    try:
        c.send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}}); c.recv()
        sent.append(c.sent[-1])
        for i in range(n):
            line = connector_line(seed, i)
            c.p.stdin.write(line + "\n"); sent.append(line)
            if i % 200 == 199: c.p.stdin.flush()
        c.p.stdin.flush()
        c.send({"jsonrpc": "2.0", "id": "last", "method": "ping"}); sent.append(c.sent[-1])
        deadline = time.time() + 120; seen_last = False
        while time.time() < deadline and not seen_last:
            try: line = c.recv(timeout=30)
            except Exception: break
            if line is None: break
            try: seen_last = json.loads(line).get("id") == "last"
            except Exception: pass
        out["connector_alive_after_lines"] = c.p.poll() is None
        out["answers_received"] = len(c.got)
        if not seen_last: out["failures"].append({"reason": "no answer to the final ping: the connector hung or exited"})
    finally: c.close()
    ins = [x[3:] for x in log.read_text().splitlines() if x.startswith("IN ")]
    # the raw server logs one IN per line it reads; a line holding an embedded form feed or similar may split: compare as a multiset of whole lines in order
    exp = [x for x in sent]
    if ins != exp:
        k = next((j for j, (a, b) in enumerate(zip(ins, exp)) if a != b), min(len(ins), len(exp)))
        out["failures"].append({"reason": f"the downstream did not receive exactly the lines sent: first difference at line {k} (received {len(ins)}, sent {len(exp)})", "sent": exp[k][:200] if k < len(exp) else None, "got": ins[k][:200] if k < len(ins) else None})
    out["lines_sent"], out["lines_received"] = len(exp), len(ins)
    # phase B
    tally = {}
    with R.Rig(tmp / "gB", units=("fin", "com")) as g:
        cn2 = Conn(tmp, "fb", g.sock, ["com"], tools={"echo": {"unit": "com", "action_type": "comms.send_email"}}, state_tools=False)
        log2 = tmp / "raw2.log"; log2.write_text("")
        c2 = RawClient(cn2.argv([sys.executable, FUZZ_SERVER, str(log2)]), cn2.env())
        try:
            c2.send({"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}}); c2.recv()
            for i in range(governed_n):
                r = random.Random(f"{seed}:governed:{i}")
                args = r.choice([FL.first("A2")["call"]["arguments"], {}, {"x": weird(r)}, None, [], "s", mutate_obj(r, FL.first("A2")["call"]["arguments"])])
                p = {"name": "echo", "arguments": args}
                if args is None: p.pop("arguments")
                c2.send({"jsonrpc": "2.0", "id": 1000 + i, "method": "tools/call", "params": p})
                ans = json.loads(c2.recv(timeout=60))
                if ans.get("id") != 1000 + i: out["failures"].append({"i": i, "reason": f"answer id {ans.get('id')!r} for request {1000 + i}"}); continue
                adv = ((ans.get("result") or {}).get("_meta") or {}).get("pvpp.governor/advice")
                st = (adv or {}).get("state")
                tally[st] = tally.get(st, 0) + 1
                if st not in ADVICE_STATES: out["failures"].append({"i": i, "reason": f"advice state {st!r} not in the closed set"})
            c2.send({"jsonrpc": "2.0", "id": "end", "method": "ping"}); end = json.loads(c2.recv(timeout=30)); assert end["id"] == "end"
            out["governed_alive"] = c2.p.poll() is None
        except Exception as e:
            out["failures"].append({"reason": "phase B: " + type(e).__name__ + ": " + str(e)[:160]})
        finally: c2.close()
        ins2 = [x for x in log2.read_text().splitlines() if x.startswith("IN ") and '"tools/call"' in x]
        out["governed_calls_reaching_the_downstream"] = len(ins2)
        if len(ins2) != governed_n: out["failures"].append({"reason": f"{len(ins2)} of {governed_n} governed calls reached the downstream (advisory mode never withholds a call)"})
        out["advice_tally"] = tally
    out["seconds"] = round(time.time() - t0, 1)
    return out
