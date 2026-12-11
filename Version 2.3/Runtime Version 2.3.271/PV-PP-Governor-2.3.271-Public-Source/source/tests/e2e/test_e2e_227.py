"""V2.3.227 regressions for RD-226-01 (performance, found in the Asterion M15 M1 run on 2.3.226): the PROJECTION operator
recomputed the candidate-independent K_proj components (identity_check, the S^proj input trace hash and Ξ_t) once per
candidate. Each recomputation walks and type-checks the whole input, so the stage was quadratic in the candidate count
(269 s for 497 candidates on the real M1 input). The fix computes them once per stage, at the point where 226 first computed
them, so every value, every error kind and every error precedence is unchanged. Written before the 227 code.

Basis: Shared Projection Service v1.3 §11 (K_proj components). Nothing in the K_proj definition changes."""
import copy, hashlib, json, os, sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "core"))
from test_p3e1_fixes import proj, rawb                       # the projection fixtures used throughout the core tests
from pvpp_runtime.core import projection as P
from pvpp_runtime.core.common import run_guarded, strict
from pvpp_runtime.core.stages import STAGES


def _h(o):
    return hashlib.sha256(json.dumps(o, sort_keys=True, ensure_ascii=False, default=str, separators=(",", ":")).encode()).hexdigest()


def _k_proj_226(inp, c, L_P, L_comp, branch_set_id):
    """The V2.3.226 K_proj, copied verbatim (minus identity_check, which passes on these inputs): the reference value."""
    prot = inp["protocol"]
    trace = _h({k: v for k, v in inp.items() if k not in P.TRACE_EXCLUDED})
    xi = {k: prot[k] for k in ("protocol_id", "omega_cond", "condition_evidence", "generation", "seeds", "retention_rule", "kappa")}
    return _h([c, inp["snapshot_id"], trace, inp["graph_revision"], inp["model_identity"], inp["parameter_identity"], str(L_P),
               str(L_comp), xi, branch_set_id])


def _many(n, omega=("w0", "w1")):
    """n candidates, two conditions, policy-dependent responses on w1 (distinct branch sets per candidate)."""
    raw, gen = {}, {}
    for i in range(n):
        c = f"P{i:03d}"
        gen[c] = {"w0": ["none"], "w1": ["none", f"r{i % 3}"]}
        raw[c] = {"w0|none": rawb(), "w1|none": rawb(), f"w1|r{i % 3}": rawb(reach=["base", f"x{i}"])}
    return proj(raw, omega=omega, generation=gen)


def _field(out):
    return out["integrity"]["stage"], out["integrity"]["kind"], out["integrity"].get("field")


# ------------------------------------------------------------------ value: K_proj is unchanged
def test_kproj_values_equal_the_226_definition():
    x = _many(12)
    out = P.projection(copy.deepcopy(x))
    ref_in = strict(copy.deepcopy(x), "PROJECTION")
    assert len(out["Q"]) == 12
    for c, q in out["Q"].items():
        assert q["K_proj"] == _k_proj_226(ref_in, c, out["L_P"], out["L_comp"], q["branch_set_id"]), c
    assert len({q["K_proj"] for q in out["Q"].values()}) == 12          # still policy-specific (§11: policy_id is a component)


def test_kproj_still_depends_on_the_whole_input_trace():
    """Changing any traced input field still changes every K_proj (the shared trace is not stale or partial)."""
    x = _many(3)
    a = P.projection(copy.deepcopy(x))
    y = copy.deepcopy(x); y["flags_in"] = ["HORIZON_LIMITED_BY_DEPLOYMENT"]
    b = P.projection(y)
    assert all(a["Q"][c]["K_proj"] != b["Q"][c]["K_proj"] for c in a["Q"])
    z = copy.deepcopy(x); z["caller_request"] = {"anything": 1}         # excluded from the trace (§5 item 6): no change
    assert all(a["Q"][c]["K_proj"] == P.projection(z)["Q"][c]["K_proj"] for c in a["Q"])


def test_k_proj_called_alone_is_unchanged():
    """k_proj called without the stage's shared parts computes them itself (any external caller sees the 226 value)."""
    x = strict(_many(2), "PROJECTION")
    assert P.k_proj(x, "P000", 30, None, "bs") == _k_proj_226(x, "P000", 30, None, "bs")


# ------------------------------------------------------------------ cost: once per stage, not once per candidate
@pytest.mark.parametrize("n", [1, 5, 40])
def test_identity_check_and_trace_hash_run_once_per_stage(monkeypatch, n):
    calls = {"identity": 0, "trace": 0}
    real_ic, real_h = P.identity_check, P._h

    def ic(inp):
        calls["identity"] += 1; return real_ic(inp)

    def h(o):
        if isinstance(o, dict) and "raw" in o and "snapshot_id" in o: calls["trace"] += 1
        return real_h(o)

    monkeypatch.setattr(P, "identity_check", ic)
    monkeypatch.setattr(P, "_h", h)
    out = P.projection(_many(n))
    assert len(out["Q"]) == n
    assert calls == {"identity": 2, "trace": 1}, calls                 # entry check + one for K_proj; one trace hash (226: n+1, n)


