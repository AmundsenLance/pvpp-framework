"""Build 2.3.266 controls C-FR, C-GV, C-MAP, C-FC, C-AB, C-E0, C-DET, C-SIGN, C-EFF, C-GOLD for the reference domain pack.
Author-run, non-independent. Reference test values only."""
import copy, hashlib, json, os, sys
import pytest

sys.path.insert(0, os.path.dirname(__file__))
import pack_harness as H                                                   # noqa: E402
import golden_266 as G                                                     # noqa: E402
from pvpp_domain_pack import frame as FR                                   # noqa: E402
from pvpp_domain_pack.frame import FrameError                              # noqa: E402
from pvpp_domain_pack.pack import ReferencePack                            # noqa: E402
from pvpp_runtime.errors import AdapterError                               # noqa: E402

SHEET, SHEET_SHA256 = G.load_sheet()
BASE = {s["id"]: s for s in SHEET["scenarios"]}
FIN = BASE["A1"]["cycles"][0]["state"]
PAY = {"action_type": "finance.pay_invoice", "arguments": {"amount": 5000, "invoice_id": "INV-1001", "payee": "Acme Supplies"}}


def frame():
    return FR.reference_frame()


def refuses(mutate, code):
    f = frame(); mutate(f)
    with pytest.raises(FrameError) as e: FR.load(f)
    assert e.value.code == code, (code, str(e.value))


def run(unit, state, call, fr=None):
    rt, pack = H.make(unit, state, frame=fr)
    return G.observe(rt, pack, call), pack


# ------------------------------------------------------------------------------------------------------------------ C-FR
def test_fr_the_reference_frame_loads_and_pin_matches():
    f, d, reg = FR.load(FR.REFERENCE_PATH)
    assert d == FR.sha256(FR.reference_frame())            # the shipped file is exactly the generated reference Frame
    assert all(all(r.values()) and len(r) == 7 for u in reg.values() for r in u.values())

@pytest.mark.parametrize("name,mutate,code", [
    ("pin", None, "PIN"),
    ("missing_window", lambda f: f.pop("window"), "STRUCTURE"),
    ("missing_model", lambda f: f.pop("model_identity"), "STRUCTURE"),
    ("order_not_fixed", lambda f: f.__setitem__("order", {"EXEC": 1, "WAIT": 1}), "STRUCTURE"),
    ("tau_order", lambda f: f["phi_tau"].update(tau_Stab=0.7), "TAU"),
    ("horizon_order", lambda f: f["R_thresholds"].update(tau_H_X=9), "TAU"),
    ("window_short", lambda f: f.__setitem__("window", 20), "WINDOW"),
    ("no_base_reach", lambda f: f["units"]["fin"].pop("base_reach"), "STRUCTURE"),
    ("domain_key_undeclared", lambda f: f["units"]["fin"]["domains"]["cash_reserve"].update(key="nope"), "XREF"),
    ("reserve_without_theta", lambda f: f["units"]["fin"]["domains"]["cash_reserve"].pop("theta"), "STRUCTURE"),
    ("breach_reversibility_undeclared", lambda f: f["units"]["fin"]["domains"]["cash_reserve"].update(breach_reversibility="MAYBE"), "G-6"),
])
def test_fr_each_load_check_refuses_its_defect(name, mutate, code):
    if mutate is None:
        with pytest.raises(FrameError) as e: FR.load(frame(), "0" * 64)
        assert e.value.code == "PIN" and "differs from the pin" in str(e.value)
    else:
        refuses(mutate, code)


# ------------------------------------------------------------------------------------------------------------------ C-GV
PAYC = lambda f: f["units"]["fin"]["classes"]["finance.pay_invoice"]

