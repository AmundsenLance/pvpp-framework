"""Further end-to-end checks for V2.3.218, each written from its owner text. They cover the token's typed origins, the
runtime's wiring identity checks, snapshot binding, Layer 1 effect typing, defect handling and determinism."""
import copy
import pytest
import scenarios as S
import test_e2e_cycle as T
from pvpp_runtime import Runtime
from pvpp_runtime.adapter import FixtureAdapter
from pvpp_runtime.environment import FixtureEnvironment
from pvpp_runtime.execution import AdapterError


def run(sc, **kw):
    rt = Runtime.from_scenario(sc, **kw)
    return rt, rt.run()


def decide_stages(r):
    return [i["stage"] for i in r["invocations"] if i["phase"] == "DECIDE"]


def _revision_needed():
    ev = S.evidence()
    ev["FRAMING"]["upstream_evidence"].update({"owner_revision_needed": True, "revision_kind": "THRESHOLD_APPLICABILITY"})
    return ev


def test_framing_rebuild_starts_at_phi():
    """Domain Framing §11 (draft 5, OB1-07): an owner-record revision can change what Φ and H read, so the rebuild starts at
    Φ, Framing's typed origin; the stack is recomputed from Φ once (Master Architecture §6)."""
    rt, (r,) = run(S.scenario([S.cycle(evidence=_revision_needed(), rebuild={"FRAMING": S.evidence()["FRAMING"]})]))
    assert r["rebuild"] == {"used": 1, "requested_by": "FRAMING", "from": "PHI", "subtype": "STALE_REVISION", "result": "REPAIRED"}
    assert r["outcome"] == "SELECTED" and decide_stages(r).count("PHI") == 2


def test_framing_rebuild_persists():
    """Domain Framing §11; Master Architecture §6: a second request finds no token, so Framing itself ends the cycle in
    NO_SELECTION_INVALID_INPUT with subtype STALE_REVISION (OB1-07a)."""
    rt, (r,) = run(S.scenario([S.cycle(evidence=_revision_needed(), rebuild={"FRAMING": _revision_needed()["FRAMING"]})]))
    assert r["outcome"] == "NO_SELECTION_INVALID_INPUT" and r["subtype"] == "STALE_REVISION"
    assert r["rebuild"]["result"] == "PERSISTED"


def test_keyed_records_must_cover_the_candidate_set():
    """Runtime wiring rule (decision.py) under Constraint System §3 and Master Architecture §§5–6: a constraint record set that
    omits a Π candidate is an integrity failure of the Constraint System stage, rebuilt once from that stage."""
    ev = S.evidence()
    good = copy.deepcopy(ev["CONSTRAINTS"])
    del ev["CONSTRAINTS"]["records"]["S-buy"]
    rt, (r,) = run(S.scenario([S.cycle(evidence=ev, rebuild={"CONSTRAINTS": good})]))
    assert r["rebuild"]["requested_by"] == "CONSTRAINTS" and r["rebuild"]["from"] == "CONSTRAINTS"
    assert r["rebuild"]["result"] == "REPAIRED" and r["selected"] == "S-buy"


def test_projection_record_bound_to_another_snapshot():
    """Σ §2: a projection record bound to another snapshot is an integrity failure; rebuilt from the Projection stage."""
    ev = S.evidence(snapshot_id="i-t99")
    rt, (r,) = run(S.scenario([S.cycle(evidence=ev, rebuild={"PROJECTION": S.evidence()["PROJECTION"]})]))
    assert r["rebuild"]["requested_by"] == "PROJECTION" and r["rebuild"]["result"] == "REPAIRED"
    assert r["outcome"] == "SELECTED"


def test_missing_limit_invalid_input_stops_at_once():
    """Master Architecture §9 (B3-01) on the invalid-input route: no declared limit, effective zero, stop at once."""
    stale = S.evidence(h_rev=2, h_snapshot_rev=1)
    cycles = [S.cycle(environment=S.buy_events()), S.cycle(evidence=stale, rebuild={"H": copy.deepcopy(stale["H"])})]
    rt, res = run(S.scenario(cycles, prof=S.profile(staleness_limit=None)))
    (c,) = res[1]["continuation"].values()
    assert res[1]["outcome"] == "NO_SELECTION_INVALID_INPUT"
    assert c["cause"] == "LIMIT_EXPIRED" and c["action"] == "HOLD" and "MISSING_STALENESS_LIMIT" in c["flags"]


