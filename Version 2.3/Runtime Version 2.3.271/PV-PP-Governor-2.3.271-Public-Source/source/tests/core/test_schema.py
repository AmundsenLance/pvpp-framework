"""STAGE_FIELD_SCHEMA v1: well-formedness of the authoritative schema and its binding to the model (P3E6 stopping rule, step 2)."""
import copy, enum, hashlib, json, os
import pvpp_runtime.core.schema as S
import pvpp_runtime.core.types as T
from pvpp_runtime.core.stages import STAGES

REG = os.path.join(os.path.dirname(__file__), "..", "..", "conformance", "test_register.json")


def _entries():
    for name, st in S.SCHEMA["stages"].items():
        for f in st["fields"]:
            yield name, f
        for sec in st.get("sections", []):
            for f in sec.get("fields", []) + sec.get("extended_fields", []):
                yield name, f


def test_content_sha_matches_body():
    """The reference schema file is intact. (V2.3.219: read from disk; the runtime applies its declared contract deltas,
    pvpp_runtime.contract, to the loaded copy, and tests/test_contract.py checks that only those deltas differ.)"""
    on_disk = json.load(open(S.SCHEMA_PATH))
    body = {k: v for k, v in on_disk.items() if k != "content_sha256"}
    sha = hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    assert sha == on_disk["content_sha256"]


def test_every_type_parses():
    bad = []
    for name, f in _entries():
        try:
            S.checker(f["type"])
        except Exception as e:  # noqa: BLE001 - report every unparsable type
            bad.append((name, f["path"], f["type"], str(e)))
    assert not bad, bad


def test_entry_keys_are_closed_and_well_formed():
    allowed = {"path", "type", "req", "when", "null_means", "absent_means", "cite", "role", "on_absent", "checked_by", "chain",
               "source", "note", "consumer", "a2_action"}
    for name, f in _entries():
        assert set(f) <= allowed, (name, f["path"], set(f) - allowed)
        assert f["req"] in ("ALWAYS", "OPTIONAL", "WHEN", "AT_USE"), (name, f)
        assert (f["req"] == "WHEN") == ("when" in f), (name, f["path"])
        assert f.get("role", "CONSUMED") in ("CONSUMED", "IGNORED", "ANNOTATION"), (name, f)
        assert f.get("checked_by", "OPERATOR") in ("OPERATOR", "OWNER_ENTRY"), (name, f)
        assert f.get("on_absent", "MISSING") in S.SCHEMA["failures"], (name, f)
        if f.get("source") == "RUNTIME_EXTENSION":
            assert name == "H" and "qualified_path" in f["path"] and "RD-244-04" in f["cite"]
        assert f.get("source") in ("OWNER", "FIXTURE", "OWNER_FIXTURE_ENCODING", "RUNTIME_EXTENSION"), (name, f)


def test_every_entry_cites_an_owner_section_or_is_marked_fixture():
    for name, f in _entries():
        assert "§" in f.get("cite", "") or f.get("source") == "FIXTURE", (name, f["path"])


def test_optional_entries_state_what_absence_means():
    for name, f in _entries():
        if f["req"] == "OPTIONAL":
            assert f.get("absent_means"), (name, f["path"])


def test_invariants_are_well_formed():
    kinds = {"unique", "ref", "strict_order", "le", "required_nonnull", "forbidden_unless", "timeline", "nonnull_when",
             "violation_permission", "equivalence", "key_universe", "subset"}
    ids = set()
    for name, st in S.SCHEMA["stages"].items():
        for inv in st["invariants"]:
            assert inv["kind"] in kinds, (name, inv)
            assert inv["on_fail"] in S.SCHEMA["failures"], (name, inv)
            assert "§" in inv.get("cite", "") or inv.get("source") == "FIXTURE", (name, inv["id"])
            ids.add((name, inv["id"]))


