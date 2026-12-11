"""V2.3.219 regression tests for ChatGPT's V2.3.218 findings T218-01..06 and the qualified rulings on R-5 and R-9, plus the
coverage gaps ChatGPT named (second rebuild request, ambiguous stop binding). Written from the owner texts and the test report
before the 219 code."""
import copy
import json
import sqlite3
import pytest
import scenarios as S
import test_e2e_cycle as T
from pvpp_runtime import Runtime
from pvpp_runtime.execution import AdapterError, RuntimeDefect


def run(sc, **kw):
    rt = Runtime.from_scenario(sc, **kw)
    return rt, rt.run()


def _comp(**kw):
    c = {"in_hold": False, "completion_condition_met": False, "staged": False, "stage_boundary_complete": False,
         "milestones_reached": 0, "termination_cause": None}
    c.update(kw)
    return c


def _exit_policies():
    pol = S.policies()
    pol["S-buy"]["hold_exit"] = {"type": "STATES", "states": [{"id": "leave_store", "kind": "EXIT", "entry_conditions_hold": True,
                                                               "phase": None}],
                                 "binding": {"LIMIT_EXPIRED": "leave_store", "INSUFFICIENT": "leave_store",
                                             "GOVERNANCE_BLOCKED": "leave_store"}}
    return pol


# ---------------------------------------------------------------------------------------------------- T218-01
def test_T218_01_stop_without_completion_facts_fails_the_cycle():
    """ε §7: every ended episode receives exactly one completion result. An EXIT with no completion facts is not committed:
    the cycle fails with AdapterError and the loop state is unchanged (ChatGPT's reproduction)."""
    pol = _exit_policies()
    sc = S.scenario([S.cycle(environment=S.buy_events(), policies=pol), T.au(14, policies=pol)],
                    prof=S.profile(staleness_limit=None))
    rt = Runtime.from_scenario(sc)
    rt.run_cycle()
    before = copy.deepcopy(rt.state)
    with pytest.raises(AdapterError):
        rt.run_cycle()
    assert rt.state == before


def test_T218_01_stop_with_completion_facts_gets_one_result():
    """ε §§6–7: the EXIT ends the episode; the completion check assigns one result; the termination cause is the stop."""
    pol = _exit_policies()
    sc = S.scenario([S.cycle(environment=S.buy_events(), policies=pol),
                     T.au(14, policies=pol, context={"S-buy": {"COMPLETION": S.context(completion=_comp(milestones_reached=1))}})],
                    prof=S.profile(staleness_limit=None))
    rt, res = run(sc)
    (c,) = res[1]["continuation"].values()
    assert c["action"] == "EXIT" and c["cause"] == "LIMIT_EXPIRED"
    (done,) = res[1]["ended"].values()
    assert done == {"status": "exited", "result": "PARTIAL", "termination_cause": "EXIT"}
    assert rt.state["Act"] == {} and rt.state["history"][0]["result"] == "PARTIAL"


# ---------------------------------------------------------------------------------------------------- T218-02
def test_T218_02_held_episode_cannot_be_completed_by_adapter_assertion():
    """ε §7; Active Policy State §§4, 11: HOLD does not end an episode, and whether an episode is held is the runtime's
    persisted status, not an adapter field. Completion facts claiming in_hold false for a held episode are contradictory:
    the cycle fails and the episode stays held (ChatGPT's reproduction)."""
    sc = S.scenario([S.cycle(environment=S.buy_events()), T.au(14),
                     T.au(12, context={"S-buy": {"COMPLETION": S.context(completion=_comp(completion_condition_met=True), at_completion_point=True)}})],
                    prof=S.profile(staleness_limit=None))
    rt = Runtime.from_scenario(sc)
    rt.run(2)
    before = copy.deepcopy(rt.state)
    assert [e["status"] for e in before["Act"].values()] == ["held"]
    with pytest.raises(AdapterError):
        rt.run_cycle()
    assert rt.state == before


