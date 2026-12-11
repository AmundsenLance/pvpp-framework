"""Input discipline (P3E2-11, P3E2-16, P3E3-04 to -10): an operator never supplies a missing input. Each test removes one
field that an operator consumes and checks the integrity failure and its owning stage; the last tests check that the source
contains no unreviewed default."""
import ast, copy, glob, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pvpp_runtime.core.common import run_guarded, OWNER_OPTIONAL
from pvpp_runtime.core.h import h, to_g_envelopes
from pvpp_runtime.core.g import g
from pvpp_runtime.core.r import r
from pvpp_runtime.core.phi import phi
from pvpp_runtime.core.construction import pi_completeness
from pvpp_runtime.core.adequacy import adequacy
from pvpp_runtime.core import sigma as S
from pvpp_runtime.core.stages import STAGES
from test_p3e1_fixes import adq, acand, scand, sin, proj, rawb
from pvpp_runtime.core.projection import projection

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def hdom(**kw):
    d = {"id": "food", "owner": "i", "route": "OWN", "threshold": 0, "rev": 1, "snapshot_rev": 1, "threshold_rev": 1,
         "snapshot_threshold_rev": 1, "units_consistent": True, "source": "PERCEIVED",
         "branches": [{"id": "b0", "reserve": 10, "rate": -1, "model": "LINEAR", "evidence": "OK", "solver_crossing": None,
                       "solver_valid": True, "unbounded_justified_until": None, "window_supports_crossing": True}]}
    d.update(kw); return d

def hin(**kw):
    x = {"window": 30, "revision": 3, "domains": [hdom()]}; x.update(kw); return x

def gin(**kw):
    x = {"window": 30, "domains": [{"id": "food", "owner": "i", "route": "OWN"}], "h": {}, "severity": {"food": "NONE"},
         "interruptions": [], "dependencies": [], "gb_excluded_care_relations": [], "unit_id": "i",
         "agent_defined_thresholds": {}, "h_revision": 3}
    x.update(kw); return x

SCOPE = {"domains": ["food"], "thresholds": "TH-1", "model": "M-1"}

def rin(**kw):
    t = {"tau_H_X": 2, "tau_H_S": 7, "tau_H_Stab": 30, "tau_m_S": 3, "tau_m_Stab": 2, "tau_Hmult_S": 7, "tau_Hmult_Stab": 30,
         "delta_esc": 0, "delta_deesc": 0, "revision": 1}
    x = {"chi": 0, "breach_reversibility": {}, "thresholds": t,
         "rpers": {"prior_regime": None, "prior_h_G_ub": None, "scope": None},
         "scope": dict(SCOPE), "profile_rev_ok": True, "g_snapshot_ok": True}
    x.update(kw); return x


def field(out): return out["integrity"]["stage"], out["integrity"]["kind"], out["integrity"].get("field")


# ------------------------------------------------------------------ H (P3E3-09)
def test_h_threshold_required():
    d = hdom(); del d["threshold"]
    assert field(run_guarded(h, hin(domains=[d])))[:2] == ("H", "MISSING_REQUIRED_INPUT")

def test_h_provenance_fields_required():
    for f in ("rev", "snapshot_rev", "threshold_rev", "snapshot_threshold_rev", "units_consistent", "source", "owner", "route"):
        d = hdom(); del d[f]
        out = run_guarded(h, hin(domains=[d]))
        assert field(out)[:2] == ("H", "MISSING_REQUIRED_INPUT") and field(out)[2].endswith(f), f

def test_h_solver_validity_required_for_solver_model():
    d = hdom(); d["branches"][0].update(model="SOLVER", solver_crossing=5); del d["branches"][0]["solver_valid"]
    assert field(run_guarded(h, hin(domains=[d])))[0] == "H"

def test_h_to_g_provenance_derived_not_written():
    out = h(hin())
    env = to_g_envelopes(out)["food"]
    assert env["rev_ok"] is True and env["snapshot_ok"] is True       # derived from rev == snapshot_rev and PERCEIVED source
    out2 = copy.deepcopy(out); out2["domains"]["food"]["snapshot_rev"] = 2
    assert to_g_envelopes(out2)["food"]["rev_ok"] is False

def test_chain_fixture_never_overrides_upstream():
    g_in = gin(h={"food": {"status": "RIGHT_CENSORED", "ub": None, "bound": 99, "covers_until": None,
                           "unresolved_branch_could_cross_earlier": False, "rev_ok": True, "snapshot_ok": True}})
    del g_in["h_revision"]
    out = STAGES["H_G"]({"H": hin(), "G": g_in})
    assert out["integrity"]["kind"] == "CONTRADICTORY_RECORDS" and out["integrity"]["field"] == "h.food"   # restates H's output


# ------------------------------------------------------------------ G and ℛ (P3E3-05; ℛ currency check)
def gin_chain(**kw):
    """G's section in an H_G or H_G_R chain: h for H's domains and h_revision are H's outputs (CHAIN), never restated."""
    x = gin(**kw); del x["h_revision"]; return x

def _g_out():
    return STAGES["_raw_H_G"]({"H": hin(), "G": gin_chain()})["G"]

def test_g_carries_h_revision_and_r_detects_superseded():
    gout = _g_out()
    assert gout["h_revision"] == 3
    out = run_guarded(r, {"G": gout, "severity": {"food": "NONE"}, "R": rin(), "current_h_revision": 4})
    assert out["integrity"]["kind"] == "G_BUILT_ON_SUPERSEDED_H"

def test_r_chi_and_hysteresis_margin_required():
    gout = _g_out()
    R = rin(); del R["chi"]
    assert field(run_guarded(r, {"G": gout, "severity": {"food": "NONE"}, "R": R, "current_h_revision": 3}))[:2] == ("R", "MISSING_REQUIRED_INPUT")
    R = rin(); del R["thresholds"]["delta_deesc"]
    R["rpers"] = {"prior_regime": "Survival", "prior_h_G_ub": 5, "prior_h_G_cert": 5, "scope": dict(SCOPE)}
    out = run_guarded(r, {"G": gout, "severity": {"food": "NONE"}, "R": R, "current_h_revision": 3})
    assert field(out)[0] == "R"