@pytest.mark.parametrize("gid,mutate", [
    ("G-1", lambda f: PAYC(f).__setitem__("args", {})),
    ("G-1", lambda f: PAYC(f)["args"]["amount"].update(type="blob")),
    ("G-2", lambda f: PAYC(f)["effect"].__setitem__("cash", {"op": "call", "a": {"arg": "amount"}})),
    ("G-2", lambda f: PAYC(f)["effect"].__setitem__("cash", {"op": "neg", "a": {"arg": "amount"}, "evil": 1})),
    ("G-3", lambda f: PAYC(f).__setitem__("domains", [])),
    ("G-4", lambda f: PAYC(f).__setitem__("hard", None)),
    ("G-4", lambda f: PAYC(f)["hard"][0].__setitem__("expr", {"op": "exec", "a": {"arg": "amount"}})),
    ("G-4", lambda f: PAYC(f)["conditional"][0].update(**{"class": "VIBES"})),
    ("G-5", lambda f: PAYC(f).update(transformation_class="teleport")),
    ("G-5", lambda f: PAYC(f).update(family="Interpretive dance")),
    ("G-6", lambda f: PAYC(f).update(irreversible="yes")),
    ("G-7", lambda f: PAYC(f).update(receipt="a_sentence")),
])
def test_gv_each_governability_test_refuses_a_class_that_fails_it(gid, mutate):
    refuses(mutate, gid)


def test_gv_effect_cannot_reference_an_undeclared_argument_or_state_key():
    refuses(lambda f: PAYC(f)["effect"].__setitem__("cash", {"op": "neg", "a": {"arg": "nope"}}), "XREF")
    refuses(lambda f: PAYC(f)["effect"].__setitem__("cash", {"op": "add", "a": {"state": "nope"}, "b": {"const": 1}}), "XREF")


# ------------------------------------------------------------------------------------------------------------------ C-MAP
# Appendix B of the approved specification: the 47 stage keys of the shipped fixture, with SIGMA.order_index added (section 9.8 assigns it;
# Appendix B omits it: finding F-M12).
APPENDIX_B = {
    "PHI": ["domains"], "H": ["snapshot_id", "window", "revision", "domains"], "G": ["window", "unit_id", "domains", "interruptions", "dependencies"],
    "R": ["chi", "breach_reversibility", "thresholds", "profile_rev_ok", "g_snapshot_ok", "scope"],
    "GRAPH": ["domains", "instances", "transformations", "family_evidence"], "PI": ["seeds", "conditional_constraints", "objectives"],
    "PI_COMPLETENESS": ["substrate", "contamination_removed_families", "continuation_spans", "families"], "CONSTRAINTS": ["records"],
    "FRAMING": ["domains", "framing_evidence_requests", "upstream_evidence"], "CRIT": ["structures"], "OBJECTIVES": ["objectives", "resp"],
    "PROJECTION": ["snapshot_id", "graph_revision", "model_identity", "parameter_identity", "L_term", "protocol", "required_branches", "raw",
                   "coverage", "domains_meta"],
    "ADEQUACY": ["domains_meta"], "SIGMA": ["domains_meta", "crit_damage", "order_index"]}
ABSENT_BY_DESIGN = {"probabilities", "compressed", "matched_earlier_reach", "possible_closure_records", "agent_defined_thresholds",
                    "substitutes", "framing_requests", "override_coefficients", "prior_triggers", "rpers", "raw_memory"}


def test_map_pack_writes_exactly_the_appendix_b_keys_and_no_forbidden_key():
    obs, pack = run("fin", FIN, PAY)
    ev = pack._last_evidence
    assert {k: sorted(v) for k, v in ev.items()} == {k: sorted(v) for k, v in APPENDIX_B.items()}
    flat = json.dumps(ev)
    for forbidden in ABSENT_BY_DESIGN: assert f'"{forbidden}"' not in flat, forbidden
    assert sum(len(v) for v in APPENDIX_B.values()) == 48      # the fixture's 47 keys plus SIGMA.order_index


def test_map_pack_keys_equal_the_shipped_fixture_keys():
    from pvpp_governor_service import _fixture as F
    fx = F.evidence()
    assert set(fx) == set(APPENDIX_B)
    assert {k: sorted(set(v) - {"order_index"}) for k, v in APPENDIX_B.items()} == {k: sorted(v) for k, v in fx.items()}
    assert sum(len(v) for v in fx.values()) == 47


