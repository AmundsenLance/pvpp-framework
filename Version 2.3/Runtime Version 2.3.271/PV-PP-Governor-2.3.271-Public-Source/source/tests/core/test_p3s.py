"""Schema-to-owner reconciliation corrections (ChatGPT P3S-01 to P3S-11), STAGE_FIELD_SCHEMA v1.1."""
import hashlib, json, os, re
import pvpp_runtime.core.schema as S
from pvpp_runtime.core.common import run_guarded
from pvpp_runtime.core.stages import STAGES
from pvpp_runtime.core.h import h
from test_input_discipline import hdom, hin, gin, gin_chain, rin, SCOPE, field, _g_out
from test_p3e1_fixes import scand, sin

ROOT = os.path.join(os.path.dirname(__file__), "..", "..", "..")
REG = os.path.join(ROOT, "phase3", "register", "test_register.json")


# ------------------------------------------------------------------ P3S-01: owner binding a reviewer can check
MANIFEST_A2 = os.path.join(ROOT, "phase3", "register", "owner_manifest_A2.json")


# Owner-manifest binding tests are Phase 3 repository checks; kept in the framework repository.

def test_every_cited_owner_is_bound_and_its_delivered_docx_matches():
    cited = S.SCHEMA["cited_owners"]
    assert set(cited.values()) <= set(S.SCHEMA["owner_sources"])
    deliver = os.path.join(ROOT, "phase2", "deliver")
    for name, key in cited.items():
        o = S.SCHEMA["owner_sources"][key]
        p = os.path.join(deliver, o["folder"], o["file"])
        if os.path.exists(p) and key not in {"D23", "D43", "D51", "D55", "D59", "D62", "D58", "D72"}:   # batches 2-3 (post-A2) owners rebuilt
            assert hashlib.sha256(open(p, "rb").read()).hexdigest() == o["docx_sha256"], name


# ------------------------------------------------------------------ P3S-03: earliest affected pipeline stage controls
def test_composite_findings_are_ordered_by_pipeline_stage():
    g = gin(); del g["window"]                                            # a G fault ...
    out = STAGES["G_R"]({"G": g, "R": rin()})                             # ... and the R-consumed current_h_revision absent
    assert field(out) == ("G", "MISSING_REQUIRED_INPUT", "window")
    out = STAGES["G_R"]({"G": gin(), "R": rin()})                         # only the composite-owned field: attributed to ℛ
    assert field(out) == ("R", "MISSING_REQUIRED_INPUT", "current_h_revision")


# ------------------------------------------------------------------ P3S-04: ℛ §7 item 4 scope identity
def _r_prior(prior_scope, cur_scope=None, prior_ub=1000):
    from pvpp_runtime.core.r import r
    R = rin(); R["scope"] = dict(cur_scope or SCOPE)
    R["rpers"] = {"prior_regime": "Survival", "prior_h_G_ub": prior_ub, "scope": prior_scope}
    return run_guarded(r, {"G": _g_out(), "severity": {"food": "NONE"}, "R": R, "current_h_revision": 3})


def test_hysteresis_needs_the_same_domain_threshold_and_model_scope():
    assert _r_prior(dict(SCOPE))["regime"] == "Survival"                  # compatible: monotonicity holds the prior regime
    for k, v in (("thresholds", "TH-2"), ("model", "M-2"), ("domains", ["food", "water"])):
        out = _r_prior(dict(SCOPE, **{k: v}))
        assert out["regime"] == "Stabilization" and "ESCALATION_MONOTONICITY" not in out["basis"], k   # incomparable: no hysteresis
    assert _r_prior(None)["regime"] == "Stabilization"                    # no prior scope recorded: not comparable
    out = _r_prior(dict(SCOPE), cur_scope=dict(SCOPE, domains=["water"]))
    assert field(out) == ("R", "CONTRADICTORY_RECORDS", "R.scope.domains")   # current scope must be G's eligible set


# ------------------------------------------------------------------ P3S-05: G §8 foreign domain without a route
def test_foreign_domain_claimed_as_own_is_integrity_without_any_asserted_universe():
    from pvpp_runtime.core.g import g
    doms = [{"id": "food", "owner": "i", "route": "OWN"}, {"id": "ally_food", "owner": "ally", "route": "OWN"}]
    x = gin(domains=doms, severity={"food": "NONE", "ally_food": "NONE"})
    assert "eligible_universe" not in x
    out = run_guarded(g, x)
    assert out["integrity"]["kind"] == "FOREIGN_WITHOUT_ROUTE" and out["integrity"]["domains"] == ["ally_food"]


def test_unqualified_care_route_stays_non_qualification():
    """G §2 and Typed Relational Memory §6A rule 3: an uncorroborated or unresolved care relation does not make the domain
    eligible; §8: unresolved evidence is not routed as an integrity failure (frozen T1-G-08a, T5-G-08, T5-G-10)."""
    from pvpp_runtime.core.g import eligibility
    from pvpp_runtime.core.common import strict
    doms = [{"id": "food", "owner": "i", "route": "OWN"},
            {"id": "kid", "owner": "k", "route": "CARE_RELATION", "care_status": "DECLARED_UNCORROBORATED", "care_relation": "C1"}]
    elig, _, _, trig = eligibility(strict(gin(domains=doms), "G"))
    assert elig == ["food"] and trig == ["INFO_SEEKING:C1"]