def test_r_interruption_qualification_required():
    gout = _g_out(); gout["interruptions"] = [{"id": "I1", "names": []}]
    out = run_guarded(r, {"G": gout, "severity": {"food": "NONE"}, "R": rin(chi=1), "current_h_revision": 3})
    assert field(out) == ("R", "MISSING_REQUIRED_INPUT", "G.interruptions[].qualified")


# ------------------------------------------------------------------ Φ
def test_phi_profile_must_be_stated_even_when_null():
    out = run_guarded(phi, {"domains": [{"id": "food", "phi": 1, "evidence": "OK"}]})
    assert field(out) == ("PHI", "MISSING_REQUIRED_INPUT", "domains[].profile")


# ------------------------------------------------------------------ Π Completeness (P3E3-08)
def test_pi_completeness_substrate_required():
    out = run_guarded(pi_completeness, {"regime": "Survival", "G_empty": False, "contamination_removed_families": [],
                                        "families": [], "candidates": [], "continuation_spans": []})
    assert field(out) == ("PI_COMPLETENESS", "MISSING_REQUIRED_INPUT", "substrate")


# ------------------------------------------------------------------ Adequacy (P3E3-07)
def test_risk_tolerance_universe_required():
    dt = {"timeline": [[0, 12, "IN"], [12, 30, "OUT"]], "rec_capable_from": "NONE", "breach_reversibility": "REVERSIBLE",
          "risk_event_class": "NONE"}
    from test_p3e1_fixes import IN30
    c = acand(prob={"calibrated": True, "calibration_record": {f: "x" for f in ("event_definition", "method", "effective_sample", "metric",
                    "held_out_basis", "error", "population_scope", "drift_limits")}, "structure": "PARTITION",
                    "branch_probs": {"b0": 0.95, "b1": 0.05}, "union_probs": {}, "universe": "REPRESENTED_FAMILY", "u_bound": None})
    b1 = copy.deepcopy(c["branches"]["b0"]); b1["omega"] = "w1"; b1["dtraj"]["food"].update(dt); c["branches"]["b1"] = b1
    out = run_guarded(adequacy, adq([c], risk_tolerance=[{"domain": "food", "class": "REVERSIBLE", "value": 0.1}]))
    assert field(out) == ("ADEQUACY", "MISSING_REQUIRED_INPUT", "risk_tolerance[].universe")

def test_adequacy_domain_metadata_required():
    out = run_guarded(adequacy, adq([acand()], domains_meta={}))
    assert field(out) == ("ADEQUACY", "MISSING_REQUIRED_INPUT", "domains_meta.food")


# ------------------------------------------------------------------ Σ (P3E3-06, P3E3-10)
def test_violating_candidate_permission_never_assumed():
    V = scand("V", {"f": ["EXACT", 5]}, 1, violates="lease"); del V["violation_regime_permitted"]
    C = scand("C", {"f": ["EXACT", 4]}, 2)
    out = run_guarded(S.sigma, sin([V, C], ["f"]))
    assert field(out)[:2] == ("SIGMA", "MISSING_REQUIRED_INPUT")
    V["violation_regime_permitted"] = False                         # not in Π_valid(t): contradictory input (ChatGPT P3E6 condition A)
    assert run_guarded(S.sigma, sin([V, C], ["f"]))["integrity"]["kind"] == "CONTRADICTORY_RECORDS"

def test_critical_record_timing_must_be_stated():
    crit = {"x": {"status": "FINAL", "classification": "CRITICAL"}}
    ov = {"alpha": {"D": 0.5}, "structure_class": {"f": "D"}}
    out = run_guarded(S.sigma, sin([scand("X", {"f": ["EXACT", 5]}, 2), scand("Y", {"f": ["EXACT", 4]}, 1)], ["f"],
                                   override_coefficients=ov, crit_records=crit))
    assert field(out) == ("SIGMA", "MISSING_REQUIRED_INPUT", "crit_records.x.computed_before_lock")

def test_sigma_step5_domain_record_required_child_optional():
    """P3E4b: whole Domain_t record absent is integrity; absent or null margin_order_ref is non-ordering (owner-optional)."""
    X = scand("X", {"f": ["EXACT", 5], "s": ["EXACT", 5]}, 1); Y = scand("Y", {"f": ["EXACT", 5], "s": ["EXACT", 5]}, 2)
    out = run_guarded(S.sigma, sin([X, Y], ["f"], eligible=["f", "s"], domains_meta={}))
    assert field(out) == ("SIGMA", "MISSING_REQUIRED_INPUT", "domains_meta.s")
    a = S.sigma(sin([X, Y], ["f"], eligible=["f", "s"], domains_meta={"s": {}}))
    b = S.sigma(sin([X, Y], ["f"], eligible=["f", "s"], domains_meta={"s": {"margin_order_ref": None}}))
    assert "integrity" not in a and a["selected"] == b["selected"] == "X"

def test_sigma_snapshot_binding_required():
    X = scand("X", {"f": ["CENSORED"]}, 1, cls="ROBUSTLY_ADEQUATE"); del X["snapshot_id"]
    assert field(run_guarded(S.sigma, sin([X], ["f"])))[:2] == ("SIGMA", "MISSING_REQUIRED_INPUT")


# ------------------------------------------------------------------ Projection
def test_projection_required_raw_fields():
    for f in ("cap", "reach", "continuation"):
        b = rawb(); del b[f]
        out = run_guarded(projection, proj({"P": {"w0|none": b}}))
        assert field(out)[:2] == ("PROJECTION", "MISSING_REQUIRED_INPUT"), f