# ------------------------------------------------------------------ behaviour on malformed input is unchanged
def test_no_candidates_never_reaches_the_trace_hash():
    """226 took the trace hash (which type-checks the whole input) only inside the candidate loop. With no candidates a
    vocabulary violation in a field the stage never reads is therefore not raised by the core operator; 227 keeps that.
    The registered stage still rejects it on entry (whole-schema validation)."""
    x = proj({}, generation={"X": {"w0": ["none"]}})                    # generation present (§11), no candidate in raw
    x["acute_members"] = [5]                                            # list<id>; unread (no declared compression)
    out = run_guarded(P.projection, x)
    assert "integrity" not in out and out["Q"] == {}
    assert _field(STAGES["PROJECTION"](copy.deepcopy(x)))[:2] == ("PROJECTION", "INVALID_FIELD_VALUE")


def test_error_precedence_first_candidate_error_before_trace_hash():
    """A loop error in the first candidate is reported before the trace hash's type check, as in 226."""
    x = proj({"P": {}, "Q": {"w0|none": rawb()}}); x["acute_members"] = [5]
    assert _field(run_guarded(P.projection, x))[:2] == ("PROJECTION", "MISSING_P_THETA_OUTPUT")


def test_error_precedence_trace_hash_before_second_candidate_error():
    """When the first candidate completes, its K_proj (and so the trace hash's type check) runs before the second
    candidate's loop error, as in 226."""
    x = proj({"P": {"w0|none": rawb()}, "Q": {}}); x["acute_members"] = [5]
    assert _field(run_guarded(P.projection, x)) == ("PROJECTION", "INVALID_FIELD_VALUE", "acute_members")


def test_identity_failure_kinds_unchanged():
    x = _many(3); del x["model_identity"]
    out = run_guarded(P.projection, x)
    assert _field(out)[:2] == ("PROJECTION", "IDENTITY_INCOMPLETE")
    y = _many(3); y["protocol"]["seeds"] = ["a"]
    assert _field(run_guarded(P.projection, y))[:2] == ("PROJECTION", "IDENTITY_CONFLICT")


# ------------------------------------------------------------------ the rest of RD-226-01: every per-candidate whole-input walk
# Reading a field through the strict record converts and type-checks the whole sub-tree, so a candidate-independent map read
# inside the candidate loop costs O(n) per candidate. 226 did that for Ξ_t in K_proj (it holds protocol.generation, one entry
# per candidate), for protocol.generation and required_branches at the top of the loop, and for coverage in each Q record.
def _typed_counts(monkeypatch, n):
    from pvpp_runtime.core.common import StrictRecord
    counts, real = {}, StrictRecord._typed

    def typed(self, key, v):
        p = f"{self._path}.{key}" if self._path else str(key)
        counts[p] = counts.get(p, 0) + 1; counts["*"] = counts.get("*", 0) + 1
        return real(self, key, v)

    monkeypatch.setattr(StrictRecord, "_typed", typed)
    x = _many(n); x["required_branches"] = {f"P{i:03d}": ["w0|none"] for i in range(n)}
    P.projection(x)
    monkeypatch.setattr(StrictRecord, "_typed", real)
    return counts


def test_candidate_independent_maps_are_read_a_fixed_number_of_times(monkeypatch):
    a, b = _typed_counts(monkeypatch, 5), _typed_counts(monkeypatch, 40)
    for path in ("coverage", "protocol.generation", "required_branches", "protocol"):
        assert a.get(path) == b.get(path), (path, a.get(path), b.get(path))   # 226: grows with n


def test_total_read_time_checks_grow_linearly(monkeypatch):
    """Counts work, not time: doubling the candidates at most doubles the read-time checks (plus a constant).
    226 roughly quadruples (n whole-input walks of an input that itself grows with n)."""
    a, b = _typed_counts(monkeypatch, 40)["*"], _typed_counts(monkeypatch, 80)["*"]
    assert b <= 2.1 * a, (a, b)


def test_kproj_text_is_exact_for_non_ascii_and_fractional_values():
    """K_proj is the SHA-256 of one canonical JSON text; the cached Ξ_t text must give the same bytes for any values."""
    gen = {"Pé": {"wΩ": ["none", "rä"]}}
    raw = {"Pé": {"wΩ|none": rawb(), "wΩ|rä": rawb(reach=["bäse"])}}
    x = proj(raw, omega=("wΩ",), generation=gen, snapshot_id="snap–1", model_identity="m “1”",
             planning_depth_by_regime={"Survival": "61/2"}, kappa={"k1": [["Pé", "rä"]]})
    x["protocol"]["protocol_id"] = "Ξ-1"
    out = P.projection(copy.deepcopy(x))
    ref = strict(copy.deepcopy(x), "PROJECTION")
    q = out["Q"]["Pé"]
    assert q["K_proj"] == _k_proj_226(ref, "Pé", out["L_P"], out["L_comp"], q["branch_set_id"])
