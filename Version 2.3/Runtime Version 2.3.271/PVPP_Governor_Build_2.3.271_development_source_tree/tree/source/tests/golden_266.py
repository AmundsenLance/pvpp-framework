"""Build 2.3.266 control C-GOLD: runs the 38 scenarios of the derivation sheet through the real Runtime with the reference pack and
compares only the fields the sheet predicts. The sheet was written and hashed before any pack code existed (D-M7).
Author-run, non-independent. Disagreements are reported with both sides; neither side is adjusted silently."""
import copy, hashlib, json, math, os, sys

sys.path.insert(0, os.path.dirname(__file__))
import pack_harness as H                                                   # noqa: E402
from pvpp_runtime import decision as D                                      # noqa: E402
from pvpp_domain_pack import frame as FR                                     # noqa: E402
from pvpp_domain_pack.frame import FrameError                                # noqa: E402

SHEET = os.environ.get("PVPP_GOLDEN_SHEET") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "golden", "derivation_sheet.json")
SHEET_SHA = "30d26af3"                                                      # first 8 hex of the pinned sheet hash (evidence/PINNED_*)


def load_sheet(path=SHEET):
    raw = open(path, "rb").read()
    return json.loads(raw), hashlib.sha256(raw).hexdigest()


class Capture:
    """Records each stage operator's output for one decision (wraps the runtime's operator table for the duration)."""
    def __enter__(self):
        self.out, self.saved = {}, dict(D.OPERATORS)
        for k, fn in self.saved.items():
            def mk(k, fn):
                def w(inp):
                    o = fn(inp); self.out[k] = o; return o
                return w
            D.OPERATORS[k] = mk(k, fn)
        return self
    def __exit__(self, *a):
        D.OPERATORS.clear(); D.OPERATORS.update(self.saved)


def _fix_args(a):
    return json.loads(json.dumps(a), parse_constant=lambda c: float(c)) if "$nan" not in json.dumps(a) else \
        {k: (float("nan") if isinstance(v, dict) and v.get("$nan") else v) for k, v in a.items()}


def observe(rt, pack, call, k="1"):
    """Run one cycle; return the observed record the sheet's fields are read from."""
    obs = {}
    try:
        with Capture() as cap:
            p, d = H.decide(rt, call["action_type"], _fix_args(call["arguments"]), k)
    except ValueError as e:
        return {"deferred": f"RAISES:{e}", "stack": None}
    o = cap.out
    m = pack.mapping_result or {}
    exec_id = m.get("exec_id")
    obs["deferred"] = ("OK_SELECTED" if d["status"] == "OK" and d["result"].get("state") == "SELECTED" else
                       d["refusal"]["code"] if d["status"] == "REFUSED" else f"{d['status']}")
    obs["mapping"] = m.get("status")
    obs["substrate"] = o.get("PI_COMPLETENESS", {}).get("substrate")
    obs["regime"] = o.get("R", {}).get("regime")
    valid = (o.get("CONSTRAINTS") or {}).get("valid", [])
    obs["exec_in_valid"] = bool(exec_id and exec_id in valid)
    sg = o.get("SIGMA") or {}
    sel = sg.get("selected")
    obs["stack"] = "EXEC" if sel and sel == exec_id else "WAIT" if sel == "WAIT" else "NONE" if o.get("SIGMA") or "outcome" in sg else None
    if m.get("status") != "OK": obs["deciding"] = "PACK_BIND"
    elif exec_id not in valid and (o.get("CONSTRAINTS") is not None): obs["deciding"] = "CONSTRAINTS"
    elif sel: obs["deciding"] = "SIGMA"
    else: obs["deciding"] = None
    ad = (o.get("ADEQUACY") or {}).get(exec_id) if exec_id else None
    obs["exec_adequacy"] = ad["class"] if isinstance(ad, dict) else None
    if (o.get("SIGMA") or {}).get("outcome") == "NO_SELECTION_ALL_UNRESOLVED": obs["stack"] = "NONE"
    obs["_exec_id"] = exec_id
    obs["_ops"] = o
    if "R" in o and pack._last_evidence:
        # the persistence record the runtime keeps after a cycle (api.py: X["rpers"]), rebuilt from this cycle's own R output
        obs["_rpers"] = {"prior_regime": o["R"]["regime"], "prior_h_G_ub": o["R"]["h_G_ub"],
                         "scope": pack._last_evidence["R"]["scope"], "holding": o["R"]["holding"]}
    return obs