def test_compression_fields_are_conditional_and_hazard_exclusion_optional():
    """P3S-06: depends_on_compression_omission is required only for a candidate with a declared compression; an absent
    hazards_excluded means no hazard is excluded on evidence (conservative: every listed hazard stays relevant)."""
    from pvpp_runtime.core.stages import STAGES
    b = rawb(); del b["depends_on_compression_omission"]; del b["hazards_excluded"]
    out = STAGES["PROJECTION"](proj({"P": {"w0|none": b}}))
    assert "integrity" not in out, out.get("integrity")
    assert out["Q"]["P"]["branches"]["w0|none"]["depends_on_compression_omission"] is False
    assert out["Q"]["P"]["branches"]["w0|none"]["hazards_excluded"] == []
    x = proj({"P": {"w0|none": b}}); x["compressed"] = {"P": {"method": "coarse", "drop_branches": []}}
    out = STAGES["PROJECTION"](x)
    assert field(out) == ("PROJECTION", "MISSING_REQUIRED_INPUT", "raw.P.w0|none.depends_on_compression_omission")


def test_probability_model_is_optional():
    """P3S-06: Projection §4 makes the probability model optional; absent, the candidate's record is NOT_AVAILABLE."""
    from pvpp_runtime.core.stages import STAGES
    x = proj({"P": {"w0|none": rawb()}}); del x["probabilities"]
    out = STAGES["PROJECTION"](x)
    assert out["Q"]["P"]["probabilities"]["status"] == "NOT_AVAILABLE"


# ------------------------------------------------------------------ source audit: no unreviewed default (P3E4-02)
# The audit (tests/_audit.py) covers the whole semantic execution path — operators, chain glue and the rebuild harness
# (stages.py), the strict-record mechanism (common.py) and the record types (types.py) — and every default-producing idiom:
# .get, .setdefault, `or` with a literal, presence-test conditionals, signature defaults, dataclass field defaults,
# getattr with a default and dict.__getitem__ bypasses. Every site must be classified here.
LIST = "TYPED_LIST_NONEMPTY"   # truthiness of a field whose value check requires a list: exactly "the list is non-empty"
OO, INT, MECH, LABEL, RAISES, NULL, TYPE = ("OWNER_OPTIONAL", "INTERNAL", "MECHANISM", "OUTPUT_LABEL", "PRESENCE_TEST_RAISES",
                                            "EXPLICIT_NULL", "MODEL_TYPE")
