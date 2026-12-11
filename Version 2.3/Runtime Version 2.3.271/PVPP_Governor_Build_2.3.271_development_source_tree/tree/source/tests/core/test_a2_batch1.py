"""Regression tests for the model alignment with owner-amendment batch 1 (accepted 27 October 2026). Model-internal tests;
register amendment A2 carries the matching frozen vectors. Each test cites the owner rule it checks."""
import copy, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pvpp_runtime.core.common import run_guarded
from pvpp_runtime.core.stages import STAGES
from pvpp_runtime.core.adequacy import adequacy
from pvpp_runtime.core.r import r
from pvpp_runtime.core import sigma as S
from test_p3e1_fixes import adq, acand, scand, sin
from test_input_discipline import _g_out, rin, SCOPE, field
from test_p3e5 import fr

CAL = {f: "x" for f in ("event_definition", "method", "effective_sample", "metric", "held_out_basis", "error", "population_scope",
                        "drift_limits")}
PM = {"calibrated": True, "calibration_record": CAL, "structure": "PARTITION", "branch_probs": {"b0": 0.95, "b1": 0.05},
      "union_probs": {}, "universe": "REPRESENTED_FAMILY", "u_bound": None}


def tol(cls, value, d="food"): return {"domain": d, "class": cls, "value": value, "universe": "REPRESENTED_FAMILY"}


def rt(base="REVERSIBLE", rec="NONE", vocab=None, tols=(), possible=None, drop_class=False):
    """Branch b1 (mass 0.05) fails food at 12 (PRE_RECOVERY_VIABILITY); b0 (0.95) is satisfied."""
    c = acand(prob=copy.deepcopy(PM))
    b1 = copy.deepcopy(c["branches"]["b0"]); b1["omega"] = "w1"
    b1["dtraj"]["food"].update({"timeline": [[0, 12, "IN"], [12, 30, "OUT"]], "rec_capable_from": "NONE",
                                "breach_reversibility": base, "risk_event_class": rec})
    if possible is not None: b1["dtraj"]["food"]["risk_event_possible"] = possible
    if drop_class: del b1["dtraj"]["food"]["risk_event_class"]
    c["branches"]["b1"] = b1
    x = adq([c], risk_tolerance=list(tols))
    if vocab is not None: x["domains_meta"]["food"]["risk_event_classes"] = vocab
    return run_guarded(adequacy, x)


# ------------------------------------------------------------------ R-A1: risk-event classes (Adequacy §7.2 draft 3)
def test_none_uses_the_baseline_entry_only():
    out = rt(tols=[tol("REVERSIBLE", 0.1)])
    assert out["P"]["class"] == "RISK_TOLERANT_ADEQUATE" and out["P"]["rt_failed_items"] == []


def test_finer_identifier_binds_baseline_and_finer_entries_strictest_controls():
    out = rt(rec="flood", vocab=["flood"], tols=[tol("REVERSIBLE", 0.1), tol("flood", 0.01)])
    assert out["P"]["class"] == "INADEQUATE" and out["P"]["rt_failed_items"] == [3]          # 0.05 > 0.01: the finer entry binds
    out = rt(rec="flood", vocab=["flood"], tols=[tol("REVERSIBLE", 0.01), tol("flood", 0.1)])
    assert out["P"]["rt_failed_items"] == [3]                                                 # and the baseline binds too
    out = rt(rec="flood", vocab=["flood"], tols=[tol("REVERSIBLE", 0.1)])
    assert out["P"]["class"] == "RISK_TOLERANT_ADEQUATE"                                      # no finer entry: the baseline alone


def test_unresolved_needs_explicit_cover_for_every_possible_class():
    out = rt(rec="UNRESOLVED", vocab=["flood", "fire"], tols=[tol("REVERSIBLE", 0.1), tol("flood", 0.1)])
    assert out["P"]["rt_failed_items"] == [1]                                                 # fire is not covered
    out = rt(rec="UNRESOLVED", vocab=["flood", "fire"], possible=["flood"], tols=[tol("REVERSIBLE", 0.1), tol("flood", 0.1)])
    assert out["P"]["class"] == "RISK_TOLERANT_ADEQUATE"                                      # owner-narrowed possible set
    out = rt(rec="UNRESOLVED", vocab=["flood"], possible=["quake"], tols=[tol("REVERSIBLE", 0.1)])
    assert field(out) == ("ADEQUACY", "INVALID_FIELD_VALUE", "candidates[].branches.b1.dtraj.food.risk_event_possible")


