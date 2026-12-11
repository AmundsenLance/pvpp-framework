"""Regression tests for ChatGPT review P3E5 (and the combined review of the P3E4 and P3E4b responses). Model-internal
tests; register amendment A2 carries the matching frozen hostile vectors."""
import copy, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pvpp_runtime.core.common import run_guarded, seg_match
from pvpp_runtime.core.stages import STAGES
from pvpp_runtime.core.projection import projection
from pvpp_runtime.core.adequacy import adequacy
from pvpp_runtime.core import sigma as S
from test_p3e1_fixes import proj, rawb, adq, acand, scand, sin, IN30
from test_input_discipline import hin, hdom, gin, field


def fr(**ev):
    e = {"owner_revision_needed": False, "graph_omission_revealed": False, "substitute_class_change_material": False, "revision_kind": None}
    e.update(ev)
    return {"snapshot_ok": True, "framing_requests": [], "upstream_evidence": e, "token_available": True,
            "domains": [{"id": "housing", "mechanism_nonsubstitutable": False, "preliminary_counted_substitutes": []}], "substitutes": []}

def harness(stage, inputs, **kw):
    x = {"stage": stage, "inputs": inputs, "rebuild_inputs": inputs, "token_available": True}; x.update(kw)
    return STAGES["REBUILD_HARNESS"](x)


# ------------------------------------------------------------------ P3E5-01: pair outer fields; rebuild_from conditional
def test_pair_outer_with_and_without_omissions_are_attributed_integrity():
    assert field(STAGES["G_PAIR"]({"with": gin()})) == ("G", "MISSING_REQUIRED_INPUT", "without")   # the unit: STAGE_FIELD_SCHEMA v1.3 section consumer (epoch 4)
    assert field(STAGES["R_PAIR"]({"without": {}})) == ("R", "MISSING_REQUIRED_INPUT", "with")

def test_rebuild_from_not_read_on_a_clean_first_pass():
    out = harness("H", hin())                                             # no rebuild_from stated; no rebuild needed
    assert out["route"] == "CONTINUE" and "integrity" not in out

def test_rebuild_from_required_once_a_rebuild_is_requested():
    out = harness("H", hin(domains=[hdom(rev=2)]))
    assert field(out) == ("REBUILD_HARNESS", "MISSING_REQUIRED_INPUT", "rebuild_from")


# ------------------------------------------------------------------ P3E5-04: a terminal Framing route is never continuation
def test_framing_without_token_known_subtype_propagates_terminal():
    x = fr(graph_omission_revealed=True); x["token_available"] = False
    out = harness("FRAMING", x)
    assert out["first_pass"]["route"] == "NO_SELECTION_INVALID_INPUT"
    assert out["route"] == "NO_SELECTION_INVALID_INPUT" and out["subtype"] == "ESTABLISHED_OMISSION" and out["rebuilds_used"] == 0
    assert "final" not in out

def test_framing_without_token_open_subtype_propagates_terminal_with_gap():
    x = fr(substitute_class_change_material=True); x["token_available"] = False
    out = harness("FRAMING", x)
    assert out["route"] == "NO_SELECTION_INVALID_INPUT" and out["subtype"] is None
    assert "FRAMING_REBUILD_SUBTYPE" in out["__spec_gap__"] and out["rebuilds_used"] == 0

def test_finding_only_stage_output_is_never_continue(monkeypatch):
    """The harness mechanism (P3E5-04). Batch 1 closed every Σ specification topic, so a stand-in stage supplies the
    finding-only output; the harness must propagate it, never route it as CONTINUE."""
    import pvpp_runtime.core.stages as ST
    monkeypatch.setitem(ST.STAGES, "SIGMA", lambda x: {"__spec_gap__": ["STAND_IN_TOPIC"]})
    X = scand("X", {"f": ["EXACT", 5]}, 1); Y = scand("Y", {"f": ["EXACT", 4]}, 2)
    out = harness("SIGMA", sin([X, Y], ["f"]))
    assert "route" not in out and out["__spec_gap__"] == ["STAND_IN_TOPIC"] and out["rebuilds_used"] == 0

def test_projection_whole_domain_record_absent_is_integrity():
    x = proj({"P": {"w0|none": rawb(dtraj={"food": dict(IN30, timeline=[[0, 10, "IN"], [10, 30, "OUT"]], via_substitute=None)})}},
             domains_meta={})
    assert field(run_guarded(projection, x)) == ("PROJECTION", "MISSING_REQUIRED_INPUT", "domains_meta.food")