# ---------------------------------------------------------------------------------------------------- T218-03
def _fe_request(sub="sub-rice"):
    return {"substitute": {"id": sub, "domain": "food"}, "policy": "S-cont",
            "preliminary_domain": {"id": "food", "function": "nutrition", "predicate": "reserve above 0", "revision": 1},
            "conditioning": "w0", "model": "food-model:1", "L_P": 30, "evidence_method": "trajectory under the declared model"}


def _fe_reply(**over):
    r = {"reply": "SUPPORTED_LOCAL", "threshold_preservation": True, "reachability": True, "sustainability": True,
         "no_hidden_collapse": True, "horizon": 30, "censoring": "RIGHT_CENSORED_AT_L_P"}
    r.update(over)
    return r


def _fe_evidence():
    ev = S.evidence()
    ev["FRAMING"]["framing_evidence_requests"] = [_fe_request()]
    return ev


def test_T218_03_framing_evidence_is_a_logged_service_invocation():
    """Runtime spec §4 step 3 item 2; Shared Projection Service §10: Framing's FRAMING_EVIDENCE_ONLY request is served by the
    projection service inside the Framing stage, after Constraints and provisional criticality, and logged with a
    purpose-scoped identity that is never an ordinary projection identity. A preserving local substitute is established:
    disposition EXPANDED (Domain Framing §11)."""
    rt, (r,) = run(S.scenario([S.cycle(evidence=_fe_evidence(), framing_replies={"sub-rice": _fe_reply()})]), store=":memory:")
    stages = [i["stage"] for i in r["invocations"] if i["phase"] == "DECIDE"]
    assert stages[stages.index("CONSTRAINTS"):stages.index("FRAMING") + 1] == ["CONSTRAINTS", "CRIT", "FRAMING_EVIDENCE", "FRAMING"]
    fe = next(i for i in r["invocations"] if i["stage"] == "FRAMING_EVIDENCE")
    req = rt.store.blob(fe["input"])
    assert req["purpose"] == "FRAMING_EVIDENCE_ONLY" and req["snapshot_id"] == r["snapshot_id"] and req["unit"] == "i"
    assert set(req["lineage"]) == {"G", "Graph", "Pi", "Constraints"} and req["feasible_set_id"]
    assert fe["K_frame"].startswith("kframe:") and fe["K_frame"] != "food-model:1"
    assert r["decision"]["FRAMING"]["disposition"] == {"food": "EXPANDED"}
    assert r["outcome"] == "SELECTED"


def test_T218_03_reply_missing_a_required_field_is_integrity():
    """Shared Projection Service §10 item 4: a missing required reply field is an integrity failure routed by the Master
    Architecture, not an unresolved reply. Persisting: NO_SELECTION_INVALID_INPUT."""
    bad = _fe_reply(); del bad["reachability"]
    rt, (r,) = run(S.scenario([S.cycle(evidence=_fe_evidence(), framing_replies={"sub-rice": bad},
                                       rebuild={"framing_replies": {"sub-rice": copy.deepcopy(bad)}})]))
    assert r["rebuild"]["requested_by"] == "FRAMING" and r["rebuild"]["result"] == "PERSISTED"
    assert r["outcome"] == "NO_SELECTION_INVALID_INPUT"


def test_T218_03_substitute_replies_only_from_the_service():
    """Runtime spec §4 step 3 item 2: substitute evidence reaches Framing only as service replies. Adapter-stated replies are
    an integrity failure of the Framing stage; the rebuild with service requests repairs it."""
    ev = S.evidence()
    ev["FRAMING"]["substitutes"] = [{"id": "sub-rice", "domain": "food", **_fe_reply()}]
    rt, (r,) = run(S.scenario([S.cycle(evidence=ev, rebuild={"FRAMING": _fe_evidence()["FRAMING"]},
                                       framing_replies={"sub-rice": _fe_reply()})]))
    assert r["rebuild"]["requested_by"] == "FRAMING" and r["rebuild"]["result"] == "REPAIRED"
    assert r["decision"]["FRAMING"]["disposition"] == {"food": "EXPANDED"}


