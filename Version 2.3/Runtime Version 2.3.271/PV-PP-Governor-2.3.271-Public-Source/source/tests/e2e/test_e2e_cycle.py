"""End-to-end cycle tests for V2.3.218. Expected outcomes are written from the owner texts before the orchestrator code;
each test names its owner basis. A failing test is fixed in the fixture evidence or the runtime, never in the expectation."""
import copy
import scenarios as S
from pvpp_runtime import Runtime

DECISION_ORDER = ["PHI", "H", "G", "R", "GRAPH", "PI", "PI_COMPLETENESS", "CONSTRAINTS", "CRIT", "FRAMING", "CRIT",
                  "OBJECTIVES", "PROJECTION", "ADEQUACY", "SIGMA"]


def run(sc, **kw):
    rt = Runtime.from_scenario(sc, **kw)
    return rt, rt.run()


def au(reserve, rate=-2, **kw):
    """An all-unresolved cycle: no credible condition, so every candidate is UNRESOLVED (Projection §; Adequacy §7)."""
    return S.cycle(evidence=S.evidence(reserve=reserve, rate=rate, all_unresolved=True), **kw)


# ---------------------------------------------------------------------------------------------------- A: resolved cycle
def test_A_resolved_cycle():
    """Master Architecture §§3–4; Runtime spec §4 steps 3–7. Survival (h_G,ub 5 ≤ τ_H,S 7, > τ_H,X 2; ℛ §5).
    S-cont breaches food at 5 inside L_P 30 with no recovery: INADEQUATE (Adequacy §7). S-buy holds food IN through L_P with
    recovery capability and continuation route (i): ROBUSTLY_ADEQUATE. Σ selects S-buy. ε entry: sufficient, B2 PASS (MODEL),
    instantiated (ε §5). Only realized events enter the bundle; the projected wage is excluded (Layer 1; spec §4 step 6)."""
    rt, (r,) = run(S.scenario([S.cycle(environment=S.buy_events())]))
    assert r["outcome"] == "SELECTED" and r["subtype"] is None
    assert r["regime"] == "Survival"
    assert r["classes"] == {"S-cont": "INADEQUATE", "S-buy": "ROBUSTLY_ADEQUATE"}
    assert r["selected"] == "S-buy"
    assert r["entry"]["result"] == "ENTERED" and r["entry"]["b2_result"] == "PASS"
    assert r["rebuild"] is None and r["record"] is None
    assert r["S"] == {"food": 14, "cash": 38}
    assert r["bundle"]["excluded"] == ["expected_wage"]
    assert [e["policy"] for e in rt.state["Act"].values()] == ["S-buy"]
    assert all(e["status"] == "active" for e in rt.state["Act"].values())
    # seven invocation points (spec §4 step 3): provisional criticality before Framing, final criticality after the lock
    assert [i["stage"] for i in r["invocations"] if i["phase"] == "DECIDE"] == DECISION_ORDER
    crits = [i for i in r["invocations"] if i["stage"] == "CRIT"]
    assert [c["provisional"] for c in crits] == [True, False]


# ---------------------------------------------------------------------------------------------------- B: all unresolved
def test_B_all_unresolved_continues_to_bound_then_holds():
    """Master Architecture §§8–9; System State Dynamics §12; ε §§6, 8. The route's bound is min(limit 5, h_G,ub 7) = 5, fixed at
    the route's first snapshot. Continuation is permitted while elapsed ≤ 5 (elapsed 0..5); at elapsed 6 the cause is
    LIMIT_EXPIRED and the bound HOLD state is entered. Each cycle writes NoNewSelection_t and starts no episode."""
    cycles = [S.cycle(environment=S.buy_events())]
    for k in range(1, 8):
        cycles.append(au(14 - 2 * (k - 1), environment={"realized": [{"event": "decay", "delta": {"food": -2}, "source": "OWN"}], "projected_only": [], "unknown": []}))
    rt, res = run(S.scenario(cycles))
    for k, r in enumerate(res[1:], start=1):
        assert r["outcome"] == "NO_SELECTION_ALL_UNRESOLVED"
        assert r["entry"] is None
        assert r["record"]["type"] == "NoNewSelection_t" and r["record"]["episode_started"] is False
        assert r["route"]["kind"] == "ALL_UNRESOLVED" and r["route"]["elapsed"] == k - 1
        assert r["route"]["bound"] == 5
    acts = [list(r["continuation"].values())[0] for r in res[1:]]
    assert [a["action"] for a in acts] == ["CONTINUE"] * 6 + ["HOLD"]
    assert acts[-1]["cause"] == "LIMIT_EXPIRED" and acts[-1]["state_entered"] == "pause_buying"
    assert [e["status"] for e in rt.state["Act"].values()] == ["held"]