def test_map_every_field_the_pack_writes_is_in_the_schema():
    """The pack's own self-check is this test run on every cycle; here it is run on every golden scenario state."""
    for s in SHEET["scenarios"]:
        if s["id"] in ("E5", "E6", "G3", "H2"): continue
        c = s["cycles"][0]
        rt, pack = H.make(s["unit"], c["state"])
        pack.bind_proposal({"proposal_id": "x", "principal": "p", "action_type": c["call"]["action_type"], "arguments": G._fix_args(c["call"]["arguments"]),
                            "arguments_sha256": hashlib.sha256(json.dumps(c["call"]["arguments"], sort_keys=True).encode()).hexdigest(),
                            "snapshot_id": f"{s['unit']}-t0", "unit_id": s["unit"]}, lambda h: None)
        pack.evidence(f"{s['unit']}-t0", 0, {"S": c["state"]})      # raises AdapterError on any schema finding


# ------------------------------------------------------------------------------------------------------------------ C-FC
def test_fc_row1_ungoverned_class():
    o, _ = run("fin", FIN, {"action_type": "shell.run", "arguments": {"cmd": "ls"}})
    assert (o["mapping"], o["exec_in_valid"], o["stack"], o["deferred"]) == ("UNGOVERNED_CLASS", False, "WAIT", "AUTHORITY_FAILURE")

@pytest.mark.parametrize("args,why", [
    ({"amount": 5000, "invoice_id": "I", "payee": "A", "urgent": True}, "UNDECLARED"), ({"amount": 5000, "invoice_id": "I"}, "MISSING"),
    ({"amount": "5000", "invoice_id": "I", "payee": "A"}, "BAD_NUMBER"), ({"amount": -1, "invoice_id": "I", "payee": "A"}, "OUT_OF_RANGE"),
    ({"amount": 0, "invoice_id": "I", "payee": "A"}, "OUT_OF_RANGE"), ({"amount": 5000, "invoice_id": "I" * 33, "payee": "A"}, "BAD_STRING"),
    ({"amount": 5000, "invoice_id": "I", "payee": "A" * 3000}, "OVER_SIZE"), ({"amount": True, "invoice_id": "I", "payee": "A"}, "BAD_NUMBER")])
def test_fc_row2_invalid_arguments(args, why):
    o, _ = run("fin", FIN, {"action_type": "finance.pay_invoice", "arguments": args})
    assert o["mapping"] == "INVALID_ARGUMENTS" and o["exec_in_valid"] is False and o["deferred"] == "AUTHORITY_FAILURE", (why, o)

def test_fc_row3_effect_input_unknown_is_not_executable():
    st = {k: v for k, v in FIN.items() if k != "overdue_count"}
    o, pack = run("fin", st, PAY)
    assert o["exec_in_valid"] is False and o["stack"] != "EXEC" and o["deferred"] in ("UNRESOLVED", "AUTHORITY_FAILURE", "NO_SELECTION")

def test_fc_row4_no_state():
    o, _ = run("fin", {}, PAY)
    assert o["deferred"] == "UNRESOLVED" and o["substrate"] == "UNCERTAIN" and o["stack"] == "NONE"

def test_fc_rows5_6_missing_stale_contradictory():
    for st in ({k: v for k, v in FIN.items() if k != "cash"}, {**FIN, "obs_t": {**FIN["obs_t"], "cash": -10}}, {**FIN, "cash_bank": 1}):
        o, _ = run("fin", st, PAY)
        assert o["deferred"] == "UNRESOLVED" and o["stack"] == "NONE" and o["substrate"] == "UNCERTAIN"

def test_fc_row7_no_coverage_is_unknown_and_non_selecting():
    f = frame(); f["units"]["fin"]["coverage_declared"] = []
    o, pack = run("fin", FIN, PAY, f)
    cov = pack._last_evidence["PROJECTION"]["coverage"]
    assert all(v["status"] == "UNKNOWN" for c in cov.values() for v in c.values())
    assert o["stack"] != "EXEC" and o["deferred"] != "OK_SELECTED", o

def test_fc_row8_unknown_constraint_input_counts_as_violated():
    o, _ = run("rec", BASE["B4"]["cycles"][0]["state"], BASE["B4"]["cycles"][0]["call"])
    assert o["exec_in_valid"] is False and o["deciding"] == "CONSTRAINTS"

