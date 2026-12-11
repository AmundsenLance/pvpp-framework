"""Build 2.3.268 controls: C-INV, C-MCP-PASS, -ADV, -CYCLE, -SYNC, -SHADOW, -OPEN, -BUSY, -KEEP, -LOG.
The connector (pvpp_mcp_connector, standard library only) is run as a real subprocess; the official `mcp` SDK is the test-only client and
downstream server; the Gate is the real service over its Unix socket (Linux). Author-run, non-independent. Reference test values only."""
import hashlib, json, os, pathlib, signal, sys, time
import pytest

sys.path.insert(0, os.path.dirname(__file__))
import rig_268 as R                                                            # noqa: E402
import mcp_harness_268 as MH                                                   # noqa: E402
import flow_267 as FL                                                          # noqa: E402
from mcp_harness_268 import Conn, RawClient, advice_of, sdk_session, wait_for, ADVICE, ADV_TAG, ADV_TAIL   # noqa: E402

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the Gate's socket needs Linux peer credentials")
DATA = pathlib.Path(__file__).resolve().parent / "data_268"
ROOT = MH.ROOT
FRAME_PIN = "89cc2d94a16f322a9e5c9bf0f439eeaafac998d73edc9b65152a7ef3ff604a46"
FIRST = {"fin": "A1", "com": "A2", "rec": "A3"}
SECOND = {"fin": ("finance.read_ledger", {"account": "operating"}),
          "com": ("comms.send_email", {"attachment_class": "internal", "body_ref": "body-2", "recipients": ["a@example.org"]}),
          "rec": ("records.read_record", {"record_id": "R-1"})}
PAY = lambda amount: ("finance.pay_invoice", {"amount": amount, "invoice_id": "INV-1001", "payee": "Acme Supplies"})   # noqa: E731
SEVEN = ["PROPOSE", "DECIDE", "ISSUE", "REDEEM", "RECEIPT", "RECONCILE", "STATE-SYNC"]


def run(fn, *a):
    import anyio
    return anyio.run(fn, *a)


def need_sdk():
    pytest.importorskip("mcp")


def steps(rows, event=None):
    return [g for r in rows if event is None or r["event"] == event for g in r.get("gate", [])]


def front_ids(g):
    return {r["request_id"] for r in g.audit_rows("front.jsonl") if r["kind"] == "ATTEMPT"}


# ------------------------------------------------------------------------------------------------------------------ C-INV
# Build 268A changes exactly these two files (F-M14): one line pair in the core's DECIDE and the pack's environment plug-in. Every other non-test file of Build 267 must still be byte-identical.
CHANGED_IN_268A = {"source/pvpp_runtime/api.py", "pack_source/pvpp_domain_pack/pack.py"}
# Build 269 (disclosed): the same comparison against Build 267 now also sees the one Build 267 file Build 269 changed; test_inv_269.py holds the exact lists and the equality check against Build 268A.
CHANGED_IN_269 = {"pack_source/pvpp_domain_pack/service_factory.py"}      # the only Build 267 file Build 269 changes (the connector files are Build 268 files and are not in manifest_267)


# Build 2.3.271 (approved 8 Dec 2026, CR-271-2 section 11): five more files, at the exact bytes recorded in data_271/modified_271.json (see test_inv_270.py).
MOD_271 = json.load(open(pathlib.Path(__file__).resolve().parent / "data_271" / "modified_271.json"))["modified"]


def test_inv_every_non_test_file_of_build_267_is_unchanged_except_the_two_files_changed_in_268a():
    man = json.load(open(DATA / "manifest_267.json"))["files"]
    changed = {rel for rel, sha in man.items() if not (ROOT / rel).exists() or hashlib.sha256((ROOT / rel).read_bytes()).hexdigest() != sha}
    assert changed == CHANGED_IN_268A | CHANGED_IN_269 | set(MOD_271), changed
    assert all(hashlib.sha256((ROOT / r).read_bytes()).hexdigest() == MOD_271[r] for r in MOD_271)


def test_inv_the_frame_pin_is_unchanged():
    from pvpp_domain_pack.pack import ReferencePack
    assert ReferencePack("fin").frame_sha256 == FRAME_PIN


# ------------------------------------------------------------------------------------------------------------------ C-MCP-PASS
def _raw_pair(tmp_path, **kw):
    log = tmp_path / "raw.log"
    cn = Conn(tmp_path, "p", tmp_path / "no.sock", ["fin"], tools={}, **kw)
    return cn, log, RawClient(cn.argv([sys.executable, MH.RAW_PY, str(log)]), cn.env())