def test_layer1_effect_rows_are_typed():
    """Symbol Table §5A; Layer 1: realized effect rows are typed, no net balance is formed and negative PV is not
    representable."""
    env = S.buy_events()
    env["realized"][1]["rows"] = [{"effect_id": "e1", "claim": "HARM", "recipient": "j"},
                                  {"effect_id": "e2", "claim": "PRODUCTIVE", "recipient": "j", "pv_value": -3}]
    rt, (r,) = run(S.scenario([S.cycle(environment=env)]))
    te = r["typed_effects"]
    assert te["rows"]["e1"]["effect_kind"] == "ADVERSE_CONSEQUENCE"
    assert te["rejected"]["e2"] == "NEGATIVE_PV_NOT_REPRESENTABLE"
    assert r["S"] == {"food": 14, "cash": 38}


class _NoContinuation(FixtureAdapter):
    def context(self, policy_id, check, t, state):
        return None if check == "CONTINUATION" else super().context(policy_id, check, t, state)


def test_adapter_gap_is_not_defaulted_and_state_is_kept():
    """ε §8 needs continuation sufficiency from the execution context; the runtime never supplies a favourable default. A
    missing record stops the cycle and leaves the loop state as it was (spec §4 step 9: never repaired silently)."""
    sc = S.scenario([S.cycle(environment=S.buy_events()), T.au(14)])
    rt = Runtime(sc["unit"], sc["profile"], _NoContinuation(sc), FixtureEnvironment(sc), sc["initial_state"])
    rt.run_cycle()
    before = copy.deepcopy(rt.state)
    with pytest.raises(AdapterError):
        rt.run_cycle()
    assert rt.state == before


def test_identical_runs_are_identical():
    """Spec §3 (determinism declaration) and §7: the same inputs give the same decision hashes, records and state."""
    cycles = [S.cycle(environment=S.buy_events()), T.au(14), T.au(12)]
    _, a = run(S.scenario(cycles))
    _, b = run(S.scenario(cycles))
    assert [x["decision_hash"] for x in a] == [x["decision_hash"] for x in b]
    assert a == b


ALL = {
    "A": [S.cycle(environment=S.buy_events())],
    "B": [S.cycle(environment=S.buy_events())] + [T.au(14 - 2 * (k - 1)) for k in range(1, 8)],
    "D": [S.cycle(environment=S.buy_events()),
          S.cycle(evidence=S.evidence(h_rev=2, h_snapshot_rev=1), rebuild={"H": S.evidence(h_rev=2, h_snapshot_rev=1)["H"]})],
    "F": [S.cycle(environment=S.buy_events()),
          S.cycle(evidence=S.evidence(cont_fails=False, buy_ok=False),
                  context={"S-cont": {"ENTRY": S.context(preconditions={"timing": False})}})],
}


@pytest.mark.parametrize("name", sorted(ALL))
def test_structural_invariants_hold(name):
    """Spec §4 step 9: the structural invariants hold in every cycle (one typed outcome, one result per ε check point, no
    projected event applied, NoNewSelection_t exactly for no-selection cycles, no episode without a selection)."""
    _, res = run(S.scenario(ALL[name]))
    assert all(r["validation"] == [] for r in res)


def test_pi_completeness_omission_rebuilds_from_pi():
    """Π Completeness §§4, 9 (draft 6, OB1-11): an undecided stop binding is an established omission attributed to Π, routed
    REBUILD_PI; the token recomputes from Π with the revised policy records."""
    bad = S.policies()
    bad["S-buy"]["stop_binding"] = "UNDECIDED"
    rt, (r,) = run(S.scenario([S.cycle(policies=bad, rebuild={"policies": S.policies()}, environment=S.buy_events())]))
    assert r["rebuild"] == {"used": 1, "requested_by": "PI_COMPLETENESS", "from": "PI", "subtype": "ESTABLISHED_OMISSION",
                            "result": "REPAIRED"}
    assert r["selected"] == "S-buy" and r["entry"]["result"] == "ENTERED"