# ---------------------------------------------------------------------------------------------------- T218-04
def test_T218_04_replay_reexecutes_the_whole_cycle_and_checks_orchestration(tmp_path):
    """Runtime spec §6 capability 1 and §7: replay recomputes the cycle from the recorded snapshot inputs and external
    records, reproduces the complete invocation sequence, and checks the required call points, their order and the
    rebuild boundaries; capability 2 is checked separately."""
    db = str(tmp_path / "r.sqlite")
    stale = S.evidence(h_rev=2, h_snapshot_rev=1)
    run(S.scenario([S.cycle(evidence=stale, rebuild={"H": S.evidence()["H"]}, environment=S.buy_events()), T.au(14)]), store=db)
    fresh = Runtime.open(db)
    for k in range(2):
        rep = fresh.replay(k)
        assert all(rep[p]["match"] for p in ("orchestration", "reexecution", "operators", "transition")), rep


def test_T218_04_replay_detects_an_omitted_invocation(tmp_path):
    """A stored cycle whose log lacks a required invocation (final criticality) fails the orchestration check and the
    re-execution comparison, even though every remaining logged call reproduces."""
    db = str(tmp_path / "r.sqlite")
    run(S.scenario([S.cycle(environment=S.buy_events())]), store=db)
    con = sqlite3.connect(db)
    res = json.loads(con.execute("SELECT result FROM cycles WHERE idx = 0").fetchone()[0])
    crit = [i for i, e in enumerate(res["invocations"]) if e["stage"] == "CRIT"]
    del res["invocations"][crit[1]]
    con.execute("UPDATE cycles SET result = ? WHERE idx = 0", (json.dumps(res, sort_keys=True, separators=(",", ":")),))
    con.commit(); con.close()
    rep = Runtime.open(db).replay(0)
    assert rep["operators"]["match"] is True
    assert rep["orchestration"]["match"] is False and rep["reexecution"]["match"] is False


# ---------------------------------------------------------------------------------------------------- T218-05
def test_T218_05_violating_candidate_flag_reaches_sigma():
    """Restoration Adequacy §9: a violating candidate π^(c) is flagged, with its constraint; the flag is carried into Σ's
    candidate record unchanged (the runtime's copy of the reference schema is aligned with the owner)."""
    import test_e2e_more as M
    ev, pol = M._with_borrow()
    rt, (r,) = run(S.scenario([S.cycle(evidence=ev, policies=pol, environment=S.buy_events())]), store=":memory:")
    sig = next(i for i in r["invocations"] if i["stage"] == "SIGMA")
    cand = {c["id"]: c for c in rt.store.blob(sig["input"])["candidates"]}
    assert "VIOLATING_CANDIDATE" in cand["S-borrow"]["flags"] and cand["S-borrow"]["violates"] == "c1"
    assert r["selected"] == "S-borrow"


# ---------------------------------------------------------------------------------------------------- T218-06
def test_T218_06_invariant_violation_is_not_committed(tmp_path):
    """Runtime spec §4 step 9: a structural-invariant violation is a runtime defect, traced, never accepted as a continuation
    baseline. Here the environment reports the same event as realized and as projected-only."""
    db = str(tmp_path / "r.sqlite")
    env = S.buy_events()
    env["projected_only"].append({"event": "purchase", "delta": {"food": 6}})
    rt = Runtime.from_scenario(S.scenario([S.cycle(environment=env)]), store=db)
    before = copy.deepcopy(rt.state)
    with pytest.raises(RuntimeDefect) as e:
        rt.run_cycle()
    assert "PROJECTED_EVENT_APPLIED" in e.value.violations
    assert rt.state == before and rt.store.last_index() is None
    assert [d["cycle"] for d in rt.store.defects()] == [0]