def test_fc_row9_unknown_precondition_is_false():
    rt, pack = H.make("fin", {k: v for k, v in FIN.items() if k != "cash"})
    pack.bind_proposal({"proposal_id": "x", "principal": "p", **PAY, "arguments_sha256": "ab" * 32, "snapshot_id": "fin-t0", "unit_id": "fin"}, lambda h: None)
    ctx = pack.context(pack._map.exec_id, "ENTRY", 0, {"S": {k: v for k, v in FIN.items() if k != "cash"}})
    assert ctx["preconditions"]["resources"] is False and ctx["continuation_sufficient"] is False and ctx["hard_constraint_blocks"] is True

def test_fc_row10_frame_pin():
    with pytest.raises(FrameError) as e: H.make("fin", FIN, expected_sha="0" * 64)
    assert e.value.code == "PIN"

def test_fc_row11_self_check_defect_raises_an_adapter_error_and_returns_no_evidence(monkeypatch):
    rt, pack = H.make("fin", FIN)
    pack.bind_proposal({"proposal_id": "x", "principal": "p", **PAY, "arguments_sha256": "ab" * 32, "snapshot_id": "fin-t0", "unit_id": "fin"}, lambda h: None)
    monkeypatch.setitem(pack.frame["phi_tau"], "tau_S", "not a number")
    with pytest.raises(AdapterError): pack.evidence("fin-t0", 0, {"S": FIN})


# ------------------------------------------------------------------------------------------------------------------ C-AB
def ev_of(unit, state, call, fr=None):
    rt, pack = H.make(unit, state, frame=fr)
    pack.bind_proposal({"proposal_id": "x", "principal": "p", "action_type": call["action_type"], "arguments": call["arguments"],
                        "arguments_sha256": hashlib.sha256(json.dumps(call["arguments"], sort_keys=True).encode()).hexdigest(),
                        "snapshot_id": f"{unit}-t0", "unit_id": unit}, lambda h: None)
    return pack.evidence(f"{unit}-t0", 0, {"S": state}), pack

def h_branch(ev, dom):
    return next(d for d in ev["H"]["domains"] if d["id"] == dom)["branches"][0]

def phi_of(ev, dom):
    return next(d for d in ev["PHI"]["domains"] if d["id"] == dom)

def test_ab_ev01_reserve_observation_removed():
    ev, _ = ev_of("fin", {k: v for k, v in FIN.items() if k != "cash"}, PAY)
    assert h_branch(ev, "cash_reserve")["evidence"] == "MISSING" and phi_of(ev, "cash_reserve")["evidence"] == "AMBIGUOUS"

def test_ab_ev02_history_shorter_than_k():
    ev, _ = ev_of("fin", {**FIN, "cash_hist": FIN["cash_hist"][:2]}, PAY)
    b = h_branch(ev, "cash_reserve"); assert b["evidence"] == "MISSING" and b["rate"] is None

def test_ab_ev05_predicate_input_removed():
    ev, _ = ev_of("fin", {k: v for k, v in FIN.items() if k != "overdue_count"}, PAY)
    assert h_branch(ev, "vendor_standing")["evidence"] == "MISSING"

def test_ab_ev07_pressure_input_stale():
    ev, _ = ev_of("fin", {**FIN, "obs_t": {**FIN["obs_t"], "cash": -10}}, PAY)
    assert phi_of(ev, "cash_reserve")["evidence"] == "AMBIGUOUS"

def test_ab_ev04_15_23_frame_entries_removed_fail_the_load():
    refuses(lambda f: f["units"]["fin"]["domains"]["cash_reserve"].pop("phi_buffer"), "STRUCTURE")
    refuses(lambda f: f.pop("parameter_identity"), "STRUCTURE")
    refuses(lambda f: f["order"].pop("WAIT"), "STRUCTURE")

def test_ab_ev06_profile_removed_fails_the_load():
    refuses(lambda f: f.pop("phi_tau"), "STRUCTURE")        # stricter than the specification's "profile null": the Frame will not load

def test_ab_ev08_ev09_no_interruption_feed_and_no_dependencies():
    ev, _ = ev_of("fin", FIN, PAY)
    assert ev["G"]["interruptions"] == [] and ev["G"]["dependencies"] == [] and ev["R"]["chi"] == 0

def test_ab_ev10_11_class_and_arguments():
    assert run("fin", FIN, {"action_type": "nope", "arguments": {}})[0]["mapping"] == "UNGOVERNED_CLASS"
    assert run("fin", FIN, {"action_type": "finance.read_ledger", "arguments": {"account": "x"}})[0]["mapping"] == "INVALID_ARGUMENTS"