REVIEWED = {
    ("adequacy.py", "branch", "OR_DEFAULT", "cond or 'CONTINUATION_REFUTED'"): (LABEL, "failure-condition label when no domain condition fired"),
    ("adequacy.py", "risk_tolerant", "GET", "tol.get((d, cls))"): (INT, "index built from the stated tolerance entries; no entry = not declared (§7.2 item 1 fails)"),
    ("common.py", "__getitem__", "DICT_BYPASS", "dict.__getitem__(self, key)"): (MECH, "StrictRecord read of a present key"),
    ("common.py", "_absent", "GET", "OWNER_OPTIONAL.get(self._stage, {})"): (MECH, "policy lookup; a stage with no entries has no optional fields"),
    ("common.py", "get", "DICT_BYPASS", "dict.__getitem__(self, key)"): (MECH, "StrictRecord read of a present key"),
    ("common.py", "get", "SIGNATURE_DEFAULT", "self, key, default=_MISSING"): (MECH, "sentinel; the default is returned only for an OWNER_OPTIONAL path"),
    ("common.py", "req", "DICT_BYPASS", "dict.__getitem__(rec, field)"): (MECH, "after the presence check"),
    ("common.py", "req", "GETATTR_DEFAULT", "getattr(rec, '_path', '')"): (MECH, "error-path text only"),
    ("common.py", "req_n", "DICT_BYPASS", "dict.__getitem__(rec, field)"): (MECH, "after the presence check"),
    ("common.py", "run_guarded", "GET", "e.data.get('extra_output')"): (INT, "exception payload built by the model"),
    ("common.py", "run_guarded", "OR_DEFAULT", "e.data.get('extra_output') or {}"): (INT, "exception payload built by the model"),
    ("construction.py", "constraints", "SETDEFAULT", "flags.setdefault(c['id'], [])"): (INT, "accumulator"),
    ("construction.py", "framing", "PRESENCE_DEFAULT", "rq['request_id'] if 'request_id' in rq else None"): (RAISES, "error-report text inside the raising branch"),
    ("construction.py", "pi_completeness", "OR_DEFAULT", "req or 'HOLD_EXIT_FIELD'"): (LABEL, "requirement label"),
    ("g.py", "_bound_enc", "GET", "{HStatus.EXACT_FINITE.value: 'ub', HStatus.RIGHT_CENSORED.value: 'bound', HStatus.UNBOUNDED_UNDER_STATED_ASSUMPTIONS.val"): (INT, "status-to-field table; other statuses carry no bound"),
    ("g.py", "add", "SETDEFAULT", "members.setdefault(d, set())"): (INT, "accumulator"),
    ("g.py", "g", "GET", "members.get(r.supporting_domain_ref, set())"): (INT, "membership map built by G"),
    ("g.py", "g", "GET", "routes.get(did)"): (INT, "route map built by eligibility(); an ineligible domain has none"),
    ("h.py", "_integrity", "GET", "d.get('requalification')"): (OO, "H domains[].requalification"),
    ("h.py", "to_g_envelopes", "GET", "e.get('bound')"): (INT, "H's own envelope record"),
    ("h.py", "to_g_envelopes", "GET", "e.get('covers_until')"): (INT, "H's own envelope record"),
    ("h.py", "to_g_envelopes", "GET", "e.get('ub')"): (INT, "H's own envelope record"),
    ("projection.py", "horizon", "GET", "gb['comp_limit'].get(regime.value)"): (OO, "PROJECTION gb.comp_limit.*"),
    ("projection.py", "horizon", "GET", "gb['planning_floor'].get(regime.value)"): (OO, "PROJECTION gb.planning_floor.*"),
    ("projection.py", "horizon", "PRESENCE_DEFAULT", "inp['planning_depth_by_regime'] if 'planning_depth_by_regime' in inp else None"): (RAISES, "None raises MISSING_REQUIRED_INPUT planning_depth_by_regime"),
    ("projection.py", "k_proj", "SIGNATURE_DEFAULT", "inp, c, L_P, L_comp, branch_set_id, shared=None"): (MECH, "RD-226-01 cache of the candidate-independent K_proj parts; omitted, computed from the same input (identical value)"),
    ("projection.py", "projection", "GET", "inp.get('matched_earlier_reach')"): (OO, "PROJECTION matched_earlier_reach (comparison NOT_MADE recorded)"),
    ("projection.py", "projection", "GET", "inp.get('compressed', {})"): (OO, "PROJECTION compressed (P3S-06: no declared compression)"),
    ("projection.py", "projection", "GET", "comp_decl.get(c)"): (OO, "PROJECTION compressed.*"),
    ("projection.py", "projection", "GET", "inp.get('probabilities', {})"): (OO, "PROJECTION probabilities (P3S-06: NOT_AVAILABLE)"),
    ("projection.py", "projection", "GET", "prob_in.get(c)"): (OO, "PROJECTION probabilities.* (P3S-06: NOT_AVAILABLE)"),
    ("projection.py", "projection", "GET", "cont.get('from', 'L_P')"): (OO, "PROJECTION raw.*.*.continuation.from (evidence from L_P)"),
    ("projection.py", "projection", "GET", "rw.get('hazards_excluded', [])"): (OO, "PROJECTION raw.*.*.hazards_excluded (no exclusion on evidence)"),
    ("adequacy.py", "_domain", "GET", "b.get('bridge_from_Lcomp', None)"): (OO, "ADEQUACY candidates[].branches.*.bridge_from_Lcomp (no bridging evidence)"),
    ("adequacy.py", "branch", "GET", "b.get('hazards_excluded', [])"): (OO, "ADEQUACY candidates[].branches.*.hazards_excluded (no exclusion on evidence)"),
    ("adequacy.py", "risk_tolerant", "GET", "cand.get('prob_model', None)"): (OO, "ADEQUACY candidates[].prob_model (P3S-06: NOT_AVAILABLE)"),
    ("g.py", "g", "GET", "inp.get('eligible_universe', None)"): (OO, "G eligible_universe (FIXTURE assertion; P3S-05)"),
    ("projection.py", "projection", "GET", "req_all.get(c, [])"): (OO, "PROJECTION required_branches.*"),
    ("projection.py", "projection", "GET", "meta[d].get('default_breach_reversibility')"): (OO, "PROJECTION domains_meta.*.default_breach_reversibility"),
    ("projection.py", "projection", "GET", "meta[d].get('irreversibility_invariant_in_scope')"): (OO, "PROJECTION domains_meta.*.irreversibility_invariant_in_scope"),
    ("projection.py", "projection", "GET", "rw['breach_reversibility'].get(d)"): (OO, "PROJECTION raw.*.*.breach_reversibility.*"),
    ("projection.py", "projection", "PRESENCE_DEFAULT", "f'{w}/{kclass[c, r]}' if (c, r) in kclass else None"): (OO, "Projection §5: a response in no declared κ class corresponds to no other candidate's branch"),
    ("r.py", "horizon_objects", "PRESENCE_DEFAULT", "'UNRESOLVED_PEER' if st in (HStatus.UNRESOLVED.value, HStatus.EXACT_FINITE.value) else 'PEER_LB_BELOW_h_E'"): (LABEL, "certificate-absence reason label"),
    ("sigma.py", "_fallback", "GET", "m.get('margin_order_ref')"): (OO, "SIGMA domains_meta.*.margin_order_ref"),
    ("sigma.py", "read", "GET", "self._memo.get(k, _MISS)"): (MECH, "RD-227-01 per-context read memo; a miss reads the record itself (identical value)"),
    ("sigma.py", "_margin_and_damage", "GET", "ov['alpha'].get(s_d)"): (OO, "SIGMA override_coefficients.alpha.*"),
    ("sigma.py", "_margin_and_damage", "GET", "ov['structure_class'].get(d)"): (OO, "SIGMA override_coefficients.structure_class.*"),
    ("sigma.py", "_override", "SETDEFAULT", "out.setdefault('override', [])"): (INT, "output accumulator"),
    ("sigma.py", "corr_class", "OR_DEFAULT", "kappa or {}"): (NULL, "correspondence is required; an explicit null declares no κ"),
    ("sigma.py", "envelope", "GET", "m.get('margin_order_ref')"): (OO, "SIGMA domains_meta.*.margin_order_ref"),
    ("sigma.py", "fb_sets", "GET", "b['breach_reversibility'].get(d, 'UNRESOLVED')"): (OO, "SIGMA candidates[].branches.*.breach_reversibility.* (UNRESOLVED)"),
    ("sigma.py", "from_adequacy", "GET", "a.get('accepted', [])"): (INT, "Adequacy's own record: 'accepted' exists only for RISK_TOLERANT_ADEQUATE"),
    ("stages.py", "_failure", "PRESENCE_DEFAULT", "i['gap_topic'] if 'gap_topic' in i else None"): (INT, "integrity record built by the model: gap_topic exists only for a typed gap"),
    ("stages.py", "_failure", "PRESENCE_DEFAULT", "i['subtype'] if 'subtype' in i else None"): (INT, "integrity record built by the model (integrity_record always writes subtype)"),
    ("stages.py", "_failure", "PRESENCE_DEFAULT", "out['route'] if 'route' in out else None"): (INT, "stage output built by the model: only routing stages write route"),
    ("stages.py", "fail", "GET", "out.get('__spec_gap__', [])"): (INT, "harness output accumulator"),
    ("stages.py", "rebuild_harness", "GET", "out.get(k, [])"): (INT, "harness output accumulator"),
    ("stages.py", "_g_with", "SIGNATURE_DEFAULT", "gin, hout=None, sev=None"): (INT, "which upstream outputs a chain supplies; callers pass them"),
    ("stages.py", "_h_checked", "GET", "hout.get('integrity')"): (INT, "H's own output"),
    ("stages.py", "deco", "SIGNATURE_DEFAULT", "inp, fn=fn"): (MECH, "closure binding"),
    ("types.py", "Censored", "FIELD_DEFAULT", "bound: Optional[Fraction] = None"): (TYPE, "Fixture Schema §5: CENSORED without bound means censored at L_P"),
    ("types.py", "Effective", "FIELD_DEFAULT", "direction: Optional[Direction] = None"): (TYPE, "model-built output (no restriction)"),
    ("types.py", "Effective", "FIELD_DEFAULT", "flags: Tuple[Flag, ...] = ()"): (TYPE, "model-built output"),
    ("types.py", "Effective", "FIELD_DEFAULT", "restriction: Any = None"): (TYPE, "model-built output (no restriction)"),
    ("types.py", "HorizonUnresolved", "FIELD_DEFAULT", "known_lower_bound: Optional[Fraction] = None"): (TYPE, "model-built typed result"),
    ("types.py", "Invalid", "FIELD_DEFAULT", "kind: str = ''"): (TYPE, "model-built typed result"),
    ("types.py", "Unresolved", "FIELD_DEFAULT", "reason: str = ''"): (TYPE, "model-built typed result"),
    ("types.py", "__init__", "SIGNATURE_DEFAULT", "self, stage: str, subtype: Optional[InvalidSubtype], kind: str, detail: str='', **data: Any"): (TYPE, "exception text"),
    ("types.py", "__init__", "SIGNATURE_DEFAULT", "self, topic: str, detail: str=''"): (TYPE, "exception text"),
    ("types.py", "effective_staleness", "SIGNATURE_DEFAULT", "self, cap: Optional[Fraction]=None"): (OO, "Governance Binding §4: a cap exists only where the deployment imposes one"),
    ("types.py", "tolerance", "GETATTR_DEFAULT", "getattr(event_class, 'value', event_class)"): (MECH, "accepts an enum or its string value"),
    # P3E5-03: idioms added to the audit (default keyword, pop default, truthiness of a field read)
    ("adequacy.py", "_domain", "DEFAULT_KWARG", "max([e for _, e, _ in segs], default=Fraction(0))"): (MECH, "segs is never empty (TIMELINE is checked non-empty and starts the corridor); were it empty, coverage 0 gives UNRESOLVED (§6.3), never SATISFIED"),
    ("projection.py", "_j", "DEFAULT_KWARG", "json.dumps(o, sort_keys=True, ensure_ascii=False, default=str, separators=(',', ':'))"): (MECH, "hash serialisation of Fractions"),
    ("common.py", "run_guarded", "POP_DEFAULT", "rec.pop('extra_output', None)"): (INT, "integrity record built by the model"),
    ("construction.py", "constraints", "POP_DEFAULT", "flags.pop(c['id'], None)"): (INT, "output accumulator"),
    ("common.py", "run_guarded", "FIELD_TRUTHINESS", "e.data.get('extra_output')"): (INT, "exception payload built by the model"),
    ("adequacy.py", "adequacy", "FIELD_TRUTHINESS", "rt['ok']"): (INT, "model-built boolean"),
    ("r.py", "_map", "FIELD_TRUTHINESS", "c[k]"): (INT, "model-built condition booleans"),
    ("sigma.py", "_fallback", "FIELD_TRUTHINESS", "sp['C_est']"): (INT, "model-built set (list)"),
    ("sigma.py", "_ordinary", "FIELD_TRUTHINESS", "R[X, p, q][1]"): (INT, "model-built relation tuple"),
    ("sigma.py", "_ordinary", "FIELD_TRUTHINESS", "R[Y, p, q][0]"): (INT, "model-built relation tuple"),
    ("stages.py", "_h_checked", "FIELD_TRUTHINESS", "hout.get('integrity')"): (INT, "H's own output"),
    ("construction.py", "constraints", "FIELD_TRUTHINESS", "c['hard_violations']"): (LIST, "CONSTRAINTS candidates[].hard_violations (IDENTS)"),
    ("construction.py", "crit", "FIELD_TRUTHINESS", "c['direct_governance']"): (LIST, "CRIT structures[].branches.*.direct_governance (IDENTS)"),
    ("construction.py", "crit", "FIELD_TRUTHINESS", "c['near_term_indispensability']"): (LIST, "CRIT structures[].branches.*.near_term_indispensability (IDENTS)"),
    ("construction.py", "crit", "FIELD_TRUTHINESS", "c['recovery_necessity']"): (LIST, "CRIT structures[].branches.*.recovery_necessity (IDENTS)"),
    ("projection.py", "projection", "FIELD_TRUTHINESS", "inp['acute_members']"): (LIST, "PROJECTION acute_members (IDENTS; read only for a declared compression outside Existential)"),
    ("projection.py", "projection", "GET", "inp.get('possible_closure_records', [])"): (OO, "PROJECTION possible_closure_records (P3V-02: none supplied)"),
    ("projection.py", "projection", "FIELD_TRUTHINESS", "inp.get('possible_closure_records', [])"): (LIST, "PROJECTION possible_closure_records: a non-empty list"),
    ("g.py", "g", "GET", "inp.get('agent_defined_thresholds', {})"): (OO, "G agent_defined_thresholds (P3V-03: none supplied)"),
    # P3E6-04: every unbound dict method is now audited (bypass of the StrictRecord value check), and the audit covers
    # input_types.py and input_policy.py
    ("common.py", "__getitem__", "DICT_BYPASS", "dict.__contains__(self, key)"): (MECH, "StrictRecord presence test"),
    ("common.py", "get", "DICT_BYPASS", "dict.__contains__(self, key)"): (MECH, "StrictRecord presence test"),
    ("common.py", "items", "DICT_BYPASS", "dict.items(self)"): (MECH, "StrictRecord.items checks each value, then returns the view"),
    ("common.py", "values", "DICT_BYPASS", "dict.items(self)"): (MECH, "StrictRecord.values checks each value"),
    ("common.py", "values", "DICT_BYPASS", "dict.values(self)"): (MECH, "returned after every value is checked"),
    ("common.py", "_plain", "DICT_BYPASS", "dict.items(o)"): (MECH, "copy before re-wrapping; the consuming operator checks on read"),
    ("common.py", "jsonable", "DICT_BYPASS", "dict.items(o)"): (MECH, "output serialisation, not an input read"),
    ("common.py", "strip_echo", "DICT_BYPASS", "dict.items(o)"): (MECH, "output comparison, not an input read"),
    ("r.py", "r", "DICT_BYPASS", "dict.fromkeys(basis)"): (MECH, "order-preserving de-duplication of a model-built list"),
    ("r.py", "r", "FIELD_TRUTHINESS", "c[k]"): (INT, "model-built condition booleans (RD-229-01: every condition that holds now)"),
    ("r.py", "_carry", "PRESENCE_DEFAULT", "_closed(fired_all) if Regime.Mission in (regime, Regime(prior)) else None"): (INT, "T230-01: an unrecorded holding stays unknown (None) until Mission; nothing holds Mission"),
    ("r.py", "r", "GET", "rp.get('holding')"): (OO, "R R.rpers.holding (delta RCF-230-01): absent = not recorded, the pre-2.3.230 rule (ℛ §7 item 2)"),
    # ChatGPT P3E6 closure condition B: the K_proj identity check reads raw components before any generic check; every absent
    # read below is classified IDENTITY_INCOMPLETE (raises), never defaulted
    ("projection.py", "raw", "DICT_BYPASS", "dict.__getitem__(r, f)"): (MECH, "owner identity check reads the raw component before any generic check (Projection §11)"),
    ("projection.py", "identity_check", "GET", "g.get(w)"): (RAISES, "absent condition entry: IDENTITY_INCOMPLETE"),
    ("projection.py", "identity_check", "GET", "gen.get(c)"): (RAISES, "absent candidate generation: IDENTITY_INCOMPLETE"),
    ("projection.py", "identity_check", "GET", "prot.get('generation')"): (RAISES, "absent: IDENTITY_INCOMPLETE"),
    ("projection.py", "identity_check", "GET", "prot.get('kappa')"): (RAISES, "absent: IDENTITY_INCOMPLETE"),
    ("projection.py", "identity_check", "GET", "prot.get('seeds')"): (RAISES, "absent: IDENTITY_INCOMPLETE"),
    ("projection.py", "identity_check", "GET", "prot.get(f)"): (RAISES, "absent: IDENTITY_INCOMPLETE"),
    ("projection.py", "identity_check", "GET", "prot.get('omega_cond')"): (INT, "only scopes the per-condition generation check; omega_cond itself is read strictly by projection"),
    ("projection.py", "identity_check", "OR_DEFAULT", "raw(inp, 'raw') or {}"): (INT, "no candidates to check here; raw itself is read strictly by projection"),
    ("projection.py", "identity_check", "SETDEFAULT", "seen.setdefault((c_, r_), k)"): (INT, "equivalence check accumulator"),
    # STAGE_FIELD_SCHEMA v1: generated checks and registries
    ("adequacy.py", "risk_tolerant", "GET", "inp.get('risk_tolerance', [])"): (OO, "ADEQUACY risk_tolerance (Symbol Table §4D: absent, only robust adequacy)"),
    ("common.py", "pair", "SIGNATURE_DEFAULT", "fn, name, unit=None"): (MECH, "the unit whose schema validates each side; every registration passes it"),
    ("input_policy.py", "-", "SETDEFAULT", "OWNER_OPTIONAL.setdefault(_st, {})"): (MECH, "registry generated from the schema"),
    ("input_types.py", "-", "GET", "_e.get('cite', '')"): (MECH, "citation text of a generated check"),
    ("input_types.py", "-", "SETDEFAULT", "FIELD_SPECS.setdefault(_st, {})"): (MECH, "registry generated from the schema"),
    ("input_types.py", "-", "SETDEFAULT", "d.setdefault(_p, (_spec(_e), _e.get('cite', '')))"): (MECH, "first schema entry for a path wins (unit before composite)"),
    ("input_types.py", "_spec", "FIELD_TRUTHINESS", "entry.get('on_absent')"): (MECH, "schema entry attribute"),
    ("input_types.py", "_spec", "GET", "entry.get('checked_by')"): (MECH, "schema entry attribute"),
    ("input_types.py", "_spec", "GET", "entry.get('on_absent')"): (MECH, "schema entry attribute"),
    ("input_types.py", "match", "PRESENCE_DEFAULT", "_COMPILED[stage] if stage in _COMPILED else ()"): (INT, "a stage with no schema fields has nothing to check here"),
    # A2 model alignment with owner-amendment batch 1 (accepted 27 October 2026)
    ("projection.py", "projection", "GET", "meta[d].get('risk_event_classes', None)"): (OO, "PROJECTION domains_meta risk_event_classes (Symbol Table §4B: absent, NONE)"),
    ("projection.py", "projection", "FIELD_TRUTHINESS", "meta[d].get('risk_event_classes', None)"): (LIST, "a declared vocabulary is non-empty"),
    ("adequacy.py", "risk_tolerant", "GET", "meta[e['domain']].get('risk_event_classes', None)"): (OO, "domains_meta risk_event_classes (Symbol Table §4B: absent, no finer class)"),
    ("adequacy.py", "risk_tolerant", "OR_DEFAULT", "fv or []"): (INT, "no declared vocabulary: only baseline classes are valid tolerance classes"),
    ("adequacy.py", "risk_tolerant", "PRESENCE_DEFAULT", "meta[e['domain']].get('risk_event_classes', None) if e['domain'] in meta else None"): (INT, "a tolerance for a domain with no Domain_t record here may name only a baseline class"),
    ("adequacy.py", "risk_tolerant", "GET", "dt.get('risk_event_possible', None)"): (OO, "dtraj risk_event_possible (Projection Service §9 draft 3: absent, the whole vocabulary)"),
    ("adequacy.py", "risk_tolerant", "GET", "meta[d].get('risk_event_classes', None)"): (OO, "domains_meta risk_event_classes (Symbol Table §4B draft 8: absent, only NONE is valid)"),
    ("adequacy.py", "risk_tolerant", "GET", "tol.get(k)"): (INT, "lookup in the model-built tolerance index; a missing key is failure item 1 or 4, never a default value"),
    ("adequacy.py", "risk_tolerant", "PRESENCE_DEFAULT", "4 if k[1] in IRREV else 1"): (INT, "selects the §7.2 item number"),
    ("adequacy.py", "risk_tolerant", "PRESENCE_DEFAULT", "base if base in ('REVERSIBLE',) + IRREV else None"): (INT, "marks an untyped baseline; breach_reversibility itself is read strictly"),
    ("adequacy.py", "risk_tolerant", "SETDEFAULT", "events.setdefault(k, [])"): (INT, "event accumulator"),
    ("construction.py", "class_map", "FIELD_TRUTHINESS", "eff[Regime.Mission.value]"): (LIST, "the Mission class list: non-empty is PROFILE_CONSTRAINT"),
    ("construction.py", "class_map", "GET", "inp.get('relaxable_classes_by_regime', None)"): (OO, "relaxable_classes_by_regime (Symbol Table §4D: absent, only Existential relaxes)"),
    ("construction.py", "pi_completeness", "OR_DEFAULT", "req or 'STOP_BINDING'"): (INT, "first requirement reached names the rebuild request"),
    ("sigma.py", "_override", "SETDEFAULT", "out.setdefault('override_not_invoked', [])"): (INT, "output accumulator"),
}