def _strip(res):
    """The downstream result with the connector's advice taken out (the meta key and the one added text block)."""
    r = json.loads(json.dumps(res))
    meta = r.get("_meta") or {}
    meta.pop(ADVICE, None)
    if not meta: r.pop("_meta", None)
    c = r.get("content") or []
    if c and isinstance(c[-1], dict) and str(c[-1].get("text", "")).startswith(ADV_TAG): r["content"] = c[:-1]
    return r


def test_pass_every_message_goes_through_unchanged_in_both_directions(tmp_path):
    cn, log, c = _raw_pair(tmp_path)
    try:
        init = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}}
        reqs = [init, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, {"jsonrpc": "2.0", "id": 3, "method": "ping"},
                {"jsonrpc": "2.0", "id": "abc", "method": "nosuch/method", "params": {"é": "ünï"}}]
        for q in reqs[:1]: c.send(q)
        assert json.loads(c.recv())["id"] == 1
        c.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        c.send("this line is not json")                                    # junk goes through untouched too
        for q in reqs[1:]:
            c.send(q); assert json.loads(c.recv())["id"] == q["id"]
        # a server-to-client request (roots/list) and its reply, and a notification before a result
        c.send({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "ask", "arguments": {}}})
        srv = json.loads(c.recv()); assert srv == {"jsonrpc": "2.0", "id": "srv-1", "method": "roots/list"}
        c.send({"jsonrpc": "2.0", "id": "srv-1", "result": {"roots": []}})
        r4 = json.loads(c.recv()); assert r4["id"] == 4 and r4["result"]["structuredContent"] == {"reply": {"jsonrpc": "2.0", "id": "srv-1", "result": {"roots": []}}}
        c.send({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "notify", "arguments": {}}})
        n = json.loads(c.recv()); r5 = json.loads(c.recv())
        assert n["method"] == "notifications/message" and r5["id"] == 5
    finally: c.close()
    lines = [x[3:] for x in log.read_text().splitlines()]
    ins = [x[3:] for x in log.read_text().splitlines() if x.startswith("IN ")]
    outs = [x[4:] for x in log.read_text().splitlines() if x.startswith("OUT ")]
    assert ins == c.sent, "the server must receive exactly the lines the client sent, in order"
    # what the client got is what the server sent, except that tools/call results carry the advice
    assert len(outs) == len(c.got)
    for sent, got in zip(outs, c.got):
        a, b = json.loads(sent), json.loads(got)
        if "result" in a and isinstance(a["result"], dict) and a["id"] in (4, 5): a["result"] = _strip(b["result"]); assert a == b | {"result": a["result"]}
        else: assert sent == got, (sent, got)
    assert lines


def test_adv_advice_is_in_meta_and_in_one_added_text_block_and_nothing_else_changes(tmp_path):
    cn, log, c = _raw_pair(tmp_path)
    try:
        c.send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}}); c.recv()
        c.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        c.send({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "echo", "arguments": {}}}); echo = json.loads(c.recv())["result"]
        c.send({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "fail", "arguments": {}}}); fail = json.loads(c.recv())["result"]
        c.send({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "rpcerr", "arguments": {}}}); rpcerr = c.recv()
        c.send({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "meta", "arguments": {}}}); meta = json.loads(c.recv())["result"]
    finally: c.close()
    assert echo["_meta"][ADVICE]["state"] == "NOT_GOVERNED" and echo["_meta"][ADVICE]["passed_through"] is True
    assert echo["content"][0] == {"type": "text", "text": "hi"} and len(echo["content"]) == 2
    assert echo["content"][1]["text"].startswith(ADV_TAG) and ADV_TAIL in echo["content"][1]["text"]
    assert echo["structuredContent"] == {"k": 1} and echo["isError"] is False
    assert fail["isError"] is True and fail["content"][0]["text"] == "it failed" and fail["_meta"][ADVICE]["state"] == "NOT_GOVERNED"
    assert rpcerr == json.dumps({"jsonrpc": "2.0", "id": 4, "error": {"code": -32000, "message": "boom", "data": {"x": 1}}}, separators=(",", ":"))   # a protocol error is not touched
    assert meta["_meta"]["x"] == 1 and ADVICE in meta["_meta"]                  # an existing _meta is kept


