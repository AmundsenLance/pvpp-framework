"""Build 2.3.269, finding F-M22 (author-run, non-independent). Records the REAL behaviour; it does not assert a fix.
After the fixture profile's staleness_limit (5) of cycles that end without a reconciled effect, the unit answers UNRESOLVED to every DECIDE,
a restart does not clear it, and STATE-SYNC cannot clear it (schema minItems 1; precondition RECONCILED_EFFECT). Reference test values only."""
import os, sys, time
import pytest
sys.path.insert(0, os.path.dirname(__file__))
import rig_268 as R, flow_267 as FL, mcp_harness_268 as MH                      # noqa: E402
pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the Gate's socket needs Linux peer credentials")
BIG = {"action_type": "finance.pay_invoice", "arguments": {"amount": 10 ** 7, "invoice_id": "INV-1001", "payee": "Acme Supplies"}}
SMALL = {"action_type": "finance.pay_invoice", "arguments": {"amount": 1000, "invoice_id": "INV-1001", "payee": "Acme Supplies"}}


def _dec(g, unit, call):
    s, p = g.call("POST", f"/v1/units/{unit}/propose", call)
    assert s == 200, (s, p)
    s, d = g.call("POST", f"/v1/units/{unit}/decide", {"proposal_id": p["proposal_id"]})
    return s, d


def test_c_wedge_refused_cycles_then_unresolved_survives_restart(tmp_path):
    with R.Rig(tmp_path / "g", units=("fin",), states={"fin": MH.fin_state(90000)}) as g:
        codes = [_dec(g, "fin", BIG)[1].get("code") for _ in range(6)]
        assert codes == ["AUTHORITY_FAILURE"] * 6
        s, d = _dec(g, "fin", SMALL)
        assert (s, d.get("code")) == (422, "UNRESOLVED")                           # a valid call is now refused
        g.stop(); g.start()
        s, d = _dec(g, "fin", SMALL)
        assert (s, d.get("code")) == (422, "UNRESOLVED")                           # restart does not clear it
        s, r = g.call("POST", "/v1/units/fin/state-sync", {"state": MH.fin_state(90000), "sync_id": "w-1", "source_id": "host-1",
                      "source_revision": 1, "observed_at": time.time(), "admission_ids": []}, principal="host-1")
        assert (s, r.get("code")) == (400, "INVALID_INPUT")                         # no Gate route resets it


def test_c_wedge_lapsed_cycles_then_unresolved_and_sync_refuses_no_effect(tmp_path):
    with R.Rig(tmp_path / "g", units=("com",), window=3) as g:                        # 3 s: a 1 s window expired between DECIDE and ISSUE once, under a loaded full-suite run
        last = None
        for _ in range(6):
            s, d = _dec(g, "com", FL.first("A2")["call"]); assert s == 200, d
            s, i = g.call("POST", "/v1/units/com/permit", {"mode": "ISSUE", "decision_id": d["decision_id"]}); assert s == 200, i
            time.sleep(4.6)                                                        # past the grant's end plus the 1 s margin
            s, r = g.call("POST", "/v1/units/com/reconcile", {"admission_id": i["admission_id"]}, principal="rec-1")
            assert r.get("state") == "RECONCILED_NO_EFFECT", r
            last = i
        s, d = _dec(g, "com", FL.first("A2")["call"])
        assert (s, d.get("code")) == (422, "UNRESOLVED")
        s, r = g.call("POST", "/v1/units/com/state-sync", {"state": FL.first("A2")["state"], "sync_id": "w-2", "source_id": "host-1",
                      "source_revision": 1, "observed_at": time.time(), "admission_ids": [last["admission_id"]]}, principal="host-1")
        assert (s, r.get("code")) == (409, "STATE_CONFLICT")