def test_B2_bound_moves_forward_never_back():
    """Master Architecture §8 (batch 3, B3-02): a later cycle whose h_G,ub falls inside the bound brings the deadline forward
    (elapsed 1 + h_G,ub 1 = 2); a later, longer horizon never extends it."""
    decay = {"realized": [{"event": "decay", "delta": {"food": -2}, "source": "OWN"}], "projected_only": [], "unknown": []}
    cycles = [S.cycle(environment=S.buy_events()), au(14, environment=decay), au(12, rate=-12, environment=decay),
              au(10, rate=-1, environment=decay), au(8, rate=-1, environment=decay)]
    rt, res = run(S.scenario(cycles))
    assert [r["route"]["bound"] for r in res[1:]] == [5, 2, 2, 2]
    acts = [list(r["continuation"].values())[0]["action"] for r in res[1:]]
    assert acts == ["CONTINUE", "CONTINUE", "CONTINUE", "HOLD"]


# ---------------------------------------------------------------------------------------------------- C, D: rebuild token
def test_C_rebuild_repairs():
    """Master Architecture §§5–6; H §§5, 9. A stale H revision is an integrity failure: the token is used, H (the earliest
    stage reading the defective record) and everything after it is recomputed once from refreshed evidence, and the cycle
    resolves normally."""
    stale = S.evidence(h_rev=2, h_snapshot_rev=1)
    rt, (r,) = run(S.scenario([S.cycle(evidence=stale, rebuild={"H": S.evidence()["H"]}, environment=S.buy_events())]))
    assert r["rebuild"] == {"used": 1, "requested_by": "H", "from": "H", "subtype": "STALE_REVISION", "result": "REPAIRED"}
    assert r["outcome"] == "SELECTED" and r["selected"] == "S-buy"
    assert [i["stage"] for i in r["invocations"] if i["phase"] == "DECIDE"].count("H") == 2


def test_D_rebuild_persists():
    """Master Architecture §§6–7; ε §8. A defect that persists after the one rebuild ends the cycle in
    NO_SELECTION_INVALID_INPUT with its subtype. The active policy is checked against the last valid state (t 0) within the
    staleness limit: elapsed 1 ≤ 5, so it continues. NoNewSelection_t carries the subtype."""
    stale = S.evidence(h_rev=2, h_snapshot_rev=1)
    cycles = [S.cycle(environment=S.buy_events()), S.cycle(evidence=stale, rebuild={"H": copy.deepcopy(stale["H"])})]
    rt, res = run(S.scenario(cycles))
    r = res[1]
    assert r["outcome"] == "NO_SELECTION_INVALID_INPUT" and r["subtype"] == "STALE_REVISION"
    assert r["rebuild"]["result"] == "PERSISTED" and r["rebuild"]["used"] == 1
    assert r["route"] == {"kind": "INVALID_INPUT", "elapsed": 1, "bound": 5}
    assert r["record"]["subtype"] == "STALE_REVISION"
    (c,) = r["continuation"].values()
    assert c["cause"] == "SUFFICIENT" and c["action"] == "CONTINUE"


# ---------------------------------------------------------------------------------------------------- E: missing staleness limit
def test_E_missing_staleness_limit_holds_at_once():
    """Master Architecture §9 (batch 3, B3-01): with no declared limit the effective limit is zero and active policies stop at
    once, even at elapsed 0; traced MISSING_STALENESS_LIMIT."""
    cycles = [S.cycle(environment=S.buy_events()), au(14)]
    rt, res = run(S.scenario(cycles, prof=S.profile(staleness_limit=None)))
    r = res[1]
    (c,) = r["continuation"].values()
    assert c["cause"] == "LIMIT_EXPIRED" and c["action"] == "HOLD" and "MISSING_STALENESS_LIMIT" in c["flags"]
    assert r["route"]["elapsed"] == 0 and r["record"]["effective_staleness_limit"] == 0


# ---------------------------------------------------------------------------------------------------- F: entry insufficiency
def test_F_selected_not_entered_active_continues():
    """ε §5; Active Policy State §9. S-cont is selected but its timing precondition fails: SELECTED_NOT_ENTERED, no
    substitute, a re-evaluation trigger for the next cycle. The earlier S-buy episode receives its own continuation check."""
    flip = S.evidence(cont_fails=False, buy_ok=False)
    cycles = [S.cycle(environment=S.buy_events()),
              S.cycle(evidence=flip, context={"S-cont": {"ENTRY": S.context(preconditions={"timing": False})}})]
    rt, res = run(S.scenario(cycles))
    r = res[1]
    assert r["selected"] == "S-cont" and r["entry"]["result"] == "SELECTED_NOT_ENTERED"
    assert "REEVALUATE_NEXT_CYCLE" in r["entry"]["triggers"]
    (c,) = r["continuation"].values()
    assert c["cause"] == "SUFFICIENT" and c["action"] == "CONTINUE"
    assert [e["policy"] for e in rt.state["Act"].values()] == ["S-buy"]
    assert any(t.startswith("SELECTED_NOT_ENTERED:S-cont") for t in rt.state["carry"])