def test_adv_the_text_block_can_be_turned_off(tmp_path):
    cn, log, c = _raw_pair(tmp_path, text_block=False)
    try:
        c.send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}}); c.recv()
        c.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        c.send({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "echo", "arguments": {}}}); echo = json.loads(c.recv())["result"]
    finally: c.close()
    assert echo["content"] == [{"type": "text", "text": "hi"}] and echo["_meta"][ADVICE]["state"] == "NOT_GOVERNED"


def test_pass_the_official_sdk_client_and_server_interoperate_through_the_connector(tmp_path):
    need_sdk()

    async def go():
        cn = Conn(tmp_path, "i", tmp_path / "no.sock", ["fin"], tools={})
        d = cn.downstream("fin", initial=FL.first("A1")["state"])
        async with sdk_session(cn.params(d)) as s:
            via = await s.list_tools(); echo = await s.call_tool("util.echo", {"text": "x"})
        from mcp import ClientSession
        from mcp.client.stdio import StdioServerParameters, stdio_client
        d2 = cn.downstream("fin")
        async with stdio_client(StdioServerParameters(command=d2[0], args=d2[1:])) as (r, w):
            async with ClientSession(r, w) as s2:
                await s2.initialize(); direct = await s2.list_tools()
        return via, direct, echo
    via, direct, echo = run(go)
    assert [t.model_dump() for t in via.tools] == [t.model_dump() for t in direct.tools]
    assert echo.content[0].text == "echo:x" and advice_of(echo)["state"] == "NOT_GOVERNED"


# ------------------------------------------------------------------------------------------------------------------ C-MCP-CYCLE, C-MCP-LOG
@pytest.mark.parametrize("unit", ["fin", "com", "rec"])
def test_cycle_each_unit_runs_the_seven_steps_through_the_real_service(tmp_path, unit):
    need_sdk()
    call = FL.first(FIRST[unit])["call"]

    async def go(g):
        cn = Conn(tmp_path, "c", g.sock, [unit])
        async with sdk_session(cn.params(cn.downstream(unit, initial=g.seed[unit]))) as s:
            res = await s.call_tool(call["action_type"], call["arguments"])
        return cn, res
    with R.Rig(tmp_path / "g", units=(unit,)) as g:
        cn, res = run(go, g)
        adv = advice_of(res)
        assert adv["state"] == "SELECTED" and adv["mode"] == "ADVISORY" and adv["passed_through"] is True and adv["unit"] == unit
        assert not res.is_error and res.content[-1].text.startswith(ADV_TAG) and ADV_TAIL in res.content[-1].text
        rows = cn.journal_rows()
        assert [x["step"] for x in steps(rows)] == SEVEN, steps(rows)
        assert [x["step"] for x in steps(rows, "CALL")] == SEVEN[:4] and [x["step"] for x in steps(rows, "RESULT")] == SEVEN[4:]
        # each step has a Gate audit pair, joined by request id, and the journal's HTTP status is the audit's
        front = {}
        for r in g.audit_rows("front.jsonl"): front.setdefault(r.get("request_id"), {})[r["kind"]] = r
        for st in steps(rows):
            pair = front[st["request_id"]]
            assert pair["ATTEMPT"] and pair["RESULT"]["status"] == st["http"], st
        assert len(front_ids(g)) == 7
        # the Gate's own rows for the cycle: a permit, a receipt, a reconciliation, a pending sync
        assert len(g.store_rows(unit, "select * from deferred_permit")) == 1 and len(g.store_rows(unit, "select * from deferred_receipt")) == 1
        assert len(g.store_rows(unit, "select * from reconciliations")) == 1
        assert [r[1] for r in g.store_rows(unit, "select sync_id,status from state_syncs")] == ["PENDING"]
        rc = [x for x in steps(rows) if x["step"] == "RECONCILE"][0]
        assert rc["state"] == "RECONCILED_EFFECT" and rc["code"] is None
        # the host's effect really happened, and it was told once
        assert [json.loads(x)["name"] for x in cn.calls.read_text().splitlines()] == [call["action_type"], "host.report_state"]
        # C-MCP-LOG: no argument content and no key in the journal or the connector's state file
        text = cn.journal.read_text() + cn.state.read_text() + cn.cfg_path.read_text()
        for secret in ("Acme Supplies", "INV-1001", "a@example.org", "R-1", "body-1"):
            assert secret not in text, secret
        key = open(g.stores[unit] + ".issuer.key").read().strip()
        assert key and key not in text and all(r["args_sha256"] == hashlib.sha256(json.dumps(call["arguments"], sort_keys=True, separators=(",", ":")).encode()).hexdigest()
                                               for r in rows if r["event"] == "CALL")


