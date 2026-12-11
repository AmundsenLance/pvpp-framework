"""Step 1 tests: the typed objects, statuses and flags (Phase 3 plan §7 step 1). Model-internal; not register tests."""
import enum, json, os, re, sys
from fractions import Fraction
import pytest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from pvpp_runtime.core import types as T

# The epoch 1-3 register the model was built against (FROZEN_REGISTER_SHA256). Since the A2 freeze (27 Oct 2026) it is
# preserved as test_register_frozen_epoch3.json; the A2 register is checked in test_a2_freeze.py.
REG = os.path.join(os.path.dirname(__file__), "..", "..", "conformance", "test_register_frozen_epoch3.json")

def test_exact_decimals():
    assert T.num(0.04) + T.num(0.01) == T.num(0.05)
    assert T.num("0.1") * 3 == Fraction(3, 10)
    with pytest.raises(TypeError): T.num(True)
    with pytest.raises(TypeError): T.num(None)

def test_unresolved_and_invalid_are_distinct_types_without_truth_value():
    u, i = T.Unresolved("no model"), T.Invalid(T.InvalidSubtype.STALE_REVISION)
    assert u != i and type(u) is not type(i)
    with pytest.raises(TypeError): bool(u)
    with pytest.raises(TypeError): bool(i)

@pytest.mark.parametrize("enc", [["EXACT", 5], ["EXACT", 3.5], ["CENSORED"], ["CENSORED", 30], ["UNBOUNDED", 120],
                                 ["UNRESOLVED"], ["BREACHED"], ["INVALID", "STALE_REVISION"]])
def test_horizon_round_trip(enc):
    assert T.horizon_to(T.horizon_from(enc)) == enc

def test_horizon_statuses_never_converted():
    assert T.horizon_from(["BREACHED"]) != T.horizon_from(["EXACT", 0])
    assert isinstance(T.horizon_from(["CENSORED", 8]), T.Censored) and not isinstance(T.horizon_from(["CENSORED", 8]), T.Exact)
    with pytest.raises(T.IntegrityFailure): T.horizon_from(["SOON"])

def test_regime_order():
    R = T.Regime
    assert [r.rank for r in (R.Mission, R.Stabilization, R.Survival, R.Existential)] == [0, 1, 2, 3]

def test_undefined_token_is_integrity_failure():
    with pytest.raises(T.IntegrityFailure) as e: T.parse(T.GBasis, "PRECAUTIONARY_DEPENDENCY")
    assert e.value.kind == "UNDEFINED_TOKEN"
    with pytest.raises(T.IntegrityFailure): T.terminal_boundary_from({"status": "REVERSIBLE_FAILURE", "time": 12, "candidate_independent": True})

def profile(**kw):
    x = dict(profile_id="P", unit_id="i", risk_tolerance=(), priority_profile=None, planning_depth_by_regime=None,
             continuation_window=None, staleness_limit=None, fallback_priority_profile=None, override_coefficients=None)
    x.update(kw); return T.DecisionProfile(**x)

def test_route_sensitive_requiredness():
    p = profile()
    with pytest.raises(T.IntegrityFailure) as e: p.planning_depth(T.Regime.Survival)
    assert e.value.subtype is T.InvalidSubtype.MISSING_REQUIRED_INPUT
    eff = p.effective_staleness()
    assert eff.effective == 0 and eff.declared is None and T.Flag.MISSING_STALENESS_LIMIT in eff.flags
    p2 = profile(staleness_limit=T.num(5))
    assert p2.effective_staleness(cap=T.num(3)).effective == 3 and p2.effective_staleness(cap=T.num(3)).declared == 5

def test_tolerance_lookup_has_no_default():
    p = profile(risk_tolerance=(T.RiskToleranceEntry("food", "REVERSIBLE", 0.1, T.Universe.ACTUAL_OUTCOMES),))
    assert p.tolerance("food", T.Reversibility.TERMINAL) is None
    assert p.tolerance("food", T.Reversibility.REVERSIBLE).value == Fraction(1, 10)

def test_records_are_immutable_and_freeze_is_deep():
    d = T.DomainT("food", "i", T.Route.OWN, None, 1, None, None, None, None, None)
    with pytest.raises(Exception): d.threshold = 3
    f = T.freeze({"a": [1, {"b": 2}]})
    with pytest.raises(TypeError): f["a"] = 0
    with pytest.raises(TypeError): f["a"][1]["b"] = 3

def test_dependency_and_care_qualification():
    rd = T.RecoveryDependency("RD", "food", "transport", T.DependencyKind.SUPPORTING, T.EvidenceStatus.EVIDENCED)
    assert not rd.drives_closure
    assert not T.CareRelation("C", "x", "u", T.EvidenceStatus.DECLARED_UNCORROBORATED).qualifies

def test_pressure_triple_order_and_terminal_boundary():
    with pytest.raises(T.IntegrityFailure): T.PressureSeverityProfile("p", 1, "d", "u", 0.6, 0.5, 0.9)
    assert not T.terminal_boundary_from({"status": "MODELLED_MORTALITY", "time": 5, "candidate_independent": True}).may_cap_LP
    assert T.terminal_boundary_from({"status": "PLANNED_DISSOLUTION", "time": 20, "candidate_independent": True}).may_cap_LP

def test_every_register_token_is_defined():
    """Every trace token in the frozen register's expectations is an owner enumeration value, a defined output
    label, an encoding tag, a frozen finding topic, or a retired token the model must never produce."""
    vocab = set(T.ENCODING_TAGS) | set(T.SPEC_TOPICS) | set(T.RETIRED) | set(T.EPISTEMIC_RESPONSE.split()) | {T.EPISTEMIC_CONDITION, T.FALLBACK_TERMINAL}
    for cls in vars(T).values():
        if isinstance(cls, type) and issubclass(cls, enum.Enum): vocab |= {m.value for m in cls}
    for s in T.LABELS.values(): vocab |= s
    R = json.load(open(REG))
    ids = set()
    def collect_ids(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k in ("id", "selected") and isinstance(v, str): ids.add(v)
                collect_ids(v)
        elif isinstance(o, list): [collect_ids(v) for v in o]
    toks = set()
    def walk(o):
        if isinstance(o, str): toks.update(re.findall(r"\b[A-Z][A-Z0-9_/]{3,}\b(?!-)", o))
        elif isinstance(o, dict): [walk(v) for v in o.values()]
        elif isinstance(o, list): [walk(v) for v in o]
    for t in R["tests"]:
        collect_ids(t["input"]); walk(t["expected"]); walk([a[2] if len(a) > 2 else None for a in t["assertions"]])
    unknown = sorted(toks - vocab - ids)
    assert unknown == [], unknown

def test_frozen_register_hash_matches():
    import hashlib
    R = json.load(open(REG))
    c = json.dumps({k: v for k, v in R.items() if k != "meta"}, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    assert hashlib.sha256(c.encode()).hexdigest() == R["meta"]["register_sha256"] == __import__("pvpp_runtime.core", fromlist=["x"]).FROZEN_REGISTER_SHA256
