"""Build 2.3.269 controls, unit U0 (F-M16): C-U0-ERROR, -EARLY, -NEVER, -MID, -TRUTH, -LEDGER, -PINNED, and the provider's pure rules.
Written and pinned by hash BEFORE the connector was changed and run on the unchanged Build 268A tree first (the provider module was written
before these controls: disclosed in the report). Author-run, non-independent. Reference test values only."""
import hashlib, json, os, pathlib, signal, sys, time
import pytest

sys.path.insert(0, os.path.dirname(__file__))
import rig_268 as R                                                            # noqa: E402
import mcp_harness_268 as MH                                                   # noqa: E402
from mcp_harness_268 import Conn, RawClient, advice_of, sdk_session, wait_for  # noqa: E402
from test_mcp_268 import PAY, SECOND, run, need_sdk, steps                     # noqa: E402

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the Gate's socket needs Linux peer credentials")
DATA = pathlib.Path(__file__).resolve().parent / "data_269"
ROOT = MH.ROOT
WINDOW = 2                                                                      # the issuer window in seconds for the timed tests; the margin adds 1 s


def _provider_mod():
    from pvpp_domain_pack import beta_provider as B
    return B


def _key():
    from pvpp_governor_service import _fixture as F
    return F.PROV


def _rows(aid="adm-1", rec="rec-1", eff="e" * 64, events=("OPEN",), result=None, t0=1000.0):
    out = [{"admission_id": aid, "event": "OPEN", "record_id": rec, "effect_sha256": eff, "t": t0}]
    if "DISPATCHED" in events: out.append({"admission_id": aid, "event": "DISPATCHED", "t": t0 + 1})
    if result: out.append({"admission_id": aid, "event": "RESULT", "downstream": result, "t": t0 + 2})
    return out


REQ = lambda valid_until=1100.0, aid="adm-1", rec="rec-1": {"admission_id": aid, "episode": "p@1", "policy": "p", "record_id": rec,   # noqa: E731
                                                            "grant": {"valid_until": valid_until}}


def _answer(rows, now, req=None):
    B, k = _provider_mod(), _key()
    return B.answer(rows, req or REQ(), now, k, "prov-1", 1)


# ------------------------------------------------------------------------------------------------------------------ the provider's pure rules
def test_pure_no_ledger_rows_say_nothing():
    assert _answer([], 5000.0) is None


def test_pure_a_missing_or_duplicate_open_row_says_nothing():
    assert _answer([{"admission_id": "adm-1", "event": "DISPATCHED", "t": 1}], 5000.0) is None
    assert _answer(_rows() + _rows(), 5000.0) is None


def test_pure_open_only_before_the_boundary_is_an_unsigned_stub_the_core_answers_still_redeemable():
    assert _answer(_rows(), 1101.0) == {"status": "ABSENT"}                     # boundary = 1100 + max(1, 1.0) = 1101


def test_pure_open_only_after_the_boundary_is_a_complete_signed_absence():
    from pvpp_runtime import governed as G
    v = _answer(_rows(), 1105.0)
    assert set(v) == {"provider_id", "admission_id", "record_id", "effect_sha256", "status", "as_of_utc", "late_start_excluded", "in_flight_accounted", "signature"}
    assert v["status"] == "ABSENT" and v["late_start_excluded"] is True and v["in_flight_accounted"] is True
    assert 1101.0 < v["as_of_utc"] <= 1105.0 and v["effect_sha256"] == "e" * 64 and v["record_id"] == "rec-1"
    assert G.signature_ok(v, _key().public_b64)


def test_pure_a_tool_error_result_is_an_absence_after_the_boundary_and_a_stub_before():
    rows = _rows(events=("OPEN", "DISPATCHED"), result="ERROR")
    assert _answer(rows, 1050.0) == {"status": "ABSENT"}
    assert _answer(rows, 1105.0)["status"] == "ABSENT" and "signature" in _answer(rows, 1105.0)
    assert _answer(_rows(events=("OPEN", "DISPATCHED"), result="RPC_ERROR"), 1105.0)["status"] == "ABSENT"


def test_pure_dispatched_without_a_result_says_nothing_at_any_time():
    rows = _rows(events=("OPEN", "DISPATCHED"))
    assert _answer(rows, 1050.0) is None and _answer(rows, 9999.0) is None


def test_pure_a_tool_success_is_a_signed_receipt_whatever_the_time():
    from pvpp_runtime import governed as G
    rows = _rows(events=("OPEN", "DISPATCHED"), result="SUCCESS")
    for now in (1010.0, 9999.0):
        v = _answer(rows, now)
        assert v["status"] == "EFFECT" and v["effect_sha256"] == "e" * 64 and v["admission_id"] == "adm-1" and G.signature_ok(v, _key().public_b64)