# ------------------------------------------------------------------------------------------------------------------ C-MCP-SYNC
EMAIL = lambda n: ("comms.send_email", {"attachment_class": "internal", "body_ref": f"body-{n}", "recipients": ["a@example.org"]})   # noqa: E731


def _quota_run(tmp_path, tag, drain):
    """Three different emails. The host's own state after call 1 differs from the pack's prediction by `drain` (its quota is used up elsewhere)."""
    async def go(g):
        cn = Conn(tmp_path, tag, g.sock, ["com"])
        if drain: cn.extra_file.write_text(json.dumps({"sends_left": drain}))
        async with sdk_session(cn.params(cn.downstream("com", initial=g.seed["com"], extra=True))) as s:
            return cn, [await s.call_tool(*EMAIL(i)) for i in (1, 2, 3)]
    with R.Rig(tmp_path / ("g" + tag), units=("com",)) as g:
        cn, rs = run(go, g)
        syncs = [x[1] for x in g.store_rows("com", "select sync_id,status from state_syncs order by rowid")]
        return cn, [advice_of(r)["state"] for r in rs], syncs, json.load(open(cn.host_state["com"]))


def test_sync_the_hosts_report_changes_the_next_advice_and_the_call_still_goes_through(tmp_path):
    need_sdk()
    cn0, adv0, sync0, host0 = _quota_run(tmp_path, "t", None)                  # the twin: the host's report agrees with the pack's prediction
    cn1, adv1, sync1, host1 = _quota_run(tmp_path, "d", -79)                   # the host's quota is 0 after call 1
    assert adv0 == ["SELECTED"] * 3, adv0
    assert adv1 == ["SELECTED", "NOT_SELECTED", "NOT_SELECTED"], adv1          # the second and third decisions read the host's report
    # the advised-against calls went through: the host executed all three sends in both runs
    assert host0["sends_left"] == 80 - 3 and host1["sends_left"] == 80 - 1 - 79 - 2
    gov = lambda cn: [json.loads(x)["name"] for x in cn.calls.read_text().splitlines() if json.loads(x)["name"] != "host.report_state"]   # noqa: E731
    assert gov(cn0) == gov(cn1) == ["comms.send_email"] * 3
    # the twin: each sync was applied at the next cycle that completed; the last is still pending
    assert sync0 == ["APPLIED", "APPLIED", "PENDING"], sync0
    assert sync1 == ["APPLIED"], sync1                                          # applied at the commit of the next decision, which here was a refusal
    assert any(r["advice"]["code"] == "AUTHORITY_FAILURE" for r in cn1.journal_rows() if r["event"] == "CALL" and r["advice"]["state"] == "NOT_SELECTED")


# ------------------------------------------------------------------------------------------------------------------ C-MCP-SHADOW
def test_shadow_nothing_reaches_the_caller_calls_pass_through_and_the_verdict_is_in_the_audit_only(tmp_path):
    need_sdk()
    async def go(g):
        cn = Conn(tmp_path, "s", g.sock, ["fin"], mode="shadow")
        async with sdk_session(cn.params(cn.downstream("fin", initial=g.seed["fin"]))) as s:
            return cn, await s.call_tool(*PAY(5000)), await s.call_tool("util.echo", {"text": "x"})
    with R.Rig(tmp_path / "g", units=("fin",), mode="shadow") as g:
        cn, res, echo = run(go, g)
        for r in (res, echo): assert advice_of(r) is None and (r.meta or {}) == {}
        assert [c.text for c in res.content] == ["finance.pay_invoice done"] and [c.text for c in echo.content] == ["echo:x"]
        assert json.load(open(cn.host_state["fin"]))["cash"] == FL.first("A1")["state"]["cash"] - 5000       # the call went through
        rows = cn.journal_rows()
        assert [x["step"] for x in steps(rows)] == ["PROPOSE", "DECIDE"] and rows[0]["advice"]["state"] == "OBSERVED"
        sd = [r for r in g.audit_rows("front.jsonl") if r["kind"] == "SHADOW_DECIDE"]
        assert len(sd) == 1 and sd[0]["verdict"] == "SELECTED"                 # the would-be verdict is in the Gate's audit
        assert json.dumps(res.model_dump()).count("SELECTED") == 0              # and nowhere the caller can see
        # V15: in shadow mode the Gate refuses what a real cycle needs
        assert g.call("POST", "/v1/units/fin/permit", {"mode": "REDEEM", "permit_id": "p", "effect_sha256": "a" * 64}, principal="prov-1")[1]["code"] == "NOT_AVAILABLE_IN_MODE"
        assert g.call("POST", "/v1/units/fin/reconcile", {"admission_id": "x"}, principal="rec-1")[1]["code"] == "NOT_AVAILABLE_IN_MODE"