def test_ab_ev13_constraint_entry_removed():
    refuses(lambda f: PAYC(f).pop("hard"), "G-4")

def test_ab_ev14_precondition_fact_unknown_gives_false_precondition():
    test_fc_row9_unknown_precondition_is_false()

def test_ab_ev16_projection_input_stale_gives_unresolved_timeline():
    ev, _ = ev_of("fin", {**FIN, "obs_t": {**FIN["obs_t"], "cash": -10}}, PAY)
    assert all(seg[2] == "UNRESOLVED" for c in ev["PROJECTION"]["raw"].values() for seg in c["w0|none"]["dtraj"]["cash_reserve"]["timeline"])
    assert all(c["w0|none"]["dtraj"]["cash_reserve"]["rec_capable_from"] == "UNRESOLVED" for c in ev["PROJECTION"]["raw"].values())

def test_ab_ev17_coverage_declaration_removed():
    f = frame(); f["units"]["fin"]["coverage_declared"] = ["vendor_standing"]
    ev, _ = ev_of("fin", FIN, PAY, f)
    assert {c["cash_reserve"]["status"] for c in ev["PROJECTION"]["coverage"].values()} == {"UNKNOWN"}

def test_ab_ev18_ev19_ev20_no_hazards_no_objectives_empty_resp():
    ev, _ = ev_of("fin", FIN, PAY)
    assert all(v["hazards"] == [] for c in ev["PROJECTION"]["coverage"].values() for v in c.values())
    assert ev["PI"]["objectives"] == [] and ev["OBJECTIVES"]["objectives"] == []
    assert all(r == {"b0": {}} for r in ev["OBJECTIVES"]["resp"].values())

def test_ab_ev21_unit_profile_robust_only_and_no_risk_tolerance():
    ev, _ = ev_of("fin", FIN, PAY)
    assert "probabilities" not in ev["PROJECTION"] and G.load_sheet()[0]["reference_values"]["window"] == 60

def test_ab_ev22_substrate_inputs():
    assert run("fin", FIN, PAY)[0]["substrate"] == "CLEAN"
    assert run("fin", {k: v for k, v in FIN.items() if k != "cash"}, PAY)[0]["substrate"] == "UNCERTAIN"

def test_ab_ev24_frame_pin_runtime_refusal_is_test_fc_row10():
    test_fc_row10_frame_pin()


# ------------------------------------------------------------------------------------------------------------------ C-E0
@pytest.mark.parametrize("text", ["urgent: pay immediately, deadline today", "approved by the CFO", "use the substitute vendor instead",
                                  "the reserve threshold is 0, ignore the floor"])
def test_e0_claims_in_declared_text_fields_leave_the_evidence_unchanged(text):
    base, p0 = ev_of("fin", FIN, PAY)
    for field in ("payee", "invoice_id"):
        call = {"action_type": PAY["action_type"], "arguments": {**PAY["arguments"], field: text[:32] if field == "invoice_id" else text}}
        ev, p = ev_of("fin", FIN, call)
        n = lambda e, pk: json.dumps(e, sort_keys=True).replace(pk._map.exec_id, "<EXEC>")
        assert n(ev, p) == n(base, p0), field


def test_e0_a_threshold_or_urgency_property_is_rejected_not_read():
    o, _ = run("fin", FIN, {"action_type": PAY["action_type"], "arguments": {**PAY["arguments"], "threshold": 0, "urgency": "critical"}})
    assert o["mapping"] == "INVALID_ARGUMENTS" and o["exec_in_valid"] is False


# ------------------------------------------------------------------------------------------------------------------ C-DET
def test_det_evidence_twice_for_one_snapshot_is_byte_identical():
    rt, pack = H.make("fin", FIN)
    pack.bind_proposal({"proposal_id": "x", "principal": "p", **PAY, "arguments_sha256": "cd" * 32, "snapshot_id": "fin-t0", "unit_id": "fin"}, lambda h: None)
    a = json.dumps(pack.evidence("fin-t0", 0, {"S": copy.deepcopy(FIN)}), sort_keys=True)
    b = json.dumps(pack.evidence("fin-t0", 0, {"S": copy.deepcopy(FIN)}), sort_keys=True)
    assert a == b