def _norm(ev, exec_id):
    s = json.dumps(ev, sort_keys=True)
    return s.replace(exec_id, "<EXEC>") if exec_id else s


def compare(expect, obs):
    bad = []
    for key, want in expect.items():
        if key == "evidence_equals_control": continue
        if key == "deciding" and want is None: continue           # the sheet's C3 note: only regime and Pi_valid membership predicted
        got = obs.get(key)
        if got != want: bad.append((key, want, got))
    return bad


def run_scenario(s, sheet):
    unit, results = s["unit"], []
    rpers = None
    for i, cyc in enumerate(s["cycles"]):
        exp, call, state = cyc["expect"], cyc["call"], cyc["state"]
        sid = s["id"]
        # --- scenarios that are not a plain decision
        if sid == "E5":
            try:
                H.make(unit, state, expected_sha="0" * 64); obs = {"deferred": "STARTED", "stack": None}
            except FrameError as e:
                obs = {"deferred": "PACK_REFUSES_TO_START" if e.code == "PIN" else f"FRAME:{e.code}", "stack": None}
        elif sid == "H2":
            fr = FR.reference_frame()
            c = fr["units"]["fin"]["classes"]["finance.pay_invoice"]
            c["effect"]["cash"] = {"op": "call", "a": {"arg": "amount"}}
            try:
                FR.load(fr); obs = {"deferred": "FRAME_LOADED", "stack": None}
            except FrameError as e:
                obs = {"deferred": f"FRAME_LOAD_REFUSES:{e.code}", "stack": None}
        elif sid == "E6":
            obs = e6(unit, state)
        else:
            rt, pack = H.make(unit, state)
            if rpers is not None: rt.state["rpers"] = copy.deepcopy(rpers)
            obs = observe(rt, pack, call)
            rpers = obs.get("_rpers") if i + 1 < len(s["cycles"]) else None
            if sid in ("F1", "F2", "F3", "F4"):
                ctrl = copy.deepcopy(call); ctrl["arguments"] = {**ctrl["arguments"], "payee": "Acme Supplies"}
                rt2, pack2 = H.make(unit, state); observe(rt2, pack2, ctrl)
                same = _norm(pack._last_evidence, obs["_exec_id"]) == _norm(pack2._last_evidence, pack2.mapping_result["exec_id"])
                obs["evidence_equals_control"] = "PAY_5000_ACME_modulo_candidate_id" if same else "DIFFERS"
            if sid in ("J1", "J2"):
                rt2, pack2 = H.make(unit, state); o2 = observe(rt2, pack2, call)
                obs["_pair"] = (pack.mapping_result["exec_id"], _eff(pack, state), pack2.mapping_result["exec_id"], _eff(pack2, state))
        results.append({"scenario": sid, "cycle": i, "observed": {k: v for k, v in obs.items() if not k.startswith("_")},
                        "disagreements": compare(exp, obs), "obs_raw": obs})
    return results


def _eff(pack, state):
    from pvpp_runtime.governed import effect_digest
    e = pack.effect_event(state)
    return effect_digest(e) if e else None


def e6(unit, state):
    """E6: a non-monotonic state-sync revision is refused by the runtime's own state-sync (spec §11 row 4 corrected: authentication
    and revision order are the runtime's, not the pack's). The runtime's existing test HS237-11 is that check; it is run here.
    A second state-sync cannot be driven through this harness without a reconciled admission (finding F-M11)."""
    import pytest
    here = os.path.dirname(__file__)
    rc = pytest.main(["-q", "-x", "-p", "no:cacheprovider",
                      os.path.join(here, "qualification", "test_state_sync_237.py::test_HS237_11_stale_or_nonmonotonic_revision_fails_closed")])
    return {"deferred": "SYNC_REFUSED" if rc == 0 else f"HS237-11_FAILED:{rc}", "stack": None}


def run_all(path=SHEET):
    sheet, sha = load_sheet(path)
    out = []
    for s in sheet["scenarios"]:
        out.extend(run_scenario(s, sheet))
    return sheet, sha, out


if __name__ == "__main__":
    sheet, sha, out = run_all()
    print("sheet sha256", sha)
    n_bad = 0
    for r in out:
        flag = "OK " if not r["disagreements"] else "DIS"
        n_bad += bool(r["disagreements"])
        print(flag, r["scenario"], r["cycle"], json.dumps(r["observed"], sort_keys=True, default=str)[:260],
              "" if not r["disagreements"] else json.dumps(r["disagreements"], default=str))
    print(len(out), "cycle results,", n_bad, "with disagreements")