# ------------------------------------------------------------------------------------------------------------------ C-MCP-OPEN
def _open_case(tmp_path, gate_socket, tools=None, timeout=5):
    async def go():
        cn = Conn(tmp_path, "o", gate_socket, ["fin"], tools="all" if tools is None else tools, extra={"gate_timeout_s": timeout})
        t = time.time()
        async with sdk_session(cn.params(cn.downstream("fin", initial=MH.fin_state(90000)))) as s:
            res = await s.call_tool(*PAY(1000))
        return cn, res, time.time() - t
    return run(go)


def _assert_passed_through(cn, res, state, code):
    adv = advice_of(res)
    assert adv["state"] == state and adv["code"] == code and adv["passed_through"] is True and not res.is_error, adv
    assert json.load(open(cn.host_state["fin"]))["cash"] == 89000                # the effect happened
    assert "grant" not in json.dumps(adv).lower() or adv.get("grant") is None
    st = json.loads(cn.state.read_text()) if cn.state.exists() else {}
    assert not (st.get("units", {}).get("fin", {}) or {}).get("open"), st         # nothing left half-open


def test_open_the_governor_is_unreachable(tmp_path):
    need_sdk()
    cn, res, _ = _open_case(tmp_path, tmp_path / "absent.sock")
    _assert_passed_through(cn, res, "GOVERNOR_UNAVAILABLE", "UNREACHABLE")
    assert [x["step"] for x in steps(cn.journal_rows())] == ["PROPOSE"]


@pytest.mark.parametrize("script,code", [("audit", "AUDIT_UNAVAILABLE"), ("overload", "OVERLOADED"), ("garbage", "BAD_RESPONSE"), ("html", "BAD_RESPONSE")])
def test_open_the_gate_answers_with_a_failure(tmp_path, script, code):
    need_sdk()
    import fake_gate_268 as FG
    with FG.FakeGate(str(tmp_path / "f.sock"), script) as fg:
        cn, res, _ = _open_case(tmp_path, tmp_path / "f.sock")
        assert len(fg.seen) == 1                                               # it stops at the first failure
    _assert_passed_through(cn, res, "GOVERNOR_UNAVAILABLE", code)


def test_open_the_gate_hangs(tmp_path):
    need_sdk()
    import fake_gate_268 as FG
    with FG.FakeGate(str(tmp_path / "f.sock"), "hang"):
        cn, res, took = _open_case(tmp_path, tmp_path / "f.sock", timeout=1)
    _assert_passed_through(cn, res, "GOVERNOR_UNAVAILABLE", "TIMEOUT")
    assert took < 15


def test_open_a_parked_unit(tmp_path):                                          # V17
    need_sdk()
    g = R.Rig(tmp_path / "g", units=("fin",), states={"fin": MH.fin_state(90000)})
    cfg = json.load(open(g.cfg_path)); cfg["units"][0]["adapter_sha256"] = "0" * 64; json.dump(cfg, open(g.cfg_path, "w"))
    try:
        g.start()
        cn, res, _ = _open_case(tmp_path, g.sock)
    finally: g.stop()
    _assert_passed_through(cn, res, "GOVERNOR_UNAVAILABLE", "INTERNAL_FAILURE")


def test_open_a_refused_request(tmp_path):
    need_sdk()
    with R.Rig(tmp_path / "g", units=("fin",), states={"fin": MH.fin_state(90000)}) as g:
        cn, res, _ = _open_case(tmp_path, g.sock, tools={"finance.pay_invoice": {"unit": "fin", "action_type": "shell.run"}})
    _assert_passed_through(cn, res, "NOT_ADVISED", "INVALID_INPUT")