# ---------------------------------------------------------------------------------------------------- R-5, R-9
def test_R5_info_seeking_trigger_reaches_next_snapshot(tmp_path):
    """Π Completeness §§5–7; Π §7.3; spec §4 step 11: a potential omission yields an INFO_SEEKING trigger, which is an input
    to the next snapshot's Π construction."""
    ev = S.evidence()
    ev["PI_COMPLETENESS"]["families"].append({"family_id": "F-ask", "family": "Information-seeking", "kind": None,
                                              "attemptability": "ATTEMPTABLE", "in_substrate": True, "known_gap_graph": False,
                                              "material": "UNRESOLVED", "materiality_items": [3], "violates": None})
    rt, res = run(S.scenario([S.cycle(evidence=ev, environment=S.buy_events()), T.au(14)]), store=str(tmp_path / "r.sqlite"))
    pi1 = next(i for i in res[1]["invocations"] if i["stage"] == "PI")
    assert {"type": "INFO_SEEKING", "target": "F-ask", "source": "PI_COMPLETENESS"} in rt.store.blob(pi1["input"])["prior_triggers"]


def test_R9_undeclared_event_source_is_not_assumed():
    """Expectation §4: every input to learning carries one of three source types. Missing provenance is not evidence of
    ownership: an event without a declared source fails the cycle."""
    env = {"realized": [{"event": "decay", "delta": {"food": -2}}], "projected_only": [], "unknown": []}
    rt = Runtime.from_scenario(S.scenario([S.cycle(environment=env)]))
    with pytest.raises(AdapterError):
        rt.run_cycle()
    assert rt.state["cycle"] == 0


# ---------------------------------------------------------------------------------------------------- coverage gaps
def test_second_rebuild_request_ends_the_cycle():
    """Master Architecture §6: after the token is used, any further integrity failure (here at a different stage) is a
    second request and ends the cycle in NO_SELECTION_INVALID_INPUT with that failure's subtype."""
    stale = S.evidence(h_rev=2, h_snapshot_rev=1)
    fixed = S.evidence()
    del fixed["CONSTRAINTS"]["records"]["S-buy"]
    rt, (r,) = run(S.scenario([S.cycle(evidence=stale, rebuild={"H": fixed["H"], "CONSTRAINTS": fixed["CONSTRAINTS"]})]))
    assert r["rebuild"]["requested_by"] == "H" and r["rebuild"]["result"] == "PERSISTED"
    assert r["outcome"] == "NO_SELECTION_INVALID_INPUT" and r["subtype"] == "CORRUPT"
    assert r["failing_stage"] == "CONSTRAINTS"


def test_ambiguous_stop_binding_aborts_and_returns():
    """Active Policy State §4 (W3P2-15); ε §6: with more than one applicable declared state and no binding for the cause, ε
    never chooses: STOP_BINDING_AMBIGUOUS, ABORT_RETURN, and the ended episode receives its completion result."""
    pol = S.policies()
    pol["S-buy"]["hold_exit"] = {"type": "STATES", "binding": {},
                                 "states": [{"id": "pause_a", "kind": "HOLD", "entry_conditions_hold": True, "phase": None},
                                            {"id": "pause_b", "kind": "HOLD", "entry_conditions_hold": True, "phase": None}]}
    sc = S.scenario([S.cycle(environment=S.buy_events(), policies=pol),
                     T.au(14, policies=pol, context={"S-buy": {"CONTINUATION": S.context(continuation_sufficient=False),
                                                               "COMPLETION": S.context(completion=_comp())}})])
    rt, res = run(sc)
    (c,) = res[1]["continuation"].values()
    assert c["action"] == "ABORT_RETURN" and "STOP_BINDING_AMBIGUOUS" in c["flags"]
    (done,) = res[1]["ended"].values()
    assert done == {"status": "cancelled", "result": "FAILED", "termination_cause": "ABORT_RETURN"}
