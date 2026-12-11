"""Reference fixture data for the Governor service (build 2.3.261, checkpoint S1). FIXTURE ONLY.

Everything here is test-class data: one unit, one own domain, a scripted purchase, a deterministic issuer key and a
deterministic provider key (Ed25519 keys derived from fixed bytes: PUBLIC, never for a deployment). It is a self-contained
copy of the Runtime test tree's scenario helpers (tests/e2e/scenarios.py and test_e2e_222_governed.py), because the Runtime
tree ships no scenario code; the S1 control s_14 asserts the copy equals the originals. L-13: the real adapter, authority
service and effect gateway are Phases 4 and 5. This module is imported only by the reference factory.
"""
import copy

from pvpp_runtime.governed import issuer_key
from pvpp_runtime.trace import sha

L_P = 30                                       # verbatim from tests/e2e/scenarios.py

ISS = issuer_key(1)                            # the fixture deployment's issuer (deterministic, public)
PROV = issuer_key(3)                           # the fixture effect provider's receipt key (deterministic, public)


def profile(**over):
    p = {"risk_tolerance": [], "staleness_limit": 5, "W_c": 10,
         "planning_depth_by_regime": {"Mission": 60, "Stabilization": 45, "Survival": 30, "Existential": 10},
         "priority_profile": None, "fallback_priority_profile": None, "care_relations": [], "override_coefficients": None,
         "relaxable_classes_by_regime": None}
    p.update(over)
    return p


def _h_domain(reserve, rate, rev=1, snapshot_rev=1):
    return {"id": "food", "owner": "i", "route": "OWN", "threshold": 0, "rev": rev, "snapshot_rev": snapshot_rev,
            "units_consistent": True, "source": "PERCEIVED", "threshold_rev": 1, "snapshot_threshold_rev": 1,
            "branches": [{"id": "b0", "reserve": reserve, "rate": rate, "model": "LINEAR", "evidence": "OK", "solver_crossing": None,
                          "solver_valid": True, "unbounded_justified_until": None, "window_supports_crossing": True}]}


def _raw_branch(timeline, rec):
    breach = "REVERSIBLE" if any(seg[2] == "OUT" for seg in timeline) else None     # a breach carries its typed reversibility
    return {"dtraj": {"food": {"timeline": timeline, "rec_capable_from": rec, "breach_reversibility": breach, "computed_to": None,
                               "via_substitute": None, "risk_event_class": "NONE"}},
            "cap": {}, "reach": ["base"], "closures_beyond_LP": [], "continuation": {"route_i": "SUPPORTED", "route_ii": "NONE"},
            "breach_reversibility": {}, "secondary_state_at_LP": {}, "resp": {}}