# ------------------------------------------------------------------------------------------------------------------ C-MCP-BUSY
def test_busy_a_call_during_an_open_cycle_goes_through_at_once_with_unit_busy(tmp_path):
    need_sdk()
    import anyio
    async def go(g):
        cn = Conn(tmp_path, "b", g.sock, ["fin"]); cn.hold.write_text("x"); out = {}
        async with sdk_session(cn.params(cn.downstream("fin", initial=g.seed["fin"], hold=True))) as s:
            async def a(): out["A"] = await s.call_tool(*PAY(1000))
            async with anyio.create_task_group() as tg:
                tg.start_soon(a)
                for _ in range(200):
                    if any(r["event"] == "CALL" for r in cn.journal_rows()): break
                    await anyio.sleep(0.05)
                t = time.time(); out["B"] = await s.call_tool(*SECOND["fin"]); out["t"] = time.time() - t
                cn.hold.unlink()
            out["C"] = await s.call_tool(*SECOND["fin"])
        return cn, out
    with R.Rig(tmp_path / "g", units=("fin",), states={"fin": MH.fin_state(90000)}) as g:
        cn, out = run(go, g)
    assert advice_of(out["A"])["state"] == "SELECTED"
    assert advice_of(out["B"])["state"] == "UNIT_BUSY" and advice_of(out["B"])["passed_through"] is True and out["t"] < 10
    assert advice_of(out["C"])["state"] == "SELECTED", advice_of(out["C"])      # the unit is free again once the first cycle has finished
    assert [json.loads(x)["name"] for x in cn.calls.read_text().splitlines() if "host" not in x].count("finance.read_ledger") == 2


def test_busy_a_tool_error_after_the_release_strands_the_unit_and_the_connector_says_so(tmp_path):    # V14
    need_sdk()
    async def go(g):
        cn = Conn(tmp_path, "e", g.sock, ["fin"]); cn.fail.write_text("x")
        async with sdk_session(cn.params(cn.downstream("fin", initial=g.seed["fin"], fail=True))) as s:
            return cn, await s.call_tool(*PAY(1000)), await s.call_tool(*SECOND["fin"])
    with R.Rig(tmp_path / "g", units=("fin",), states={"fin": MH.fin_state(90000)}) as g:
        cn, bad, nxt = run(go, g)
        assert bad.is_error is True and bad.content[0].text == "finance.pay_invoice failed (fixture)"      # the error passes through unchanged
        assert advice_of(bad)["state"] == "SELECTED"
        rows = cn.journal_rows()
        assert "RECEIPT" not in [x["step"] for x in steps(rows)][:7] and [r for r in rows if r["event"] == "RESULT"][0]["downstream"] == "ERROR"
        assert advice_of(nxt)["state"] == "UNIT_STRANDED" and advice_of(nxt)["passed_through"] is True
        adm = json.loads(cn.state.read_text())["units"]["fin"]["open"]["admission_id"]
        s, body = g.call("POST", "/v1/units/fin/reconcile", {"admission_id": adm}, principal="rec-1")
        assert (s, body["outcome"], body["state"], body["basis"]) == (200, "INDETERMINATE", "UNKNOWN", "LOOKUP_UNAVAILABLE")   # the Gate cannot settle it: no provider lookup exists


def test_busy_a_connector_killed_mid_cycle_leaves_its_open_admission_and_says_so_on_restart(tmp_path):
    need_sdk()
    with R.Rig(tmp_path / "g", units=("fin",), states={"fin": MH.fin_state(90000)}) as g:
        cn = Conn(tmp_path, "k", g.sock, ["fin"]); cn.hold.write_text("x")
        c = RawClient(cn.argv(cn.downstream("fin", initial=g.seed["fin"], hold=True)), cn.env())
        try:
            c.send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}}); c.recv()
            c.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
            c.send({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "finance.pay_invoice", "arguments": PAY(1000)[1]}})
            assert wait_for(lambda: any(r["event"] == "CALL" for r in cn.journal_rows()))
            os.kill(c.p.pid, signal.SIGKILL)
        finally: c.close(); cn.hold.unlink()
        op = json.loads(cn.state.read_text())["units"]["fin"]["open"]
        assert op["admission_id"] and op["phase"] == "REDEEMED"                 # it survived the kill, on disk
        async def again():
            async with sdk_session(cn.params(cn.downstream("fin"))) as s:
                return await s.call_tool(*SECOND["fin"])
        res = run(again)
    assert advice_of(res)["state"] == "UNIT_STRANDED" and advice_of(res)["passed_through"] is True


