"""Regression tests for ChatGPT review P3E6. Model-internal tests; A2 carries the matching frozen hostile vectors."""
import copy, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pvpp_runtime.core.common import run_guarded
from pvpp_runtime.core.stages import STAGES
from pvpp_runtime.core.projection import projection
from pvpp_runtime.core import sigma as S
from test_p3e1_fixes import proj, rawb, scand, sin
from test_input_discipline import gin, field
from test_p3e5 import fr, harness


def pin(cls="CONTRACTUAL", **kw):
    x = {"regime": "Existential", "G": {"members": {"food": ["ACUTE"]}, "unresolved_dependencies": []}, "prior_triggers": [],
         "R_basis": [], "conditional_constraints": [{"c": "lease", "class": cls}],
         "seeds": [{"seed_id": "S-break", "family": "Structural shift", "attemptability": "ATTEMPTABLE", "activation_conditional": None,
                    "addresses": ["food"], "violates": "lease", "kind": None}]}
    x.update(kw); return x

_ABSENT = object()
def cin(cls="CONTRACTUAL", regime="Survival", relax=_ABSENT):
    x = {"regime": regime,
         "candidates": [{"id": "V", "continuation_member": None, "hard_violations": [], "otherwise_executable": True,
                         "conditional_violations": [{"c": "lease", "class": cls, "genuinely_conditional": True}]},
                        {"id": "W", "continuation_member": "WAIT", "hard_violations": [], "otherwise_executable": True,   # waiting is
                         "conditional_violations": []}]}                                                                 # always feasible
    if relax is not _ABSENT: x["relaxable_classes_by_regime"] = relax           # Symbol Table §4D draft 9 (QA-02): owner-optional
    return x


# ------------------------------------------------------------------ P3E6-01: closed conditional-class vocabulary
def test_undefined_conditional_class_fails_before_regime_relaxation():
    out = STAGES["PI"](pin("BOGUS"))                                     # ChatGPT's reproduction: Existential, violating seed
    assert out["integrity"]["kind"] == "INVALID_FIELD_VALUE" and out["integrity"]["field"] == "conditional_constraints[].class"
    assert STAGES["PI"](pin("CONTRACTUAL"))["violating_candidates"][0]["seed"] == "S-break"
    out = STAGES["CONSTRAINTS"](cin("BOGUS", regime="Existential"))
    assert out["integrity"]["kind"] == "INVALID_FIELD_VALUE"

def test_relaxation_guard_rejects_undefined_class_for_every_caller():
    from pvpp_runtime.core.construction import relaxation_permitted
    from pvpp_runtime.core.types import Regime, IntegrityFailure
    import pytest
    from pvpp_runtime.core.construction import class_map
    eff = class_map({}, "PI")                                             # absent map: the owner default
    with pytest.raises(IntegrityFailure): relaxation_permitted(Regime.Existential, "BOGUS", eff, "PI")
    assert relaxation_permitted(Regime.Existential, "CUSTOMARY", eff, "PI") is True
    assert relaxation_permitted(Regime.Survival, "CUSTOMARY", eff, "PI") is False


# ------------------------------------------------------------------ P3E6-02: permission binds adequate candidates too
def test_violating_candidate_with_permission_false_is_contradictory_input():
    """Closure condition A: Σ never filters a candidate that should not be in Π_valid(t); its presence is integrity."""
    V = scand("V", {"f": ["EXACT", 5]}, 1, cls="ROBUSTLY_ADEQUATE", violates="lease", violation_regime_permitted=False)
    for cands in ([V], [V, scand("C", {"f": ["EXACT", 4]}, 2, cls="ROBUSTLY_ADEQUATE")],      # ChatGPT's attack: compliant C present
                  [V, scand("C", {"f": ["EXACT", 4]}, 2, cls="INADEQUATE")]):
        out = run_guarded(S.sigma, sin(cands, ["f"]))
        assert "selected" not in out and out["integrity"]["kind"] == "CONTRADICTORY_RECORDS" and out["integrity"]["candidate"] == "V"
    V2 = dict(V, violation_regime_permitted=True)
    out = S.sigma(sin([V2], ["f"]))
    assert out["selected"] == "V" and out["eligibility_basis"] == {"V": "REGIME_PERMITTED_VIOLATION"}

def test_violating_candidate_permission_null_is_missing():
    V = scand("V", {"f": ["EXACT", 5]}, 1, cls="ROBUSTLY_ADEQUATE", violates="lease", violation_regime_permitted=None)
    assert field(run_guarded(S.sigma, sin([V], ["f"])))[:2] == ("SIGMA", "MISSING_REQUIRED_INPUT")