# RD-243-01: explicit review of the new optional path and internal accumulators.
REVIEWED.update({
    ("h.py", "_branch", "SIGNATURE_DEFAULT", "b: dict, threshold, window: Fraction, qualified=None"): (INT, "internal derived path result; absent retains legacy branch semantics"),
    ("h.py", "_qualified_path", "FIELD_TRUTHINESS", "sample['evidence_refs']"): (LIST, "declared evidence references must be nonempty; no fallback"),
    ("h.py", "_qualified_path", "GET", "b.get('qualified_path')"): ("RUNTIME_EXTENSION", "RD-244-04 optional runtime path under benchmark D28; absence legal only without PREFIX_QUALIFIED"),
    ("h.py", "_qualified_path", "SETDEFAULT", "groups.setdefault(t, [])"): (INT, "internal sample grouping; no missing evidence is supplied"),
    ("h.py", "bad", "SIGNATURE_DEFAULT", "reason='CONTRADICTORY_QUALIFIED_PATH', subtype=InvalidSubtype.CORRUPT"): (INT, "internally constructed refusal type, never an input default"),
})

VALIDATOR = "VALIDATOR"   # pvpp/schema.py: reads of the schema JSON, or guarded reads of fixture data inside validate(); validate()
                           # returns findings and never changes or completes the input, so a default there can only miss a finding
                           # (caught again by the read-time checks), never supply a value to an operator