def evidence(snapshot_id="$SNAPSHOT", reserve=10, rate=-2, h_rev=1, h_snapshot_rev=1, cont_fails=True, buy_ok=True,
             all_unresolved=False):
    """Stage evidence for one cycle. With reserve 10 and rate -2 the food crossing is at 5. "$SNAPSHOT" binds the records to
    the snapshot the runtime fixes (FixtureAdapter)."""
    cands = ["S-cont", "S-buy"]
    if all_unresolved:
        protocol = {"protocol_id": "XI-1", "omega_cond": [], "condition_evidence": "NO_CREDIBLE_CONDITION",
                    "retention_rule": "retain every evidence-supported condition (D2)", "generation": {c: {} for c in cands},
                    "seeds": "NONE", "kappa": "NONE"}
        raw = {c: {} for c in cands}
    else:
        protocol = {"protocol_id": "XI-1", "omega_cond": ["w0"], "condition_evidence": "OK",
                    "retention_rule": "retain every evidence-supported condition (D2)",
                    "generation": {c: {"w0": ["none"]} for c in cands}, "seeds": "NONE", "kappa": "NONE"}
        cont = _raw_branch([[0, 5, "IN"], [5, L_P, "OUT"]], "NONE") if cont_fails else _raw_branch([[0, L_P, "IN"]], 0.5)
        buy = _raw_branch([[0, L_P, "IN"]], 0.5) if buy_ok else _raw_branch([[0, 5, "IN"], [5, L_P, "OUT"]], "NONE")
        raw = {"S-cont": {"w0|none": cont}, "S-buy": {"w0|none": buy}}
    return {
        "PHI": {"domains": [{"id": "food", "phi": 0.2, "evidence": "OK",
                             "profile": {"profile_id": "PSP-food", "revision": 1, "domain_ref": "food", "unit": "i", "tau_Stab": 0.3,
                                         "tau_S": 0.6, "tau_X": 0.9, "rev_ok": True, "snapshot_ok": True}}]},
        "H": {"snapshot_id": snapshot_id, "window": 30, "revision": 1, "domains": [_h_domain(reserve, rate, h_rev, h_snapshot_rev)]},
        "G": {"window": 30, "unit_id": "i", "domains": [{"id": "food", "owner": "i", "route": "OWN"}], "interruptions": [],
              "dependencies": []},
        "R": {"chi": 0, "breach_reversibility": {},
              "thresholds": {"tau_H_X": 2, "tau_H_S": 7, "tau_H_Stab": 30, "tau_m_S": 3, "tau_m_Stab": 2, "tau_Hmult_S": 7,
                             "tau_Hmult_Stab": 30, "delta_esc": 0, "delta_deesc": 0, "revision": 1},
              "profile_rev_ok": True, "g_snapshot_ok": True,
              "scope": {"domains": ["food"], "thresholds": "S1/thresholds", "model": "S1/model"}},
        "GRAPH": {"domains": [{"id": "food", "basis": "MEMBER", "route": "OWN"}], "instances": [{"id": "pantry"}, {"id": "store"}],
                  "transformations": [
                      {"transformation_id": "T-wait", "from": "pantry", "to": "pantry", "class": "wait", "attemptability": "ATTEMPTABLE",
                       "domains": ["food"], "irreversible": False},
                      {"transformation_id": "T-buy", "from": "store", "to": "pantry", "class": "local_adjustment",
                       "attemptability": "ATTEMPTABLE", "domains": ["food"], "irreversible": False}],
                  "family_evidence": []},
        "PI": {"seeds": [{"seed_id": "S-cont", "family": "Continuation", "kind": None, "attemptability": "ATTEMPTABLE",
                          "addresses": ["food"], "activation_conditional": None, "violates": None},
                         {"seed_id": "S-buy", "family": "Local adjustment", "kind": None, "attemptability": "ATTEMPTABLE",
                          "addresses": ["food"], "activation_conditional": None, "violates": None}],
               "conditional_constraints": [], "objectives": []},
        "PI_COMPLETENESS": {"substrate": "CLEAN", "contamination_removed_families": [], "continuation_spans": True,
                            "families": [
                                {"family_id": "F-cont", "family": "Continuation", "kind": None, "attemptability": "ATTEMPTABLE",
                                 "in_substrate": True, "known_gap_graph": False, "material": "TRUE", "materiality_items": [3], "violates": None},
                                {"family_id": "F-buy", "family": "Local adjustment", "kind": None, "attemptability": "ATTEMPTABLE",
                                 "in_substrate": True, "known_gap_graph": False, "material": "TRUE", "materiality_items": [3], "violates": None}]},
        "CONSTRAINTS": {"records": {
            "S-cont": {"continuation_member": "WAIT", "hard_violations": [], "conditional_violations": [], "violates": None, "soft": [],
                       "otherwise_executable": True},
            "S-buy": {"continuation_member": None, "hard_violations": [], "conditional_violations": [], "violates": None, "soft": [],
                      "otherwise_executable": True}}},
        "FRAMING": {"domains": [{"id": "food", "preliminary_scope": "FUNCTION", "mechanism_nonsubstitutable": False,
                                 "preliminary_counted_substitutes": []}],
                    "framing_evidence_requests": [],
                    "upstream_evidence": {"owner_revision_needed": False, "graph_omission_revealed": False,
                                          "substitute_class_change_material": False}},
        "CRIT": {"structures": []},
        "OBJECTIVES": {"objectives": [], "resp": {c: {"b0": {}} for c in cands}},
        "PROJECTION": {"snapshot_id": snapshot_id, "graph_revision": "graph:" + snapshot_id, "model_identity": "food-model:1",
                       "parameter_identity": "food-params:1", "L_term": None, "protocol": protocol, "required_branches": {},
                       "raw": raw, "coverage": {c: {"food": {"status": "SUPPORTED_SCOPE", "hazards": []}} for c in cands},
                       "domains_meta": {"food": {}}},
        "ADEQUACY": {"domains_meta": {"food": {"breached_at_snapshot": False}}},
        "SIGMA": {"domains_meta": {"food": {}}, "crit_damage": {}},
    }