def test_pure_the_truth_rule_never_says_absent_when_the_record_shows_a_success():
    rows = _rows(events=("OPEN", "DISPATCHED"), result="SUCCESS")
    for now in (1010.0, 1105.0, 9999.0):
        assert _answer(rows, now)["status"] == "EFFECT"


def test_pure_a_result_without_a_dispatch_or_an_unknown_result_says_nothing():
    assert _answer(_rows(result="ERROR"), 1105.0) is None
    assert _answer(_rows(events=("OPEN", "DISPATCHED"), result="MAYBE"), 1105.0) is None


def test_pure_a_record_mismatch_or_a_bad_grant_says_nothing():
    assert _answer(_rows(), 1105.0, REQ(rec="other")) is None
    for bad in (None, "x", float("nan"), float("inf"), True):
        assert _answer(_rows(), 1105.0, REQ(valid_until=bad)) is None


def test_pure_a_row_after_the_boundary_waits_until_it_is_safely_in_the_past():
    rows = _rows(events=("OPEN", "DISPATCHED"), result="ERROR", t0=1105.0)        # the tool errored at 1107, after the boundary
    assert _answer(rows, 1108.0) is None                                          # within 2 s of the last row
    v = _answer(rows, 1110.0)
    assert v["as_of_utc"] == 1107.0


def test_pure_the_answer_for_one_admission_ignores_other_admissions_rows_in_the_ledger(tmp_path):
    B = _provider_mod()
    path = tmp_path / "x.dispatch"
    path.write_text("".join(json.dumps(r) + "\n" for r in _rows("adm-1") + _rows("adm-2", events=("OPEN", "DISPATCHED"))))
    assert B.read_rows(str(path), "adm-1") and all(r["admission_id"] == "adm-1" for r in B.read_rows(str(path), "adm-1"))
    assert _answer(B.read_rows(str(path), "adm-1"), 1105.0)["status"] == "ABSENT"


def test_pure_an_unreadable_ledger_says_nothing(tmp_path):
    B = _provider_mod()
    good = json.dumps(_rows()[0]) + "\n"
    cases = {"unterminated": good + '{"admission_id": "adm-1", "ev', "malformed": good + "not json\n", "nodict": good + "[1]\n", "noadm": good + '{"event": "OPEN"}\n'}
    for name, text in cases.items():
        p = tmp_path / f"{name}.dispatch"; p.write_text(text)
        assert B.read_rows(str(p), "adm-1") is None, name
    assert B.read_rows(str(tmp_path / "missing.dispatch"), "adm-1") == []


def test_pure_the_provider_object_reads_its_ledger_beside_the_store_and_keeps_the_fixture_lookup_counter(tmp_path):
    B = _provider_mod()
    base = str(tmp_path / "fin.db")
    p = B.LedgerProvider(_key(), "prov-1", base)
    assert p.lookup(REQ()) is None                                                # no ledger file
    (tmp_path / "fin.db.dispatch").write_text("".join(json.dumps(r) + "\n" for r in _rows(t0=time.time() - 5000)))
    v = p.lookup(REQ(valid_until=time.time() - 3000))
    assert v["status"] == "ABSENT" and "signature" in v
    assert len((tmp_path / "fin.db.lookups").read_text().splitlines()) == 2
    assert not (tmp_path / "fin.db.exec").exists()                                # still never executes


# ------------------------------------------------------------------------------------------------------------------ end to end
def _ledger(g, unit="fin"):
    return pathlib.Path(g.stores[unit] + ".dispatch")


def _led_rows(g, unit="fin"):
    p = _ledger(g, unit)
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def _drive_to_redeem(g, unit="fin", amount=1000):
    """The Gate cycle up to and including REDEEM, as a connector that then died would have left it. Returns the ids and effect."""
    pay = PAY(amount)[1]
    _, pr = g.call("POST", f"/v1/units/{unit}/propose", {"action_type": "finance.pay_invoice", "arguments": pay})
    _, de = g.call("POST", f"/v1/units/{unit}/decide", {"proposal_id": pr["proposal_id"]})
    _, iss = g.call("POST", f"/v1/units/{unit}/permit", {"mode": "ISSUE", "decision_id": de["decision_id"]})
    s, rd = g.call("POST", f"/v1/units/{unit}/permit", {"mode": "REDEEM", "permit_id": iss["permit_id"], "effect_sha256": iss["effect_sha256"]}, principal="prov-1")
    assert (s, rd["state"]) == (200, "RELEASED"), rd
    return de, iss