# ------------------------------------------------------------------ P3E6-03: relaxable_classes structure
def test_relaxable_classes_structure_checked_recursively():
    for bad in ({"Survival": "XCONTRACTUALX"}, {"Survival": ["BOGUS"]}, {"Hurricane": ["CONTRACTUAL"]}, ["CONTRACTUAL"], None):
        out = STAGES["CONSTRAINTS"](cin(relax=bad))
        assert out["integrity"]["kind"] == "INVALID_FIELD_VALUE" and out["integrity"]["field"].startswith("relaxable_classes_by_regime"), (bad, out)
    assert STAGES["CONSTRAINTS"](cin(relax={"Survival": ["CONTRACTUAL"]}))["valid"] == ["V", "W"]
    assert STAGES["CONSTRAINTS"](cin(relax={"Survival": ["CUSTOMARY"]}))["removed"] == {"V": "REGIME_DOES_NOT_PERMIT"}


def test_relaxable_classes_absent_relaxes_only_in_existential():
    """QA-02 (Symbol Table §4D draft 9): absent, only Existential relaxes; Existential relaxes every conditional class."""
    assert STAGES["CONSTRAINTS"](cin())["removed"] == {"V": "REGIME_DOES_NOT_PERMIT"}
    assert STAGES["CONSTRAINTS"](cin(regime="Existential"))["valid"] == ["V", "W"]


def test_wait_member_is_never_removed_and_an_empty_valid_set_is_corrupt():
    """Constraint System §5 draft 4 (OB1, Lance's decision): constraints filter acts; the wait member is never removed by hard
    or conditional constraints. An empty valid set is CORRUPT EMPTY_VALID_SET, detected here and rebuilt from Constraints."""
    x = cin(); x["candidates"][1]["hard_violations"] = ["h1"]
    x["candidates"][1]["conditional_violations"] = [{"c": "lease", "class": "CONTRACTUAL", "genuinely_conditional": True}]
    out = STAGES["CONSTRAINTS"](x)
    assert out["valid"] == ["W"] and out["removed"] == {"V": "REGIME_DOES_NOT_PERMIT"}
    x = cin(); del x["candidates"][1]
    out = STAGES["CONSTRAINTS"](x)
    assert out["integrity"]["kind"] == "EMPTY_VALID_SET" and out["integrity"]["subtype"] == "CORRUPT" and out["rebuild_from"] == "CONSTRAINTS"


def test_relaxable_classes_profile_constraints():
    for bad in ({"Mission": ["CONTRACTUAL"], "Stabilization": ["CONTRACTUAL"], "Survival": ["CONTRACTUAL"]},
                {"Stabilization": ["CONTRACTUAL"], "Survival": []},
                {"Existential": ["CONTRACTUAL"]}):
        out = STAGES["CONSTRAINTS"](cin(relax=bad))
        assert out["integrity"]["kind"] == "PROFILE_CONSTRAINT" and out["integrity"]["field"] == "relaxable_classes_by_regime", (bad, out)


# ------------------------------------------------------------------ P3E6-04: Framing request fields read strictly
REQ = {"purpose": "FRAMING_EVIDENCE_ONLY", "request_id": "FR-1", "snapshot_id": "s1", "unit": "i", "policy": "P_bus",
       "feasible_set_id": "VS-1", "preliminary_domain": {"id": "housing", "function": "f", "predicate": "p", "revision": 1},
       "lineage": {"G": "g1", "Graph": "gr1", "Pi": "pi1", "Constraints": "c1"}, "conditioning": "weekday", "model": "M1",
       "L_P": 30, "evidence_method": "simulation"}

def test_framing_empty_request_id_is_missing_field_not_lock():
    out = STAGES["FRAMING"](dict(fr(), framing_requests=[dict(REQ, request_id="")]))  # ChatGPT's reproduction
    assert out["integrity"]["kind"] == "FRAMING_REQUEST_FIELDS_MISSING" and out["integrity"]["field"] == "framing_requests[].request_id"
    assert STAGES["FRAMING"](dict(fr(), framing_requests=[REQ]))["route"] == "LOCK"

def test_framing_malformed_request_values_are_invalid():
    for k, v in (("purpose", "ORDINARY"), ("L_P", "thirty"), ("request_id", 7)):
        out = STAGES["FRAMING"](dict(fr(), framing_requests=[dict(REQ, **{k: v})]))
        assert out["integrity"]["kind"] == "INVALID_FIELD_VALUE" and out["integrity"]["field"] == f"framing_requests[].{k}", k
    out = STAGES["FRAMING"](dict(fr(), framing_requests=[dict(REQ, lineage={"G": "g1"})]))   # lineage lacks its owner keys
    assert out["integrity"]["kind"] == "MISSING_REQUIRED_INPUT" and out["integrity"]["field"] == "framing_requests[].lineage.Graph"