def _bool_typed(site):
    """A FIELD_TRUTHINESS site on a key whose value check (pvpp_runtime.core.input_types) requires a boolean: truthiness is the value."""
    import _audit, ast
    from pvpp_runtime.core.schema import model_field_table
    keys = {p.split(".")[-1] for fs in model_field_table().values() for p, e in fs if e["type"].strip() == "bool"}
    return site[2] == "FIELD_TRUTHINESS" and _audit.field_key(ast.parse(site[3], mode="eval").body) in keys


def test_every_default_idiom_site_is_reviewed():
    import _audit
    found = _audit.sites()
    LEAN = ("_gb_", "_sigma_b3", "_sequence", "sigma_epsilon")   # lean step 3 composites (27 Oct): not schema-bound, not audited
    unreviewed = sorted(k for k in found if k not in REVIEWED and not _bool_typed(k) and k[0] != "schema.py" and not k[1].startswith(LEAN))
    stale = sorted(k for k in REVIEWED if k not in found)
    assert not unreviewed, f"unreviewed default-producing sites (each is owner-optional, internal, or a defect): {unreviewed}"
    assert not stale, f"reviewed sites no longer in the source (remove them): {stale}"


def test_audit_surface_includes_glue_and_harness():
    import _audit
    files = {k[0] for k in _audit.sites()}
    assert {"stages.py", "common.py", "types.py"} <= set(_audit.FILES) and "stages.py" in files