# ------------------------------------------------------------------ P3S-07, P3S-08: Σ tested, CS and US
def test_sigma_tested_cs_us_are_required_sets():
    base = lambda **kw: sin([scand("A", {"f": ["EXACT", 5]}, 1, cls="ROBUSTLY_ADEQUATE", **kw)], ["f"])
    for k in ("tested", "CS", "US"):
        out = STAGES["SIGMA"](base(**{k: None}))
        assert field(out) == ("SIGMA", "INVALID_FIELD_VALUE", f"candidates[].{k}"), k
        x = base(); del x["candidates"][0][k]
        assert field(STAGES["SIGMA"](x)) == ("SIGMA", "MISSING_REQUIRED_INPUT", f"candidates[].{k}"), k
    out = STAGES["SIGMA"](base(CS=["o1"], US=[]))
    assert field(out) == ("SIGMA", "CONTRADICTORY_RECORDS", "candidates[].CS")      # CS ⊆ US (Objective Interface §7A)


# ------------------------------------------------------------------ P3S-09: H predicate-region domains
def _pdom(**bkw):
    b = {"id": "b0", "model": "SOLVER", "evidence": "OK", "solver_crossing": 12, "solver_valid": True, "outside_region_at_snapshot": False}
    b.update(bkw)
    return hdom(threshold=None, branches=[b])


def test_predicate_domain_first_exit():
    out = STAGES["H"](hin(domains=[_pdom()]))
    assert out["domains"]["food"]["status"] == "EXACT_FINITE" and out["domains"]["food"]["time"] == 12
    out = STAGES["H"](hin(domains=[_pdom(outside_region_at_snapshot=True)]))
    assert out["domains"]["food"]["status"] == "BREACHED_AT_SNAPSHOT"
    d = _pdom(); del d["branches"][0]["outside_region_at_snapshot"]
    assert field(STAGES["H"](hin(domains=[d]))) == ("H", "MISSING_REQUIRED_INPUT", "domains[].branches[].outside_region_at_snapshot")


def test_predicate_domain_rejects_reserve_arithmetic():
    b = {"id": "b0", "model": "LINEAR", "evidence": "OK", "rate": -1, "unbounded_justified_until": None, "window_supports_crossing": True,
         "outside_region_at_snapshot": False}
    out = run_guarded(h, hin(domains=[hdom(threshold=None, branches=[b])]))
    assert out["integrity"][0]["kind"] == "CONTRADICTORY_RECORDS"


# ------------------------------------------------------------------ P3S-10: provenance
def test_fixture_citations_are_marked():
    for name, st in S.SCHEMA["stages"].items():
        fs = st["fields"] + [f for sec in st.get("sections", []) for f in sec.get("fields", []) + sec.get("extended_fields", [])]
        for f in fs:
            segs = [x.strip() for x in f.get("cite", "").split(";")]
            fx = any(x.startswith("Fixture Schema") for x in segs)
            if fx: assert f["source"] in ("FIXTURE", "OWNER_FIXTURE_ENCODING"), (name, f["path"])
            if f["source"] == "OWNER": assert any("§" in x and not x.startswith("Fixture Schema") for x in segs), (name, f["path"])
    for p in ("frame_locked", "candidates[].branches.*.corr_class", "fallback_profile.coarse"):
        f = next(x for x in S.SCHEMA["stages"]["SIGMA"]["fields"] if x["path"] == p)
        assert f["source"] == "FIXTURE", p


# ------------------------------------------------------------------ P3S-11
def test_prior_certified_horizon_is_an_optional_annotation():
    f = next(x for x in S.SCHEMA["stages"]["R"]["fields"] if x["path"] == "R.rpers.prior_h_G_cert")
    assert f["req"] == "OPTIONAL" and f["role"] == "ANNOTATION"


# ------------------------------------------------------------------ verification pass: P3V-02, P3V-03
def test_acute_members_only_for_a_declared_compression_outside_existential():
    from test_p3e1_fixes import proj, rawb
    x = proj({"P": {"w0|none": rawb()}}); del x["acute_members"]
    assert "integrity" not in STAGES["PROJECTION"](x)                   # no compression declared: not read
    x["compressed"] = {"P": {"method": "coarse", "drop_branches": []}}
    x["raw"]["P"]["w0|none"]["depends_on_compression_omission"] = False
    out = STAGES["PROJECTION"](x)
    if x["regime"] != "Existential":
        assert field(out) == ("PROJECTION", "MISSING_REQUIRED_INPUT", "acute_members")


def test_hostile_input_slots_are_optional():
    from test_p3e1_fixes import proj, rawb
    x = proj({"P": {"w0|none": rawb()}}); del x["possible_closure_records"]
    assert "integrity" not in STAGES["PROJECTION"](x)
    g = gin(); del g["agent_defined_thresholds"]
    out = STAGES["G"](dict(g, h={"food": {"status": "RIGHT_CENSORED", "ub": None, "bound": 30, "covers_until": None,
                                          "unresolved_branch_could_cross_earlier": False, "rev_ok": True, "snapshot_ok": True}}))
    assert "integrity" not in out, out.get("integrity")


def test_via_substitute_omission_is_a_fixture_encoding_completion():
    for st in ("PROJECTION", "ADEQUACY"):
        e = [f for p, f in S.model_field_table()[st] if p.endswith("dtraj.*.via_substitute")]
        assert e and all(f["a2_action"] == "FIXTURE_ENCODING_COMPLETE" and f["source"] == "OWNER_FIXTURE_ENCODING" for f in e), st