# ------------------------------------------------------------------ P3E6-05: owner kinds take precedence
def test_identity_absence_is_identity_incomplete_even_where_read_early():
    out = run_guarded(projection, proj({"P": {"w0|none": rawb()}}, graph_revision=None))
    assert out["integrity"]["kind"] == "IDENTITY_INCOMPLETE" and out["integrity"]["missing"] == ["graph_revision"]
    x = proj({"P": {"w0|none": rawb()}}); del x["snapshot_id"]             # snapshot_id is also read before K_proj
    assert run_guarded(projection, x)["integrity"]["kind"] == "IDENTITY_INCOMPLETE"
    for k, v in (("graph_revision", 5), ("model_identity", 7)):         # present but malformed: the owner's IDENTITY_CONFLICT
        out = run_guarded(projection, proj({"P": {"w0|none": rawb()}}, **{k: v}))
        assert out["integrity"]["kind"] == "IDENTITY_CONFLICT" and out["integrity"]["components"] == [k]
    out = run_guarded(projection, proj({"P": {"w0|none": rawb()}}, parameter_identity={}))   # empty is absent
    assert out["integrity"]["kind"] == "IDENTITY_INCOMPLETE" and out["integrity"]["missing"] == ["parameter_identity"]
    x = proj({"P": {"w0|none": rawb()}}); x["protocol"]["generation"] = []
    assert run_guarded(projection, x)["integrity"]["kind"] == "IDENTITY_INCOMPLETE"
    x = proj({"P": {"w0|none": rawb()}}); x["protocol"]["generation"] = {"P": {}}               # P's generation empty
    assert run_guarded(projection, x)["integrity"]["missing"] == ["protocol.generation.P"]
    x["protocol"]["generation"] = {"P": {"w1": ["none"]}}                                       # condition w0 not generated
    assert run_guarded(projection, x)["integrity"]["missing"] == ["protocol.generation.P.w0"]

def test_operator_specific_kinds_are_not_masked():
    g = STAGES["G"](gin(h={"food": {"status": "WEIRD", "rev_ok": True, "snapshot_ok": True, "unresolved_branch_could_cross_earlier": False}}))
    assert g["integrity"]["kind"] == "UNDEFINED_ENVELOPE_STATUS"
    X = scand("X", {"f": ["EXACT", 5]}, 1, cls="GOOD_ENOUGH")
    assert run_guarded(S.sigma, sin([X], ["f"]))["integrity"]["kind"] == "CANDIDATE_MISSING_FROM_ADEQUACY_PARTITION"
    gr = STAGES["GRAPH"]({"regime": "Survival", "transformations": [{"transformation_id": "T1", "attemptability": "ATTEMPTABLE", "class": ""}],
                          "family_evidence": []})
    assert gr["integrity"]["kind"] == "UNDEFINED_TRANSFORMATION_CLASS"


# ------------------------------------------------------------------ P3E6-06: typed origin versus harness field
def test_harness_rebuild_from_must_agree_with_typed_origin():
    x = fr(graph_omission_revealed=True)
    out = harness("FRAMING", x, rebuild_from="H", rebuild_inputs=fr())      # ChatGPT's reproduction: Framing types GRAPH
    assert out["integrity"]["kind"] == "CONTRADICTORY_RECORDS" and out["integrity"]["typed_origin"] == "GRAPH"
    out = harness("FRAMING", x, rebuild_from="GRAPH", rebuild_inputs=fr())
    assert out["rebuild_from"] == "GRAPH" and out["route"] == "CONTINUE"
    out = harness("FRAMING", x, rebuild_inputs=fr())                        # no harness field: the typed origin is used
    assert out["rebuild_from"] == "GRAPH"


# ------------------------------------------------------------------ same class: structured grammars
def test_structured_values_checked_to_arity_and_keys():
    out = run_guarded(projection, proj({"P": {"w0|none": rawb()}}, kappa={"K1": ["AB"]}))
    assert out["integrity"]["kind"] == "IDENTITY_CONFLICT" and out["integrity"]["components"] == ["protocol.kappa"]
    b = rawb(continuation={"route_i": "SUPPORTED", "route_ii": {"viable_for": 5}, "from": "L_P"})
    out = STAGES["PROJECTION"](proj({"P": {"w0|none": b}}))                 # the schema entry check: route (ii) needs 'after'
    assert out["integrity"]["kind"] == "MISSING_REQUIRED_INPUT" and out["integrity"]["field"] == "raw.P.w0|none.continuation.route_ii.after"
    x = proj({"P": {"w0|none": rawb()}}); x["protocol"]["seeds"] = "abc"
    assert run_guarded(projection, x)["integrity"]["kind"] == "IDENTITY_CONFLICT"
    out = STAGES["PI"](pin(R_basis=["UNATTRIBUTED_ACUTE_THREATS"]))
    assert out["integrity"]["kind"] == "INVALID_FIELD_VALUE" and out["integrity"]["field"] == "R_basis"


def test_harness_stage_name_is_a_registered_stage():
    from pvpp_runtime.core.stages import STAGES as ST
    from pvpp_runtime.core.input_types import HARNESSABLE
    assert set(HARNESSABLE) <= set(ST)
    out = ST["REBUILD_HARNESS"]({"stage": "HH", "inputs": {}, "rebuild_inputs": {}, "token_available": True})
    assert out["integrity"]["kind"] == "INVALID_FIELD_VALUE" and out["integrity"]["field"] == "stage"