def test_audit_catches_each_idiom():
    import _audit, ast, os, tempfile
    probe = ("def f(x, y=1):\n    a = x.get('k', 0)\n    b = x.get('k') or {}\n    c = x['k'] if 'k' in x else None\n    x.setdefault('k', 1)\n"
             "    m = max([], default=0)\n    n = x.pop('k', None)\n    if not x['j']: pass\n"
             "    return dict.__getitem__(x, 'k'), getattr(x, 'k', 0)\n")
    tree = ast.parse(probe)
    kinds = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
            if n.func.attr == "get": kinds.add("GET")
            if n.func.attr == "setdefault": kinds.add("SETDEFAULT")
    # the same visitor logic is exercised on a temporary module
    d = tempfile.mkdtemp(); os.makedirs(os.path.join(d, "pvpp_runtime", "core")); os.makedirs(os.path.join(d, "tests"))
    open(os.path.join(d, "pvpp_runtime", "core", "probe.py"), "w").write(probe)
    old, oldf = _audit.HERE, _audit.FILES
    try:
        _audit.HERE, _audit.FILES = os.path.join(d, "tests"), ("probe.py",)
        got = {k[2] for k in _audit.sites()}
    finally:
        _audit.HERE, _audit.FILES = old, oldf
    assert {"GET", "OR_DEFAULT", "PRESENCE_DEFAULT", "SETDEFAULT", "SIGNATURE_DEFAULT", "DICT_BYPASS", "GETATTR_DEFAULT",
            "DEFAULT_KWARG", "POP_DEFAULT", "FIELD_TRUTHINESS"} <= got