def test_projection_optional_children_absent_or_null_give_unresolved():
    dt = dict(IN30, timeline=[[0, 10, "IN"], [10, 30, "OUT"]], via_substitute=None)
    for meta in ({"food": {}}, {"food": {"default_breach_reversibility": None, "irreversibility_invariant_in_scope": None}},
                 {"food": {"default_breach_reversibility": "IRREVERSIBLE", "irreversibility_invariant_in_scope": False}}):
        out = projection(proj({"P": {"w0|none": rawb(dtraj={"food": dt})}}, domains_meta=meta))
        assert out["Q"]["P"]["branches"]["w0|none"]["breach_reversibility"]["food"] == "UNRESOLVED"
    out = projection(proj({"P": {"w0|none": rawb(dtraj={"food": dt})}},
                          domains_meta={"food": {"default_breach_reversibility": "IRREVERSIBLE", "irreversibility_invariant_in_scope": True}}))
    assert out["Q"]["P"]["branches"]["w0|none"]["breach_reversibility"]["food"] == "IRREVERSIBLE"


# ------------------------------------------------------------------ P3E5-05 and same class: owner vocabularies checked on read
def test_undefined_breach_reversibility_is_integrity_not_satisfied():
    """ChatGPT's reproduction: breached at snapshot, returns to the corridor, reversibility 'TYPO' was SATISFIED/ROBUST."""
    c = acand(dt={"timeline": [[0, 2, "OUT"], [2, 30, "IN"]], "breach_reversibility": "TYPO"})
    x = adq([c], domains_meta={"food": {"breached_at_snapshot": True, "admissible_recovery_by": 5}})
    out = run_guarded(adequacy, x)
    assert field(out) == ("ADEQUACY", "INVALID_FIELD_VALUE", "candidates[].branches.b0.dtraj.food.breach_reversibility")
    c["branches"]["b0"]["dtraj"]["food"]["breach_reversibility"] = "UNRESOLVED"          # the epistemic state is accepted
    assert "integrity" not in run_guarded(adequacy, x)

def test_undefined_tokens_at_each_operator_are_integrity():
    """Checked when the operator reads the field (a field the operator never reads is the A2 schema validator's job)."""
    cases = [
        (STAGES["REBUILD_HARNESS"], {"stage": "H", "inputs": hin(domains=[hdom(rev=2)]), "rebuild_inputs": hin(), "rebuild_from": "H",
                                     "token_available": "false"}, "token_available"),
        (STAGES["H"], hin(domains=[hdom(branches=[dict(hdom()["branches"][0], model="LINEARX")])]), "domains[].branches[].model"),
        (STAGES["G"], gin(domains=[{"id": "food", "owner": "i", "route": "OWNN"}]), "domains[].route"),
        (STAGES["FRAMING"], dict(fr(graph_omission_revealed=True), token_available=1), "token_available"),
    ]
    for fn, x, f in cases:
        out = fn(x)
        assert out["integrity"]["kind"] == "INVALID_FIELD_VALUE" and out["integrity"]["field"] == f, (f, out)

def test_framing_owner_revision_kind_required_and_recovery_dependency_starts_at_phi():
    out = STAGES["FRAMING"](fr(owner_revision_needed=True))
    assert field(out) == ("FRAMING", "MISSING_REQUIRED_INPUT", "upstream_evidence.revision_kind")
    out = STAGES["FRAMING"](fr(owner_revision_needed=True, revision_kind="RECOVERY_DEPENDENCY"))
    assert out["rebuild_from"] == "PHI" and out["route"] == "REBUILD"      # Framing §11 draft 5 (OB1-R1): earliest reader is Φ/H

def test_sigma_horizon_with_undefined_tag_is_integrity_not_unresolved():
    X = scand("X", {"f": ["EXCT", 5]}, 1); Y = scand("Y", {"f": ["EXACT", 4]}, 2)
    out = run_guarded(S.sigma, sin([X, Y], ["f"]))
    assert out["integrity"]["kind"] == "INVALID_FIELD_VALUE" and ".T" in out["integrity"]["field"]


# ------------------------------------------------------------------ null versus {} (P3E5-03 and same class)
def test_adequacy_empty_probability_model_is_not_absent():
    c = acand(dt={"timeline": [[0, 10, "IN"], [10, 30, "OUT"]]}, prob={})
    b1 = copy.deepcopy(c["branches"]["b0"]); b1["dtraj"]["food"]["timeline"] = [[0, 30, "IN"]]; c["branches"]["b1"] = b1
    out = run_guarded(adequacy, adq([c]))
    assert out["integrity"]["kind"] == "MISSING_REQUIRED_INPUT"          # {} is a malformed model record, not "no model"
    c["prob_model"] = None
    assert adequacy(adq([c]))["P"]["rt_failed_items"] == [1, 2, 4]   # untyped baseline: possibly irreversible (QA-03, V2.3.222)

def test_adequacy_empty_continuation_record_is_not_absent():
    c = acand(); c["branches"]["b0"]["continuation"] = {}
    assert field(run_guarded(adequacy, adq([c])))[:2] == ("ADEQUACY", "MISSING_REQUIRED_INPUT")