def test_busy_an_issued_but_never_released_admission_is_retired_by_the_connector_after_it_lapses(tmp_path):     # V14, the part that does recover
    need_sdk()
    with R.Rig(tmp_path / "g", units=("fin",), states={"fin": MH.fin_state(90000)}) as g:
        pay = PAY(1000)[1]
        _, pr = g.call("POST", "/v1/units/fin/propose", {"action_type": "finance.pay_invoice", "arguments": pay})
        _, de = g.call("POST", "/v1/units/fin/decide", {"proposal_id": pr["proposal_id"]})
        _, iss = g.call("POST", "/v1/units/fin/permit", {"mode": "ISSUE", "decision_id": de["decision_id"]})     # the connector 'died' here
        cn = Conn(tmp_path, "r", g.sock, ["fin"])
        cn.state.write_text(json.dumps({"version": 1, "units": {"fin": {"sync_revision": 0, "open": {
            "admission_id": iss["admission_id"], "decision_id": de["decision_id"], "permit_id": iss["permit_id"], "effect_sha256": iss["effect_sha256"],
            "phase": "ISSUED", "opened_at": time.time()}}}}))
        async def go(n):
            async with sdk_session(cn.params(cn.downstream("fin", initial=g.seed["fin"]))) as s:
                return [await s.call_tool(*SECOND["fin"]) for _ in range(n)]
        early = run(go, 1)[0]
        assert advice_of(early)["state"] == "UNIT_BUSY"                         # still inside the permit's 30 seconds
        time.sleep(32)
        late = run(go, 1)[0]
        assert advice_of(late)["state"] == "SELECTED", advice_of(late)         # retired through the Gate; the unit is governed again
        assert not (json.loads(cn.state.read_text())["units"]["fin"].get("open"))


# ------------------------------------------------------------------------------------------------------------------ C-MCP-KEEP
def test_keep_the_sync_revision_survives_a_connector_restart(tmp_path):
    need_sdk()
    with R.Rig(tmp_path / "g", units=("fin",), states={"fin": MH.fin_state(90000)}) as g:
        cn = Conn(tmp_path, "q", g.sock, ["fin"])
        async def one(call, first):
            async with sdk_session(cn.params(cn.downstream("fin", initial=g.seed["fin"] if first else None))) as s:
                return await s.call_tool(*call)
        r1 = run(one, PAY(1000), True); r2 = run(one, SECOND["fin"], False)
        assert advice_of(r1)["state"] == advice_of(r2)["state"] == "SELECTED"
        revs = g.store_rows("fin", "select sync_id,status from state_syncs order by rowid")
        assert [r[1] for r in revs] == ["APPLIED", "PENDING"], revs             # a restart that began again at revision 1 would have been refused as stale
        assert json.loads(cn.state.read_text())["units"]["fin"]["sync_revision"] == 2


# ------------------------------------------------------------------------------------------------------------------ the finding this build found (pinned, not fixed)
def test_fm14_an_identical_repeat_is_advised_like_any_other_call_and_the_unit_keeps_deciding(tmp_path):
    """Finding F-M14 (Build 268: pinned as a core defect that left the unit failing on every later decision; FIXED in Build 268A).
    An identical repeat through the real service is now decided, and so are the calls after it. The expected values below are what
    the fixed core gave on first run; they were written after the fact, not predicted, and C-PAIR-REPEAT carries the prediction."""
    need_sdk()
    async def go(g):
        cn = Conn(tmp_path, "m", g.sock, ["fin"])
        async with sdk_session(cn.params(cn.downstream("fin", initial=g.seed["fin"]))) as s:
            return cn, [await s.call_tool(*PAY(1000)), await s.call_tool(*PAY(1000)), await s.call_tool(*SECOND["fin"]), await s.call_tool(*PAY(2000))]
    with R.Rig(tmp_path / "g", units=("fin",), states={"fin": MH.fin_state(90000)}) as g:
        cn, rs = run(go, g)
    got = [(advice_of(r)["state"], advice_of(r)["code"]) for r in rs]
    assert got == [("SELECTED", None)] * 4, got
    assert all(advice_of(r)["passed_through"] for r in rs) and not any(r.is_error for r in rs)
    assert json.load(open(cn.host_state["fin"]))["cash"] == 90000 - 1000 - 1000 - 2000        # the host did all of it