def test_tolerance_class_is_baseline_or_declared_finer_class():
    out = rt(rec="flood", vocab=["flood"], tols=[tol("REVERSIBLE", 0.1), tol("fire", 0.1)])
    assert field(out) == ("ADEQUACY", "INVALID_FIELD_VALUE", "risk_tolerance[].class")
    out = rt(tols=[tol("UNRESOLVED", 0.1)])                                                   # not a baseline breach class
    assert field(out) == ("ADEQUACY", "INVALID_FIELD_VALUE", "risk_tolerance[].class")


def test_unresolved_baseline_is_matched_against_every_possible_class():
    """Restoration Adequacy §7.2 draft 4 (QA-03, owner batch 2; supersedes the A2R-06 SPEC_GAP expectation, V2.3.222): an
    UNRESOLVED baseline is matched against REVERSIBLE, IRREVERSIBLE and TERMINAL; each needs explicit cover, the IRREVERSIBLE and
    TERMINAL entries nonzero; a missing or zero entry fails item 1, and item 4 treats the event as possibly irreversible."""
    out = rt(base="UNRESOLVED", tols=[tol("REVERSIBLE", 0.2)])
    assert "__spec_gap__" not in out and {1, 4} <= set(out["P"]["rt_failed_items"])
    out = rt(base="UNRESOLVED", tols=[])                                                      # no entry: item 1 under any reading
    assert 1 in out["P"]["rt_failed_items"] and "__spec_gap__" not in out
    out = rt(base="UNRESOLVED", tols=[tol("REVERSIBLE", 0.2), tol("IRREVERSIBLE", 0.2), tol("TERMINAL", 0.2)])
    assert not {1, 4} & set(out["P"]["rt_failed_items"])                                      # every possible class covered


def test_irreversible_baseline_entry_is_mandatory():
    out = rt(base="IRREVERSIBLE", rec="flood", vocab=["flood"], tols=[tol("flood", 0.1)])
    assert out["P"]["rt_failed_items"] == [4]


def test_risk_event_class_values_are_closed_and_required():
    out = rt(rec="UNRESOLVED", tols=[tol("REVERSIBLE", 0.1)])                                 # no vocabulary: only NONE is valid
    assert field(out) == ("ADEQUACY", "INVALID_FIELD_VALUE", "candidates[].branches.b1.dtraj.food.risk_event_class")
    out = rt(rec="quake", vocab=["flood"], tols=[tol("REVERSIBLE", 0.1)])
    assert field(out) == ("ADEQUACY", "INVALID_FIELD_VALUE", "candidates[].branches.b1.dtraj.food.risk_event_class")
    out = rt(drop_class=True, tols=[tol("REVERSIBLE", 0.1)])
    assert field(out)[:2] == ("ADEQUACY", "MISSING_REQUIRED_INPUT") and field(out)[2].endswith("risk_event_class")
    out = rt(rec=None, tols=[tol("REVERSIBLE", 0.1)])                                         # null is not a value
    assert out["integrity"]["kind"] in ("INVALID_FIELD_VALUE", "MISSING_REQUIRED_INPUT")


# ------------------------------------------------------------------ Adequacy §§5.4, 6.4, 9 draft 3 (OB1-03, OB1-12, OB1-13)
def test_hazard_never_unfails_a_failed_corridor():
    c = acand(dt={"timeline": [[0, 12, "IN"], [12, 30, "OUT"]], "rec_capable_from": "NONE", "breach_reversibility": "REVERSIBLE"})
    c["coverage"]["food"]["hazards"] = [{"id": "hz1", "domains": ["food"]}]
    out = adequacy(adq([c]))
    assert out["P"]["class"] == "INADEQUATE" and out["P"]["domain_status"]["b0"]["food"] == "FAILED"
    c = acand(); c["coverage"]["food"]["hazards"] = [{"id": "hz1", "domains": ["food"]}]
    assert adequacy(adq([c]))["P"]["domain_status"]["b0"]["food"] == "UNRESOLVED"            # a hazard withdraws a success


def test_corridor_carried_only_by_an_untested_substitute_is_unresolved():
    c = acand(dt={"via_substitute": "S1"})
    out = adequacy(adq([c], frame={"food": {"untested": ["S1"]}}))
    assert out["P"]["class"] == "UNRESOLVED" and out["P"]["domain_status"]["b0"]["food"] == "UNRESOLVED"


def test_substrate_wording_for_non_adequate_classes():
    c = acand(dt={"timeline": [[0, 12, "IN"], [12, 30, "OUT"]], "rec_capable_from": "NONE", "breach_reversibility": "REVERSIBLE"})
    c["flags"] = ["SUBSTRATE_QUALIFIED"]
    assert adequacy(adq([c]))["P"]["wording_substrate"] == "evaluated among the represented candidates"
    c = acand(); c["flags"] = ["SUBSTRATE_QUALIFIED"]
    assert adequacy(adq([c]))["P"]["wording_substrate"] == "adequate among the represented candidates"