def test_every_owner_optional_entry_cites_an_owner_section():
    for stage, entries in OWNER_OPTIONAL.items():
        for pat, basis in entries.items():
            assert "§" in basis, (stage, pat)
            assert not pat.endswith(".*.*"), f"wildcard broader than any owner citation: {stage} {pat}"


# ------------------------------------------------------------------ P3E4 regressions
def test_harness_token_state_required():
    from pvpp_runtime.core.stages import STAGES
    x = {"stage": "H", "inputs": hin(domains=[hdom(rev=2)]), "rebuild_inputs": hin(), "rebuild_from": "H"}
    out = STAGES["REBUILD_HARNESS"](x)
    assert field(out) == ("REBUILD_HARNESS", "MISSING_REQUIRED_INPUT", "token_available")

def test_harness_rebuild_origin_never_assumed():
    from pvpp_runtime.core.stages import STAGES
    x = {"stage": "H", "inputs": hin(domains=[hdom(rev=2)]), "rebuild_inputs": hin(), "token_available": True}
    out = STAGES["REBUILD_HARNESS"](x)
    assert field(out) == ("REBUILD_HARNESS", "MISSING_REQUIRED_INPUT", "rebuild_from")

def test_projection_component_omitted_on_one_branch_is_integrity():
    out = run_guarded(projection, proj({"P": {"a|none": rawb(cap={"k1": 4, "k2": 3}), "b|none": rawb(cap={"k1": 5})}}, omega=("a", "b")))
    assert field(out) == ("PROJECTION", "MISSING_REQUIRED_INPUT", "raw.P.b|none.cap.k2")   # nested P_Θ map stays strict

def test_pi_undeclared_violated_constraint_is_integrity_even_under_existential():
    from pvpp_runtime.core.construction import pi
    x = {"regime": "Existential", "G": {"members": {"food": ["ACUTE"]}, "unresolved_dependencies": []}, "prior_triggers": [],
         "R_basis": [], "conditional_constraints": [],
         "seeds": [{"seed_id": "S-break", "family": "Structural shift", "attemptability": "ATTEMPTABLE", "activation_conditional": None,
                    "addresses": ["food"], "violates": "lease", "kind": None}]}
    out = run_guarded(pi, x)
    assert out["integrity"]["kind"] == "VIOLATED_CONSTRAINT_NOT_DECLARED"

def test_graph_implements_owner_class_table():
    from pvpp_runtime.core.construction import CLASS_FAMILY
    from pvpp_runtime.core.types import Family
    for c in ("structural_reset", "exit", "transfer", "liquidation", "substitution", "release", "restructuring", "development"):
        assert CLASS_FAMILY[c] is Family.STRUCTURAL_SHIFT, c

def test_g_dangling_dependency_reference_is_integrity():
    out = run_guarded(g, gin(domains=[{"id": "food", "owner": "i", "route": "OWN"},
                                      {"id": "wood", "owner": "j", "route": "DEPENDENCY_TO_OWN_DOMAIN", "dependency_id": "D9"}]))
    assert out["integrity"]["kind"] == "DANGLING_DEPENDENCY_REFERENCE"

def test_framing_rebuild_subtype_not_invented():
    from pvpp_runtime.core.stages import _failure
    assert _failure({"route": "REBUILD", "rebuild_subtype": None, "rebuild_gap_topic": "FRAMING_REBUILD_SUBTYPE"}) == (None, "FRAMING_REBUILD_SUBTYPE", False)


# ------------------------------------------------------------------ second P3E4 review (ChatGPT, new session)
def test_pair_missing_side_is_integrity_output():
    from pvpp_runtime.core.stages import STAGES
    out = STAGES["G_PAIR"]({"with": gin()})
    assert field(out) == ("G", "MISSING_REQUIRED_INPUT", "without")   # the unit: STAGE_FIELD_SCHEMA v1.3 section consumer (epoch 4)

def test_composite_missing_section_is_integrity_output():
    from pvpp_runtime.core.stages import STAGES
    out = STAGES["H_G"]({"H": hin()})
    assert field(out) == ("G", "MISSING_REQUIRED_INPUT", "G")              # attributed to the section's stage (P3S-03)

def test_empty_probability_record_is_not_null():
    x = proj({"P": {"w0|none": rawb()}}); x["probabilities"]["P"] = {}
    out = run_guarded(projection, x)
    assert field(out)[:2] == ("PROJECTION", "MISSING_REQUIRED_INPUT")
    x["probabilities"]["P"] = None
    assert projection(x)["Q"]["P"]["probabilities"]["status"] == "NOT_AVAILABLE"

def test_epistemic_branch_states_every_eligible_domain():
    x = proj({"X": {}}, omega=(), generation={"X": {}}, eligible=["food", "water"])
    x["coverage"] = {"X": {}}
    x["protocol"]["condition_evidence"] = "NO_CREDIBLE_CONDITION"
    b = projection(x)["Q"]["X"]["branches"]["UNRESOLVED_CONDITION"]
    assert b["T"] == {"food": ["UNRESOLVED"], "water": ["UNRESOLVED"]}

def test_ordinary_branch_missing_eligible_domain_is_integrity():
    out = run_guarded(projection, proj({"P": {"w0|none": rawb()}}, eligible=["food", "water"]))
    assert field(out) == ("PROJECTION", "MISSING_REQUIRED_INPUT", "raw.P.w0|none.dtraj.water")