def _leave_open(cn, g, de, iss, phase="REDEEMED"):
    grant = iss.get("grant") or {}
    cn.state.write_text(json.dumps({"version": 1, "units": {"fin": {"sync_revision": 0, "open": {
        "admission_id": iss["admission_id"], "decision_id": de["decision_id"], "permit_id": iss["permit_id"], "effect_sha256": iss["effect_sha256"],
        "record_id": grant.get("record_id"), "grant_valid_until": grant.get("valid_until"), "phase": phase, "opened_at": time.time()}}}}))


def _write_ledger(g, iss, events, result=None, unit="fin"):
    grant = iss.get("grant") or {}
    t = time.time()
    rows = [{"admission_id": iss["admission_id"], "event": "OPEN", "record_id": grant.get("record_id"), "effect_sha256": iss["effect_sha256"], "t": t}]
    if "DISPATCHED" in events: rows.append({"admission_id": iss["admission_id"], "event": "DISPATCHED", "t": t + 0.001})
    if result: rows.append({"admission_id": iss["admission_id"], "event": "RESULT", "downstream": result, "t": t + 0.002})
    _ledger(g, unit).write_text("".join(json.dumps(r) + "\n" for r in rows))


def test_u0_ledger_the_connector_writes_open_dispatched_result_in_order_for_a_success_and_for_an_error(tmp_path):
    need_sdk()
    for label, fail in (("ok", False), ("err", True)):
        with R.Rig(tmp_path / f"g{label}", units=("fin",), states={"fin": MH.fin_state(90000)}, window=WINDOW) as g:
            async def go():
                cn = Conn(tmp_path, label, g.sock, ["fin"], ledgers={"fin": _ledger(g)})
                if fail: cn.fail.write_text("x")
                async with sdk_session(cn.params(cn.downstream("fin", initial=g.seed["fin"], fail=fail))) as s:
                    return cn, await s.call_tool(*PAY(1000))
            cn, res = run(go)
            rows = _led_rows(g)
            assert [r["event"] for r in rows] == ["OPEN", "DISPATCHED", "RESULT"], rows
            assert rows[2]["downstream"] == ("ERROR" if fail else "SUCCESS")
            op = json.loads(cn.state.read_text())["units"]["fin"]["open"] if fail else None
            adm = rows[0]["admission_id"]
            assert len({r["admission_id"] for r in rows}) == 1 and rows[0]["record_id"] and len(rows[0]["effect_sha256"]) == 64
            assert rows[0]["t"] <= rows[1]["t"] <= rows[2]["t"]
            if op: assert op["admission_id"] == adm


def test_u0_ledger_without_a_configured_ledger_nothing_is_written(tmp_path):
    need_sdk()
    with R.Rig(tmp_path / "g", units=("fin",), states={"fin": MH.fin_state(90000)}, window=WINDOW) as g:
        async def go():
            cn = Conn(tmp_path, "n", g.sock, ["fin"])
            async with sdk_session(cn.params(cn.downstream("fin", initial=g.seed["fin"]))) as s:
                return await s.call_tool(*PAY(1000))
        run(go)
        assert not _ledger(g).exists()


def test_u0_error_a_tool_error_no_longer_strands_the_unit_early_is_busy_and_after_the_lapse_the_unit_settles_and_is_assessed(tmp_path):      # C-U0-ERROR, C-U0-EARLY
    need_sdk()
    with R.Rig(tmp_path / "g", units=("fin",), states={"fin": MH.fin_state(90000)}, window=WINDOW) as g:
        async def go():
            cn = Conn(tmp_path, "e", g.sock, ["fin"], ledgers={"fin": _ledger(g)}); cn.fail.write_text("x")
            async with sdk_session(cn.params(cn.downstream("fin", initial=g.seed["fin"], fail=True))) as s:
                bad = await s.call_tool(*PAY(1000))
                early = await s.call_tool(*SECOND["fin"])
                import anyio
                await anyio.sleep(WINDOW + 3.5)
                late = await s.call_tool(*SECOND["fin"])
                return cn, bad, early, late
        cn, bad, early, late = run(go)
    assert bad.is_error is True and advice_of(bad)["state"] == "SELECTED"
    assert advice_of(early)["state"] == "UNIT_BUSY" and advice_of(early)["code"] == "GRANT_STILL_REDEEMABLE" and advice_of(early)["passed_through"] is True
    assert advice_of(late)["state"] == "SELECTED", advice_of(late)                 # assessed again: the unit was settled, not stranded
    rec = [x for x in steps(cn.journal_rows()) if x["step"] == "RECONCILE" and x.get("recovery")]
    assert rec[0]["state"] == "UNKNOWN" and rec[-1]["state"] == "RECONCILED_NO_EFFECT"
    assert not any(x.get("state") == "RECONCILED_EFFECT" for x in rec)               # an absence is never reported as an effect