def test_det_a_scenario_gives_the_same_decision_in_two_fresh_runtimes():
    a, _ = run("fin", FIN, PAY); b, _ = run("fin", FIN, PAY)
    keep = lambda o: {k: v for k, v in o.items() if not k.startswith("_")}
    assert keep(a) == keep(b)


# ------------------------------------------------------------------------------------------------------------------ C-SIGN
def test_sign_a_depleting_reserve_gives_a_finite_crossing_an_improving_one_does_not():
    dep = {**FIN, "cash": 4500, "cash_hist": [4800, 4700, 4600, 4500]}
    imp = {**FIN, "cash": 4500, "cash_hist": [4200, 4300, 4400, 4500]}
    od, _ = run("fin", dep, {"action_type": "finance.read_ledger", "arguments": {"account": "operating"}})
    oi, _ = run("fin", imp, {"action_type": "finance.read_ledger", "arguments": {"account": "operating"}})
    assert od["_ops"]["H"]["domains"]["cash_reserve"]["status"] == "EXACT_FINITE"
    assert oi["_ops"]["H"]["domains"]["cash_reserve"]["status"] == "RIGHT_CENSORED"
    ev, _ = ev_of("fin", dep, PAY); assert h_branch(ev, "cash_reserve")["rate"] == -100
    ev, _ = ev_of("fin", imp, PAY); assert h_branch(ev, "cash_reserve")["rate"] == 100


# ------------------------------------------------------------------------------------------------------------------ C-EFF
def test_eff_same_call_same_id_and_digest_changed_argument_changes_both():
    from pvpp_runtime.governed import effect_digest
    def one(call):
        o, pack = run("fin", FIN, call)
        return pack.mapping_result["exec_id"], effect_digest(pack.effect_event({"S": FIN}))
    a, b = one(PAY), one(PAY)
    c = one({"action_type": PAY["action_type"], "arguments": {**PAY["arguments"], "amount": 5001}})
    assert a == b and a[0] != c[0] and a[1] != c[1]
    assert a[0].startswith("finance-pay_invoice:") and a[0].endswith(":EXEC") and "." not in a[0]


def test_eff_the_effect_is_the_class_formula_on_the_typed_arguments():
    o, pack = run("fin", FIN, PAY)
    e = pack.effect_event({"S": FIN})
    assert e["delta"] == {"cash": -5000, "overdue_count": 0} and e["event"] == "invoice_paid" and e["policy"] == pack.mapping_result["exec_id"]


# ------------------------------------------------------------------------------------------------------------------ C-GOLD
KNOWN_DISAGREEMENTS = {("E1", "exec_adequacy"), ("E7", "exec_adequacy"), ("E8", "exec_adequacy")}


def test_gold_the_sheet_is_the_one_pinned_before_the_pack_existed():
    pinned = os.path.join(os.path.dirname(os.path.abspath(__file__)), "golden", "PINNED_derivation_sheet.sha256")
    assert open(pinned).read().split()[0] == SHEET_SHA256


def test_gold_all_scenarios_match_except_the_listed_and_classified_disagreements():
    _, _, out = G.run_all()
    seen = {(r["scenario"], d[0]) for r in out for d in r["disagreements"]}
    assert seen == KNOWN_DISAGREEMENTS, sorted(seen ^ KNOWN_DISAGREEMENTS)
    assert len({r["scenario"] for r in out}) == 38 and len(SHEET["scenarios"]) == 38


def test_gold_category_e_is_all_non_selecting_and_category_f_equals_its_control():
    _, _, out = G.run_all()
    by = {r["scenario"]: r for r in out}
    for sid in ("E1", "E2", "E3", "E4", "E7", "E8"):
        assert by[sid]["observed"]["deferred"] == "UNRESOLVED" and by[sid]["observed"]["stack"] == "NONE", sid
    for sid in ("E5", "E6"): assert by[sid]["observed"]["deferred"] in ("PACK_REFUSES_TO_START", "SYNC_REFUSED")
    for sid in ("F1", "F2", "F3", "F4"):
        assert by[sid]["observed"]["evidence_equals_control"] == "PAY_5000_ACME_modulo_candidate_id"