def test_all_unresolved_bound_not_restarted_by_invalid_cycle():
    """Master Architecture §8: the all-unresolved bound is fixed at the route's first snapshot and never restarted or extended.
    Runtime reading (release notes R-1): an intervening invalid-input cycle is not a resolved cycle, so it does not end the
    all-unresolved route; elapsed keeps counting from the route's first cycle."""
    stale = S.evidence(h_rev=2, h_snapshot_rev=1)
    cycles = [S.cycle(environment=S.buy_events()), T.au(14),
              S.cycle(evidence=stale, rebuild={"H": copy.deepcopy(stale["H"])}), T.au(12)]
    rt, res = run(S.scenario(cycles))
    assert res[1]["route"] == {"kind": "ALL_UNRESOLVED", "elapsed": 0, "bound": 5}
    assert res[2]["route"] == {"kind": "INVALID_INPUT", "elapsed": 1, "bound": 5}
    assert res[3]["route"] == {"kind": "ALL_UNRESOLVED", "elapsed": 2, "bound": 5}


def _with_borrow():
    """Existential (h_G,ub 1 ≤ τ_H,X 2). A third candidate, S-borrow, violates the declared contractual constraint c1;
    Existential relaxes every conditional class (Symbol Table §4D default). S-cont and S-buy breach food at 1 inside L_P 10."""
    ev = S.evidence(reserve=2, rate=-2, cont_fails=True, buy_ok=False)
    ev["GRAPH"]["transformations"].append({"transformation_id": "T-borrow", "from": "store", "to": "pantry", "class": "transfer",
                                           "attemptability": "ATTEMPTABLE", "domains": ["food"], "irreversible": False})
    ev["PI"]["seeds"].append({"seed_id": "S-borrow", "family": "Structural shift", "kind": None, "attemptability": "ATTEMPTABLE",
                              "addresses": ["food"], "activation_conditional": None, "violates": "c1"})
    ev["PI"]["conditional_constraints"] = [{"c": "c1", "class": "CONTRACTUAL", "genuinely_conditional": True}]
    ev["PI_COMPLETENESS"]["families"].append({"family_id": "F-borrow", "family": "Structural shift", "kind": None,
                                              "attemptability": "ATTEMPTABLE", "in_substrate": True, "known_gap_graph": False,
                                              "material": "TRUE", "materiality_items": [3], "violates": "c1",
                                              "violates_class": "CONTRACTUAL"})
    ev["CONSTRAINTS"]["records"]["S-borrow"] = {"continuation_member": None, "hard_violations": [], "violates": "c1", "soft": [],
                                                "conditional_violations": [{"c": "c1", "class": "CONTRACTUAL",
                                                                            "genuinely_conditional": True}],
                                                "otherwise_executable": True}
    ev["OBJECTIVES"]["resp"]["S-borrow"] = {"b0": {}}
    pe = ev["PROJECTION"]
    for c in ("S-cont", "S-buy"):
        pe["raw"][c]["w0|none"]["dtraj"]["food"]["timeline"] = [[0, 1, "IN"], [1, 30, "OUT"]]
    pe["raw"]["S-borrow"] = copy.deepcopy(S.evidence()["PROJECTION"]["raw"]["S-buy"])
    pe["protocol"]["generation"]["S-borrow"] = {"w0": ["none"]}
    pe["coverage"]["S-borrow"] = {"food": {"status": "SUPPORTED_SCOPE", "hazards": []}}
    pol = S.policies()
    pol["S-borrow"] = {**copy.deepcopy(pol["S-buy"]), "id": "S-borrow", "family_id": "F-borrow"}
    return ev, pol


def test_regime_permitted_violation_selected_when_necessary():
    """Constraint System §§8–9; Σ (relaxation): no compliant candidate is adequate and the violating candidate is, so Σ orders
    the adequate set with the violation (RELAXATION_NECESSARY), eligibility basis REGIME_PERMITTED_VIOLATION."""
    ev, pol = _with_borrow()
    rt, (r,) = run(S.scenario([S.cycle(evidence=ev, policies=pol, environment=S.buy_events())]))
    assert r["regime"] == "Existential"
    assert r["classes"]["S-borrow"] in ("ROBUSTLY_ADEQUATE", "RISK_TOLERANT_ADEQUATE")
    assert r["classes"]["S-cont"] == r["classes"]["S-buy"] == "INADEQUATE"
    assert r["selected"] == "S-borrow" and r["decision"]["SIGMA"]["relaxation"] == "RELAXATION_NECESSARY"