def test_sigma_declared_empty_override_record_is_read_in_full():
    X = scand("X", {"f": ["EXACT", 5]}, 2); Y = scand("Y", {"f": ["EXACT", 4]}, 1)
    out = run_guarded(S.sigma, sin([X, Y], ["f"], override_coefficients={}))
    assert out["integrity"]["kind"] == "MISSING_REQUIRED_INPUT"          # {} declares an override with no coefficients: malformed

def test_duplicate_risk_tolerance_entry_is_contradictory():
    rt = [{"domain": "food", "class": "REVERSIBLE", "value": 0.1, "universe": "ACTUAL_OUTCOMES"},
          {"domain": "food", "class": "REVERSIBLE", "value": 0.5, "universe": "ACTUAL_OUTCOMES"}]
    c = acand(dt={"timeline": [[0, 10, "IN"], [10, 30, "OUT"]]})
    out = run_guarded(adequacy, adq([c], risk_tolerance=rt))
    assert out["integrity"]["kind"] == "CONTRADICTORY_RECORDS"


# ------------------------------------------------------------------ pattern matching is segment-wise
def test_owner_optional_wildcard_matches_exactly_one_segment():
    assert seg_match("raw.*.*.breach_reversibility.*", "raw.P.w0|none.breach_reversibility.food")
    assert not seg_match("raw.*.*.breach_reversibility.*", "raw.P.w0|none.extra.breach_reversibility.food")
    assert not seg_match("gb.planning_floor.*", "gb.planning_floor.Survival.x")


# ------------------------------------------------------------------ coverage of the value checks (empirical, stated as such)
# test_every_token_read_is_typed: Phase 3 development audit over the stated-defaults diagnostic; kept in the framework repository.

# ------------------------------------------------------------------ P3E5-07: tokens versioned at the A2 change point
def test_produced_tokens_are_versioned():
    """Every integrity kind and finding topic written as a literal in the model source is in the frozen vocabulary or in
    the A2-versioned set, so an A2 register asserting it passes the vocabulary check. The model source is pvpp_runtime/core
    (V2.3.225: the V2.3.224 test globbed tests/pvpp/*.py, which does not exist, and so checked nothing)."""
    import ast, glob, pvpp_runtime.core.types as T
    kinds, topics = set(), set()
    files = glob.glob(os.path.join(os.path.dirname(os.path.abspath(T.__file__)), "*.py"))
    assert len(files) >= 19, files                                     # the check must read the model source
    for f in files:
        for n in ast.walk(ast.parse(open(f).read())):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
                if n.func.id == "IntegrityFailure" and len(n.args) >= 3 and isinstance(n.args[2], ast.Constant): kinds.add(n.args[2].value)
                if n.func.id in ("SpecGap", "SpecDefect") and n.args and isinstance(n.args[0], ast.Constant): topics.add(n.args[0].value)
                topics |= {k.value.value for k in n.keywords if k.arg == "gap_topic" and isinstance(k.value, ast.Constant)}
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value == "FRAMING_REBUILD_SUBTYPE": topics.add(n.value)
    assert len(kinds) >= 30 and topics, (len(kinds), topics)          # not vacuous
    frozen_k = T.LABELS["integrity_kind"] | {s.value for s in T.InvalidSubtype}
    assert kinds <= frozen_k | T.A2_INTEGRITY_KINDS, sorted(kinds - frozen_k - T.A2_INTEGRITY_KINDS)
    assert topics <= T.SPEC_TOPICS | T.CANDIDATE_SPEC_TOPICS, sorted(topics - T.SPEC_TOPICS - T.CANDIDATE_SPEC_TOPICS)
    assert not (T.A2_INTEGRITY_KINDS & T.RETIRED) and not (T.CANDIDATE_SPEC_TOPICS & T.SPEC_TOPICS)


# ------------------------------------------------------------------ G: referenced dependency record about another domain
def test_dependency_reference_to_a_record_about_another_domain_is_contradictory():
    dep = {"id": "RD-1", "dependent": "food", "supporting": "transport", "kind": "RECOVERY_NECESSARY", "evidence_status": "EVIDENCED"}
    doms = [{"id": "food", "owner": "i", "route": "OWN"}, {"id": "credit", "owner": "bank", "route": "DEPENDENCY_TO_OWN_DOMAIN", "dependency_id": "RD-1"}]
    out = STAGES["G"](gin(domains=doms, dependencies=[dep]))
    assert out["integrity"]["kind"] == "CONTRADICTORY_RECORDS" and out["integrity"]["domain"] == "credit"
    dep2 = dict(dep, supporting="credit", evidence_status="UNRESOLVED")            # consistent but unevidenced: no route, no integrity
    from pvpp_runtime.core.g import eligibility
    from pvpp_runtime.core.common import strict
    elig, *_ = eligibility(strict(gin(domains=doms, dependencies=[dep2]), "G"))
    assert elig == ["food"]