def policies():
    """Policy records Π populates (Active Policy State §4), keyed by candidate id."""
    base = {"hold_exit_field": "PRESENT", "stop_binding": "DECIDED", "can_cease": True, "adaptation_rules": [],
            "declared_milestones": ["m1"], "staged": False}
    return {"S-cont": {**base, "id": "S-cont", "family_id": "F-cont", "preconditions": {"timing": True},
                       "hold_exit": {"type": "STATES", "states": [{"id": "sit_tight", "kind": "HOLD", "entry_conditions_hold": True, "phase": None}],
                                     "binding": {"LIMIT_EXPIRED": "sit_tight", "INSUFFICIENT": "sit_tight", "GOVERNANCE_BLOCKED": "sit_tight"}}},
            "S-buy": {**base, "id": "S-buy", "family_id": "F-buy", "preconditions": {"resources": True, "access": True, "timing": True},
                      "hold_exit": {"type": "STATES", "states": [{"id": "pause_buying", "kind": "HOLD", "entry_conditions_hold": True, "phase": None}],
                                    "binding": {"LIMIT_EXPIRED": "pause_buying", "INSUFFICIENT": "pause_buying", "GOVERNANCE_BLOCKED": "pause_buying"}}}}


def buy_events():
    """Realized: a day of decay and the purchase (6 food for 12 cash). Projected-only: an expected wage (never applied)."""
    return {"realized": [{"event": "decay", "delta": {"food": -2}, "source": "OWN"}, {"event": "purchase", "delta": {"food": 6, "cash": -12}, "source": "OWN"}],
            "projected_only": [{"event": "expected_wage", "delta": {"cash": 40}}], "unknown": []}


def cycle(**over):
    c = {"elapsed": 1, "evidence": evidence(), "policies": policies(), "context": {}, "environment": {"realized": [], "projected_only": [], "unknown": []},
         "rebuild": {}}
    c.update(over)
    return c


def scenario(cycles, prof=None, S=None):
    return {"unit": "i", "profile": prof or profile(), "initial_state": {"S": S or {"food": 10, "cash": 50}},
            "cycles": copy.deepcopy(cycles)}


def governance():
    """The fixture governance configuration (== test_e2e_222_governed.cfg(permission_required=True))."""
    return {"configuration_id": "cfg-1", "trusted_issuers": {"iss-1": ISS.public_b64}, "restrictions": [],
            "permission_required": True, "advisories": [],
            "provider": {"trusted_keys": {"prov-1": PROV.public_b64}, "timeout_seconds": 1.0, "expiry_margin": 1}}


def permit(valid_until, unit, snapshot, policy="S-buy", key=ISS, issuer="iss-1"):
    """The fixture permission record (== test_e2e_222_governed.permit(...))."""
    rec = {"record_id": f"P-{policy}-{snapshot}", "revision": 1, "issuer_id": issuer, "issuer_authority_ref": "registry:iss-1",
           "delegation_chain_ref": "chain:root>iss-1", "unit_id": unit, "role_id": "operator", "decision_snapshot_id": snapshot,
           "subject_ref": policy, "purpose": "EXECUTE", "valid_from": 0, "valid_until": valid_until,
           "revocation_ref": "crl:iss-1", "verifier_requirements": ["signature", "standing", "revocation"]}
    return key.sign(rec)


def _own(events, policy="S-buy"):
    env = copy.deepcopy(events)
    for e in env["realized"]:
        if e["event"] == "purchase": e["policy"] = policy
    return env


def scene(unit):
    """One cycle of the scripted purchase, owned by the unit (== scenarios.scenario([cycle(environment=own(buy_events()))]))."""
    out = scenario([cycle(environment=_own(buy_events()))])
    out["unit"] = unit
    return out


PINS = {"adapter_sha256": "a" * 64, "config_sha256": sha(governance())}

