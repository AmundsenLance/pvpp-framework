"""Internal regression tests for the defects found in ChatGPT's reviews of epochs 1–3 (P3E1, P3E2, P3E3) and for the
reading choices routed to SPEC_GAP. Model-internal tests, not frozen register vectors; register amendment A2 proposes the
matching hostile vectors. Every fixture here states every field the operator reads (input discipline, P3E3-04)."""
import copy, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fractions import Fraction
from pvpp_runtime.core.common import run_guarded
from pvpp_runtime.core.projection import projection, t_ext
from pvpp_runtime.core.adequacy import adequacy, _continuation, from_projection
from pvpp_runtime.core import sigma as S

IN30 = {"timeline": [[0, 30, "IN"]], "rec_capable_from": 0.5, "breach_reversibility": None, "computed_to": None}


# ------------------------------------------------------------------ complete fixture builders
def rawb(**kw):
    b = {"dtraj": {"food": dict(IN30, via_substitute=None, risk_event_class="NONE")}, "cap": {}, "reach": ["base"], "closures_beyond_LP": [],
         "continuation": {"route_i": "SUPPORTED", "route_ii": "NONE", "from": "L_P"}, "breach_reversibility": {}, "resp": {},
         "depends_on_compression_omission": False, "hazards_excluded": [], "secondary_state_at_LP": {}}
    b.update(kw); return b


def proj(raw, omega=("w0",), generation=None, kappa="NONE", **kw):
    gen = generation or {c: {w: ["none"] for w in omega} for c in raw}
    x = {"snapshot_id": "s1", "regime": "Survival", "planning_depth_by_regime": {"Survival": 30}, "L_term": None,
         "gb": {"planning_floor": None, "comp_limit": None},
         "protocol": {"protocol_id": "XI-1", "omega_cond": list(omega), "condition_evidence": "OK",
                      "retention_rule": "retain every evidence-supported condition", "generation": gen, "seeds": "NONE", "kappa": kappa},
         "required_branches": {}, "raw": raw, "coverage": {c: {"food": {"status": "SUPPORTED_SCOPE", "hazards": []}} for c in raw},
         "probabilities": {c: None for c in raw}, "caller_request": None, "flags_in": [], "compressed": {}, "eligible": ["food"],
         "graph_revision": "g1", "model_identity": "m1", "parameter_identity": "p1", "possible_closure_records": [],
         "acute_members": []}
    x.update(kw)
    if "domains_meta" not in kw: x["domains_meta"] = {d: {} for d in x["eligible"]}   # every eligible domain has a Domain_t record
    return x


def adq(cands, **kw):
    x = {"L_P": 30, "L_comp": None, "W_c": 10, "G_members": ["food"], "G_empty": False, "eligible": ["food"], "frame": {},
         "risk_tolerance": [], "domains_meta": {"food": {"breached_at_snapshot": False, "admissible_recovery_by": None}},
         "candidates": cands}
    x.update(kw); return x


def acand(cid="P", dt=None, cont=None, extra=None, prob=None):
    d = dict(IN30); d["via_substitute"] = None; d["risk_event_class"] = "NONE"
    if dt: d.update(dt)
    b = {"omega": "w0", "r": None, "dtraj": {"food": d}, "continuation": cont or {"route_i": "SUPPORTED", "route_ii": "NONE"},
         "closures_beyond_LP": [], "hazards_excluded": [], "bridge_from_Lcomp": None, "depends_on_compression_omission": False}
    b.update(extra or {})
    return {"id": cid, "branches": {"b0": b}, "prob_model": prob, "coverage": {"food": {"status": "SUPPORTED_SCOPE", "hazards": []}},
            "flags": [], "violates": None}


def scand(cid, T, order, reach=("base",), cls="INADEQUATE", brev=None, nbranch=1, **kw):
    brs = {f"b{i}": {"omega": f"w{i}", "r": None, "corr_class": None, "T": dict(T), "breach_reversibility": dict(brev or {}),
                     "cap": {}, "reach": list(reach), "closures_beyond_LP": [], "secondary_state_at_LP": {}} for i in range(nbranch)}
    c = {"id": cid, "snapshot_id": "s1", "class": cls, "branches": brs, "flags": [], "violates": None, "violation_regime_permitted": None,
         "CS": [], "US": [], "order_index": order, "tested": [], "accepted": [], "crit_damage": {}}
    c.update(kw); return c