# ------------------------------------------------------------------ Domain Framing §11 draft 5 (OB1-07, OB1-08, OB1-R1, OB1-R2)
def _sub(i, reply, ok=True):
    return {"id": i, "domain": "housing", "reply": reply, "threshold_preservation": ok, "reachability": ok, "sustainability": ok,
            "no_hidden_collapse": ok}


def test_framing_dispositions_by_combined_result():
    x = fr(); x["domains"][0]["preliminary_counted_substitutes"] = ["S-old"]
    x["substitutes"] = [_sub("S-new", "SUPPORTED_LOCAL"), _sub("S-old", "NOT_PRESERVING_LOCAL")]
    out = STAGES["FRAMING"](x)
    assert out["disposition"] == {"housing": "REFRAMED"} and out["frame"]["housing"]["removed_substitutes"] == ["S-old"]
    x = fr(); x["substitutes"] = [_sub("S-new", "SUPPORTED_LOCAL"), _sub("S-2", "FRAMING_EVIDENCE_UNRESOLVED")]
    out = STAGES["FRAMING"](x)
    assert out["disposition"] == {"housing": "EXPANDED"} and out["frame"]["housing"]["unresolved_substitutes"] == ["S-2"]


def test_framing_rebuild_starts_at_the_earliest_reader():
    out = STAGES["FRAMING"](fr(graph_omission_revealed=True))
    assert out["rebuild_from"] == "GRAPH" and out["rebuild_subtype"] == "ESTABLISHED_OMISSION"
    out = STAGES["FRAMING"](fr(substitute_class_change_material=True))
    assert out["rebuild_from"] == "GRAPH" and out["rebuild_subtype"] is None and out["rebuild_gap_topic"] == "FRAMING_REBUILD_SUBTYPE"
    for k in ("THRESHOLD_APPLICABILITY", "PREDICATE", "CARE_RELATION_APPLICABILITY", "OWNER", "FUNCTION", "RECOVERY_DEPENDENCY"):
        out = STAGES["FRAMING"](fr(owner_revision_needed=True, revision_kind=k))
        assert out["rebuild_from"] == "PHI" and out["rebuild_subtype"] == "STALE_REVISION", k


# ------------------------------------------------------------------ ℛ §7 item 2 draft 3 (OB1-10): level by level
def _deesc(delta):
    R = rin(); R["thresholds"]["delta_deesc"] = delta
    R["rpers"] = {"prior_regime": "Existential", "prior_h_G_ub": None, "scope": dict(SCOPE)}
    return run_guarded(r, {"G": _g_out(), "severity": {"food": "NONE"}, "R": R, "current_h_revision": 3})


def test_partial_deescalation_stops_at_the_lowest_supported_level():
    out = _deesc(5)                                       # h_cert 10: leaves Existential (> 2 + 5), not Survival (≤ 7 + 5)
    assert out["regime"] == "Survival" and out["de_escalation_partial"] is True and out["de_escalation_stopped_at"] == "Survival"
    assert "PARTIAL_DEESCALATION" in out["basis"]
    out = _deesc(9)                                       # cannot leave Existential
    assert out["regime"] == "Existential" and "HYSTERESIS_HOLD" in out["basis"] and out["de_escalation_supported"] is False
    out = _deesc(0)
    assert out["regime"] == "Stabilization" and out["de_escalation_supported"] is True


# ------------------------------------------------------------------ Π Completeness §§4, 9 draft 6 (OB1-11)
def test_undecided_stop_binding_is_an_established_omission_attributed_to_pi():
    x = {"regime": "Survival", "G_empty": False, "substrate": "CLEAN", "contamination_removed_families": [],
         "families": [{"family_id": "F-cont", "family": "Continuation", "kind": None, "attemptability": "ATTEMPTABLE", "in_substrate": True,
                       "known_gap_graph": False, "material": "TRUE", "materiality_items": [3], "violates": None}],
         "candidates": [{"id": "p1", "family": "Continuation", "family_id": "F-cont", "hold_exit_field": "PRESENT", "stop_binding": "UNDECIDED"}],
         "continuation_spans": True}
    out = STAGES["PI_COMPLETENESS"](x)
    assert "__spec_gap__" not in out
    assert out["outcome"] == "ESTABLISHED_OMISSION" and out["attribution"] == "PI" and out["requirement"] == "STOP_BINDING"
    assert out["omitted_established"] == ["F-cont"] and out["route"] == "REBUILD_PI"


# ------------------------------------------------------------------ Σ §4 draft 4: an empty valid set reaching Σ is an escaped defect
def test_sigma_empty_candidate_list_is_escaped_upstream_defect():
    out = run_guarded(S.sigma, sin([], ["f"]))
    assert out["integrity"]["kind"] == "EMPTY_VALID_SET" and out["integrity"]["subtype"] == "CORRUPT"