# ---------------------------------------------------------------------------------------------------- G: stops and completion
def _ep(rt):
    return next(iter(rt.state["Act"]))


def test_G1_completion_result():
    """ε §§4, 7: an episode reaching its completion condition ends COMPLETED, with the termination cause recorded separately,
    and leaves Act (Active Policy State §§3, 11)."""
    comp = {"in_hold": False, "completion_condition_met": True, "staged": False, "stage_boundary_complete": False,
            "milestones_reached": 1, "termination_cause": "COMPLETION_CONDITION"}
    cycles = [S.cycle(environment=S.buy_events()), au(14, context={"S-buy": {"COMPLETION": S.context(completion=comp, at_completion_point=True)}})]
    rt, res = run(S.scenario(cycles))
    (c,) = res[1]["completion"].values()
    assert c["episode_ended"] is True and c["result"] == "COMPLETED" and c["termination_cause"] == "COMPLETION_CONDITION"
    assert rt.state["Act"] == {} and [e["status"] for e in rt.state["history"]] == ["completed"]


def test_G2_held_episode_gets_no_result():
    """ε §7; spec §4 step 7: a held episode has not ended and receives no completion result."""
    held = {"in_hold": True, "completion_condition_met": False, "staged": False, "stage_boundary_complete": False,
            "milestones_reached": 0, "termination_cause": None}
    cycles = [S.cycle(environment=S.buy_events()), au(14), au(12, context={"S-buy": {"COMPLETION": S.context(completion=held, at_completion_point=True)}})]
    rt, res = run(S.scenario(cycles, prof=S.profile(staleness_limit=None)))
    (c,) = res[2]["completion"].values()
    assert c["episode_ended"] is False and "result" not in c
    assert [e["status"] for e in rt.state["Act"].values()] == ["held"]


def test_G3_insufficient_continuation_holds():
    """ε §§6, 8: continuation sufficiency fails inside the bound: cause INSUFFICIENT, the bound HOLD state."""
    cycles = [S.cycle(environment=S.buy_events()),
              au(14, context={"S-buy": {"CONTINUATION": S.context(continuation_sufficient=False)}})]
    rt, res = run(S.scenario(cycles))
    (c,) = res[1]["continuation"].values()
    assert c["cause"] == "INSUFFICIENT" and c["action"] == "HOLD" and c["state_entered"] == "pause_buying"


def test_G4_unsupported_continuation():
    """ε §6; Active Policy State §§4, 11: no applicable declared stop and the activity cannot cease: the policy continues
    flagged UNSUPPORTED_CONTINUATION, carried into the next cycle's state."""
    pol = S.policies()
    pol["S-buy"]["can_cease"] = False
    pol["S-buy"]["hold_exit"]["states"][0]["entry_conditions_hold"] = False
    cycles = [S.cycle(environment=S.buy_events(), policies=pol),
              au(14, policies=pol, context={"S-buy": {"CONTINUATION": S.context(continuation_sufficient=False)}})]
    rt, res = run(S.scenario(cycles))
    (c,) = res[1]["continuation"].values()
    assert c["action"] == "UNSUPPORTED_CONTINUATION"
    (e,) = rt.state["Act"].values()
    assert e["status"] == "active" and "UNSUPPORTED_CONTINUATION" in e["flags"]
    assert "UNSUPPORTED_CONTINUATION:S-buy" in rt.state["carry"]


# ---------------------------------------------------------------------------------------------------- H: replay and persistence
def test_H_replay_round_trip(tmp_path):
    """Spec §7 replay capabilities 1 and 2: re-executing the decision from the logged inputs reproduces every logged output
    hash; re-applying the logged bundle to the logged pre-state reproduces the post-state. Works from the store alone."""
    db = str(tmp_path / "run.sqlite")
    rt, res = run(S.scenario([S.cycle(environment=S.buy_events()), au(14)]), store=db)
    fresh = Runtime.open(db)
    for k in range(2):
        rep = fresh.replay(k)
        assert rep["decision"]["match"] is True and rep["decision"]["stages"] >= 1
        assert rep["transition"]["match"] is True


def test_H2_resume_from_store_equals_continuous_run(tmp_path):
    """Spec §5: state persisted between cycles. Stopping after cycle 0 and resuming from the store gives the same cycle-1
    result as a continuous run."""
    cycles = [S.cycle(environment=S.buy_events()), au(14)]
    _, cont = run(S.scenario(cycles))
    db = str(tmp_path / "run.sqlite")
    rt = Runtime.from_scenario(S.scenario(cycles), store=db)
    rt.run_cycle()
    rt2 = Runtime.from_scenario(S.scenario(cycles), store=db, resume=True)
    r1 = rt2.run_cycle()
    assert r1["decision_hash"] == cont[1]["decision_hash"] and r1["S"] == cont[1]["S"]