def sin(cands, G, **kw):
    x = {"snapshot_id": "s1", "L_P": 30, "L_comp": None, "G_members": G, "G_empty": not G, "eligible": G, "candidates": cands,
         "correspondence": None, "d1p_profile": None, "fallback_profile": None, "override_coefficients": None, "crit_records": {},
         "domains_meta": {d: {} for d in G}}
    x.update(kw); return x


def missing(out):
    return out["integrity"]["stage"], out["integrity"]["kind"], out["integrity"].get("field")


# ------------------------------------------------------------------ P3E1-06, P3E2-03: projection identity
def test_kproj_identity_incomplete_is_integrity():
    x = proj({"P": {"w0|none": rawb()}})
    for f in ("graph_revision", "model_identity", "parameter_identity"): del x[f]
    out = run_guarded(projection, x)
    assert out["integrity"]["kind"] == "IDENTITY_INCOMPLETE"
    assert set(out["integrity"]["missing"]) == {"graph_revision", "model_identity", "parameter_identity"}


def test_kproj_each_protocol_component_must_be_declared():
    for field in ("protocol_id", "generation", "seeds", "retention_rule", "kappa"):
        x = proj({"P": {"w0|none": rawb()}}); del x["protocol"][field]
        out = run_guarded(projection, x)
        assert out["integrity"]["kind"] in ("IDENTITY_INCOMPLETE", "MISSING_REQUIRED_INPUT"), field


def test_kproj_changes_with_each_identity_component():
    base = proj({"P": {"w0|none": rawb()}})
    k0 = projection(base)["Q"]["P"]["K_proj"]
    for path, val in (("graph_revision", "g2"), ("model_identity", "m2"), ("parameter_identity", "p2"), ("snapshot_id", "s2")):
        x = copy.deepcopy(base); x[path] = val
        assert projection(x)["Q"]["P"]["K_proj"] != k0, path
    for k, v in (("retention_rule", "other rule"), ("seeds", [7])):
        x = copy.deepcopy(base); x["protocol"][k] = v
        assert projection(x)["Q"]["P"]["K_proj"] != k0, k
    x = copy.deepcopy(base); x["caller_request"] = {"P": "SINGLE_PATH"}
    assert projection(x)["Q"]["P"]["K_proj"] == k0                     # a caller request is not a projection input


# ------------------------------------------------------------------ P3E1-08: compression dependence through the chain
def test_compression_dependence_survives_projection_to_adequacy():
    p = projection(proj({"P": {"w0|none": rawb(depends_on_compression_omission=True)}}, regime="Existential",
                        planning_depth_by_regime={"Existential": 30}, compressed={"P": {"method": "coarse", "drop_branches": []}}))
    assert p["Q"]["P"]["branches"]["w0|none"]["depends_on_compression_omission"] is True
    a = adequacy(from_projection(p, {"G_members": ["food"], "G_empty": False, "eligible": ["food"], "W_c": 10, "risk_tolerance": [],
                                     "frame": {}, "domains_meta": {"food": {"breached_at_snapshot": False, "admissible_recovery_by": None}},
                                     "candidate_facts": {"P": {"violates": None}}}))
    assert a["P"]["class"] == "UNRESOLVED"


# ------------------------------------------------------------------ P3E1-09: correspondence
def test_sigma_corr_class_keys_on_candidate():
    kappa = {"K1": [["A", "yes"]]}
    assert S.corr_class("A", {"corr_class": None, "omega": "w0", "r": "yes"}, kappa) == "w0/K1"
    assert S.corr_class("B", {"corr_class": None, "omega": "w0", "r": "yes"}, kappa) is None


def test_kappa_not_equivalence_is_integrity():
    out = run_guarded(projection, proj({"A": {"w0|yes": rawb()}}, generation={"A": {"w0": ["yes"]}},
                                       kappa={"K1": [["A", "yes"]], "K2": [["A", "yes"]]}))
    assert out["integrity"]["kind"] == "IDENTITY_CONFLICT"            # κ_t is a K_proj component (§§5, 11)