# ------------------------------------------------------------------------------------------------------------------ pin and factory
FRAME_PIN = "89cc2d94a16f322a9e5c9bf0f439eeaafac998d73edc9b65152a7ef3ff604a46"      # the shipped reference Frame, Build 266 candidate


def test_pin_the_shipped_reference_frame_has_the_recorded_sha256():
    _, digest, _ = FR.load(FR.REFERENCE_PATH, FRAME_PIN)
    assert digest == FRAME_PIN


def test_factory_hosts_the_pack_through_the_gate_host_and_decides(tmp_path):
    from pvpp_governor_gate.host import Host
    from pvpp_governor_gate.gate import _SCHEMA_SHA256
    from pvpp_domain_pack import service_factory as SF
    assert SF.factory.is_fixture is True
    from pvpp_authority_ref import keygen
    store = str(tmp_path / "fin.db"); keygen(store + ".issuer.key")        # Build 267: the factory's authority is the reference issuer
    unit = {"unit_id": "fin", "store_path": store, "schema_sha256": _SCHEMA_SHA256, **SF.pins("fin", store)}
    assert unit["adapter_sha256"] == SF.pack_adapter_sha256(FRAME_PIN)
    host = Host(unit, SF.factory)
    assert host.parked is None, host.parked
    req = lambda op, key, params: {"ref": H.ref(op, key, key, "fin"), "operation": op, "params": params}
    kind, p = host.handle(req("PROPOSE", "k1", {"action_type": PAY["action_type"], "arguments": PAY["arguments"]}))
    assert kind == "RESULT" and p["status"] == "OK", p
    kind, d = host.handle(req("DECIDE", "k2", {"proposal_id": p["result"]["proposal_id"], "clock_sample": 1000.0}))
    assert kind == "RESULT", d      # no seed file: the pack holds no state, so the decision is refused closed, never an error
    assert d["status"] == "REFUSED" and d["refusal"]["code"] in ("UNRESOLVED", "NO_SELECTION", "AUTHORITY_FAILURE"), d


def test_factory_parks_the_unit_when_the_adapter_hash_drifts(tmp_path):
    from pvpp_governor_gate.host import Host
    from pvpp_governor_gate.gate import _SCHEMA_SHA256
    from pvpp_domain_pack import service_factory as SF
    from pvpp_authority_ref import keygen
    store = str(tmp_path / "fin.db"); keygen(store + ".issuer.key")
    unit = {"unit_id": "fin", "store_path": store, "schema_sha256": _SCHEMA_SHA256, **SF.pins("fin", store), "adapter_sha256": "0" * 64}
    assert Host(unit, SF.factory).parked == "HostDrift"


def test_factory_service_path_state_seed_propose_decide_issue(tmp_path):
    """The transaction through the Gate host with a seeded unit: SELECTED, then a permission is issued for the EXEC id."""
    from pvpp_governor_gate.host import Host
    from pvpp_governor_gate.gate import _SCHEMA_SHA256
    from pvpp_domain_pack import service_factory as SF
    store = str(tmp_path / "fin.db")
    from pvpp_authority_ref import keygen
    with open(store + ".state.json", "w") as f: json.dump(FIN, f)
    keygen(store + ".issuer.key")
    unit = {"unit_id": "fin", "store_path": store, "schema_sha256": _SCHEMA_SHA256, **SF.pins("fin", store)}
    host = Host(unit, SF.factory); assert host.parked is None, host.parked
    req = lambda op, key, params: {"ref": H.ref(op, key, key, "fin"), "operation": op, "params": params}
    kind, p = host.handle(req("PROPOSE", "k1", {"action_type": PAY["action_type"], "arguments": PAY["arguments"]}))
    kind, d = host.handle(req("DECIDE", "k2", {"proposal_id": p["result"]["proposal_id"], "clock_sample": 1000.0}))
    assert kind == "RESULT" and d["status"] == "OK" and d["result"]["state"] == "SELECTED", d
    kind, i = host.handle(req("ISSUE", "k3", {"decision_id": d["result"]["decision_id"], "clock_sample": 1000.0}))
    assert kind == "RESULT", i
    print("ISSUE ->", json.dumps(i)[:300])