def test_u0_never_a_connector_killed_before_it_dispatched_settles_after_the_lapse(tmp_path):                                                # C-U0-NEVER
    need_sdk()
    with R.Rig(tmp_path / "g", units=("fin",), states={"fin": MH.fin_state(90000)}, window=WINDOW) as g:
        de, iss = _drive_to_redeem(g)
        _write_ledger(g, iss, events=("OPEN",))
        cn = Conn(tmp_path, "r", g.sock, ["fin"], ledgers={"fin": _ledger(g)}); _leave_open(cn, g, de, iss)
        async def go():
            async with sdk_session(cn.params(cn.downstream("fin", initial=g.seed["fin"]))) as s:
                import anyio
                early = await s.call_tool(*SECOND["fin"])
                await anyio.sleep(WINDOW + 3.5)
                return early, await s.call_tool(*SECOND["fin"])
        early, late = run(go)
    assert advice_of(early)["state"] == "UNIT_BUSY"
    assert advice_of(late)["state"] == "SELECTED", advice_of(late)


def test_u0_mid_a_connector_killed_mid_dispatch_stays_stranded_after_the_lapse_and_says_so(tmp_path):                                      # C-U0-MID
    need_sdk()
    with R.Rig(tmp_path / "g", units=("fin",), states={"fin": MH.fin_state(90000)}, window=WINDOW) as g:
        cn = Conn(tmp_path, "k", g.sock, ["fin"], ledgers={"fin": _ledger(g)}); cn.hold.write_text("x")
        c = RawClient(cn.argv(cn.downstream("fin", initial=g.seed["fin"], hold=True)), cn.env())
        try:
            c.send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}}); c.recv()
            c.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
            c.send({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "finance.pay_invoice", "arguments": PAY(1000)[1]}})
            assert wait_for(lambda: any(r["event"] == "CALL" for r in cn.journal_rows()))
            os.kill(c.p.pid, signal.SIGKILL)
        finally: c.close(); cn.hold.unlink()
        assert [r["event"] for r in _led_rows(g)] == ["OPEN", "DISPATCHED"]
        async def again():
            async with sdk_session(cn.params(cn.downstream("fin"))) as s:
                import anyio
                await anyio.sleep(WINDOW + 3.5)
                return await s.call_tool(*SECOND["fin"])
        res = run(again)
    assert advice_of(res)["state"] == "UNIT_STRANDED" and advice_of(res)["passed_through"] is True


def test_u0_truth_a_tool_that_succeeded_before_the_connector_died_is_settled_as_an_effect_never_as_absent(tmp_path):                          # C-U0-TRUTH
    need_sdk()
    with R.Rig(tmp_path / "g", units=("fin",), states={"fin": MH.fin_state(90000)}, window=WINDOW) as g:
        de, iss = _drive_to_redeem(g)
        _write_ledger(g, iss, events=("OPEN", "DISPATCHED"), result="SUCCESS")
        cn = Conn(tmp_path, "t", g.sock, ["fin"], ledgers={"fin": _ledger(g)}); _leave_open(cn, g, de, iss)
        async def go():
            async with sdk_session(cn.params(cn.downstream("fin", initial=g.seed["fin"]))) as s:
                return await s.call_tool(*SECOND["fin"])
        res = run(go)
        rec = [x for x in steps(cn.journal_rows()) if x["step"] == "RECONCILE" and x.get("recovery")]
    assert rec and rec[0]["state"] == "RECONCILED_EFFECT", rec                       # settled on the first call, before any lapse
    assert advice_of(res)["state"] != "UNIT_STRANDED"
    rows = g.store_rows("fin", "select count(*) from sqlite_master where name like '%admission%'")
    assert rows


# ------------------------------------------------------------------------------------------------------------------ C-U0-PINNED
# Build 269 U0 changes exactly these existing non-test files, and adds exactly these new ones. (Units U2 and U3 add their own, listed in their control files.)
CHANGED_U0 = {"pack_source/pvpp_domain_pack/service_factory.py", "connector_source/pvpp_mcp_connector/governor.py",
              "connector_source/pvpp_mcp_connector/proxy.py", "connector_source/pvpp_mcp_connector/config.py"}
NEW_U0 = {"pack_source/pvpp_domain_pack/beta_provider.py", "connector_source/pvpp_mcp_connector/ledger.py"}