# ------------------------------------------------------------------ P3E1-10
def test_size_one_basis_not_claimed_for_epistemic_condition():
    x = proj({"X": {}}, omega=(), generation={"X": {}})
    x["protocol"]["condition_evidence"] = "NO_CREDIBLE_CONDITION"
    q = projection(x)["Q"]["X"]
    assert q["branch_ids"] == ["UNRESOLVED_CONDITION"] and q["size_one_basis"] == "NO_CREDIBLE_CONDITION"


# ------------------------------------------------------------------ P3E1-11
def test_crossing_exactly_at_window_end_is_exact():
    assert t_ext({"timeline": [[0, 30, "IN"], [30, 40, "OUT"]]}, Fraction(30), Fraction(30), None) == ["EXACT", 30]
    assert t_ext({"timeline": [[0, 30, "IN"]]}, Fraction(30), Fraction(30), None) == ["CENSORED"]
    assert t_ext({"timeline": [[0, 10, "UNRESOLVED"], [10, 40, "OUT"]]}, Fraction(30), Fraction(30), None) == ["UNRESOLVED"]


def test_adequacy_out_at_LP_fails():
    dt = {"timeline": [[0, 30, "IN"], [30, 40, "OUT"]], "breach_reversibility": "REVERSIBLE"}
    assert adequacy(adq([acand(dt=dt)]))["P"]["class"] == "INADEQUATE"


# ------------------------------------------------------------------ P3E1-07
def test_route_ii_short_with_unknown_after_is_unsettled():
    assert _continuation({"W_c": 10}, {"route_i": "REFUTED", "route_ii": {"viable_for": 3, "after": "UNKNOWN"}}) == "UNSETTLED"
    assert _continuation({"W_c": 10}, {"route_i": "REFUTED", "route_ii": {"viable_for": 3, "after": "FAILS"}}) == "REFUTED"


# ------------------------------------------------------------------ P3E1-12
def test_missing_coverage_is_integrity_not_supported():
    c = acand(); c["coverage"] = {}
    assert run_guarded(adequacy, adq([c]))["integrity"]["kind"] == "COVERAGE_RECORD_MISSING"


# ------------------------------------------------------------------ P3E1-05 (now: absence is integrity, never UNRESOLVED or equality)
def _chain(reach):
    ain = adq([acand("A", extra={"corr_class": None, "cap": {"k": 1}, "secondary_state_at_LP": {}, **({"reach": reach} if reach else {})}),
               acand("B", extra={"corr_class": None, "cap": {"k": 1}, "secondary_state_at_LP": {}, **({"reach": reach} if reach else {})})])
    aout = adequacy(ain)
    return ain, aout, {"snapshot_id": "s1", "G_members": ["food"], "eligible": ["food"], "order_index": {"A": 1, "B": 2},
                       "objective_support": {"A": {"CS": ["o"], "US": ["o"]}, "B": {"CS": [], "US": []}}, "correspondence": None,
                       "d1p_profile": None, "fallback_profile": None, "override_coefficients": None, "crit_records": {},
                       "domains_meta": {}, "crit_damage": {}}

def test_sigma_chain_without_reach_is_integrity():
    ain, aout, s = _chain(None)
    out = run_guarded(lambda x: S.from_adequacy(*x), (ain, aout, s))
    assert out["integrity"]["kind"] == "MISSING_REQUIRED_INPUT" and out["integrity"]["field"].endswith("reach")

def test_sigma_chain_with_stated_unresolved_reach_blocks_elimination():
    ain, aout, s = _chain("UNRESOLVED")
    out = S.sigma(S.from_adequacy(ain, aout, s))
    assert set(out["sets"]["A3"]) == {"A", "B"}                         # (b) gives no ordering; (c) alone cannot eliminate