def test_schema_vocabularies_match_model_enums():
    """A vocabulary the schema and the model both name has one value set. H's INVALID is its integrity status, which G never reads."""
    enums = {n: getattr(T, n) for n in dir(T) if isinstance(getattr(T, n), type) and issubclass(getattr(T, n), enum.Enum)}
    for n in set(enums) & set(S.VOCAB):
        model = {e.value for e in enums[n]} - ({"INVALID"} if n == "HStatus" else set())
        assert model == S.VOCAB[n], (n, model ^ S.VOCAB[n])


def test_schema_stage_set_is_the_registered_stage_set():
    LEAN = {"EPSILON", "SIGMA_EPSILON", "NO_SELECTION_STEP", "ALL_UNRESOLVED_SEQUENCE", "L1_EVENT", "L1_TRANSITION", "SEQUENCE", "SIGMA_B3"} | {k for k in STAGES if k.startswith("GB_")}   # lean step 3 stages (27 Oct): no schema entry
    registered = {k for k in STAGES if not k.startswith("_raw_")} - LEAN
    assert registered == set(S.SCHEMA["stages"])


def test_schema_failure_kinds_are_versioned():
    frozen = T.LABELS["integrity_kind"] | {s.value for s in T.InvalidSubtype}
    kinds = {fl["kind"] for fl in S.SCHEMA["failures"].values()}
    assert kinds <= frozen | T.A2_INTEGRITY_KINDS, sorted(kinds - frozen - T.A2_INTEGRITY_KINDS)


def test_validate_never_changes_its_input():
    reg = json.load(open(REG))
    for t in reg["tests"]:
        if t["stage"] in S.SCHEMA["stages"]:
            before = copy.deepcopy(t["input"])
            S.validate(t["stage"], t["input"])
            assert t["input"] == before, t["id"]


# ------------------------------------------------------------------ SF-01: ℛ §7 item 1, escalation monotonicity
def _r(prior_ub, prior_cert=None, scope="S1", delta_esc=0):
    from test_input_discipline import _g_out, rin
    from pvpp_runtime.core.common import run_guarded
    from pvpp_runtime.core.r import r
    R = rin(); R["thresholds"]["delta_esc"] = delta_esc
    from test_input_discipline import SCOPE
    ps = dict(SCOPE) if scope == "S1" else dict(SCOPE, model="M-0")              # a different model scope: incomparable
    R["rpers"] = {"prior_regime": "Survival", "prior_h_G_ub": prior_ub, "prior_h_G_cert": prior_cert, "scope": ps}
    return run_guarded(r, {"G": _g_out(), "severity": {"food": "NONE"}, "R": R, "current_h_revision": 3})   # h_G,ub = h_G,cert = 10


def test_compressing_upper_bound_never_de_escalates():
    """h_G,ub falls from 1000 to 10 (beyond δ_esc = 0) in the same scope: the regime stays at the prior Survival, even though the
    certified horizon alone (10 > τ_H^S + δ_deesc) would support de-escalation to Stabilization."""
    for cert in (None, 1000):
        out = _r(1000, cert)
        assert out["regime"] == "Survival" and "ESCALATION_MONOTONICITY" in out["basis"]
        assert out["de_escalation_supported"] is False and out["escalation_monotonicity_applied"] is True


def test_monotonicity_needs_compression_beyond_margin_and_a_compatible_scope():
    assert _r(10)["regime"] == "Stabilization"                       # equal bound: no compression
    assert _r(15, delta_esc=5)["regime"] == "Stabilization"          # 10 < 15 − 5 is false: within the margin
    assert _r(16, delta_esc=5)["regime"] == "Survival"               # 10 < 16 − 5: beyond the margin
    assert _r(1000, scope="S0")["regime"] == "Stabilization"         # incompatible scope: not compared
    assert _r(None)["regime"] == "Stabilization"                     # no prior bound: §7 item 2 alone


def test_regime_basis_vocabulary_is_versioned():
    assert S.VOCAB["RegimeBasis"] == T.LABELS["regime_basis"] | T.A2_LABELS["regime_basis"]