# ------------------------------------------------------------------ R-Σ1, R-Σ3, R-Σ4: owner rules (Σ draft 4, owner batch 1)
def test_breached_horizon_compares_as_exact_zero():
    """R-Σ1: BREACHED ≡ EXACT 0 for the §4.1 comparison only."""
    out = run_guarded(S.sigma, sin([scand("A", {"f": ["BREACHED"]}, 1, cls="ROBUSTLY_ADEQUATE"),
                                    scand("B", {"f": ["EXACT", 5]}, 2, cls="ROBUSTLY_ADEQUATE")], ["f"]))
    assert "__spec_gap__" not in out and out["selected"] == "B" and out["sets"]["A1"] == ["B"]


def _ov_case(tx, ty):
    ov = {"alpha": {"DIRECT_GOVERNING": 0.9}, "structure_class": {"a": "DIRECT_GOVERNING", "b": "DIRECT_GOVERNING"}}   # Σ §8.1 classes
    crit = {"x": {"status": "FINAL", "computed_before_lock": False, "classification": "CRITICAL"}}
    X = scand("X", tx, 2, crit_damage={"x": {"D_irr": 1, "MS": 0}})
    Y = scand("Y", ty, 1, crit_damage={"x": {"D_irr": 0, "MS": 0}})
    return run_guarded(S.sigma, sin([X, Y], ["a", "b"], override_coefficients=ov, crit_records=crit))

def test_override_unambiguous_case_runs():
    out = _ov_case({"a": ["EXACT", 9], "b": ["EXACT", 7]}, {"a": ["EXACT", 8], "b": ["EXACT", 5]})
    assert "__spec_gap__" not in out and "OVERRIDE" in out["flags"]

def test_override_uses_the_eliminated_candidates_first_breach_order():
    """R-Σ3: by Y's (eliminated) times the earliest domain is a (4), so a decides: delta 5 > 0.9 × 4, no override."""
    out = _ov_case({"a": ["EXACT", 9], "b": ["EXACT", 7]}, {"a": ["EXACT", 4], "b": ["EXACT", 6]})
    assert "__spec_gap__" not in out and "OVERRIDE" not in out["flags"] and out["selected"] == "X"
    assert "override_not_invoked" not in out


def test_override_tie_decided_when_every_tied_domain_agrees():
    """A2R-06: a tie for the earliest domain in Y's order (a and b at 5) decides the case only where every tied domain gives
    the same override result: here both deltas (4 and 2) are within 0.9 × 5, so the step-3 edge is set aside."""
    out = _ov_case({"a": ["EXACT", 9], "b": ["EXACT", 7]}, {"a": ["EXACT", 5], "b": ["EXACT", 5]})
    assert "OVERRIDE" in out["flags"] and "__spec_gap__" not in out


def test_override_tie_with_disagreeing_domains_is_spec_gap():
    out = _ov_case({"a": ["EXACT", 10], "b": ["EXACT", 6]}, {"a": ["EXACT", 5], "b": ["EXACT", 5]})   # a: 5 > 4.5; b: 1 ≤ 4.5
    assert out["__spec_gap__"] == ["SIGMA_OVERRIDE_EARLIEST_DOMAIN_TIE"]

def test_fallback_terminal_requires_every_retained_branch():
    """R-Σ4: FALLBACK_TERMINAL is read branch by branch over every retained branch; the envelope reading is not used."""
    X = scand("X", {"a": ["EXACT", 0]}, 2, nbranch=2); X["branches"]["b0"]["reach"] = ["p"]; X["branches"]["b1"]["reach"] = ["q"]
    Y = scand("Y", {"a": ["EXACT", 0]}, 1, reach=())
    out = run_guarded(S.sigma, sin([X, Y], ["a"]))
    assert "__spec_gap__" not in out and out["selected"] == "Y" and out["deciding"] == "FB_STEP_7"


def test_residual_needs_order_index():
    out = run_guarded(S.sigma, sin([scand("A", {"f": ["CENSORED"]}, None, cls="ROBUSTLY_ADEQUATE"),
                                    scand("B", {"f": ["CENSORED"]}, 1, cls="ROBUSTLY_ADEQUATE")], ["f"]))
    assert out["integrity"]["field"] == "candidates[].order_index"      # Σ §7.2: a declared total order (schema SG; null is not a value)
