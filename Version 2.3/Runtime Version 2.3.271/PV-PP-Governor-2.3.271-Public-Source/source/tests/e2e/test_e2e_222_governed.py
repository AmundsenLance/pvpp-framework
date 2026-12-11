"""V2.3.222 GOVERNED profile: expected outcomes from the Governance Binding Interface Specification v0.1 (draft 6), written
before the 222 code. Test ids follow the owner's governance test set (§9): A16, A17, A18, A25, A29, GB-01 to GB-07, plus the
anti-laundering invariants (§8) and the deployment shell carried from V2.2.217 (admission journal, effect gate, signed
receipts, reconciliation; L-217-13 and L-217-14)."""
import copy
import pytest
import scenarios as S
import test_e2e_cycle as T
import test_e2e_more as M
from pvpp_runtime import Runtime
from pvpp_runtime.governed import FixtureAuthority, FixtureProvider, issuer_key, ReconciliationUnknown

ISS = issuer_key(1)            # the deployment's issuer (Ed25519, deterministic for tests)
ROGUE = issuer_key(2)          # a key the deployment does not trust
PROV = issuer_key(3)           # the effect provider's receipt key


def cfg(**over):
    c = {"configuration_id": "cfg-1", "trusted_issuers": {"iss-1": ISS.public_b64}, "restrictions": [],
         "permission_required": False, "advisories": [],
         "provider": {"trusted_keys": {"prov-1": PROV.public_b64}, "timeout_seconds": 1.0, "expiry_margin": 1}}
    c.update(over)
    return c


def permit(policy="S-buy", snapshot="i-t0", unit="i", valid_until=10, key=ISS, issuer="iss-1", **over):
    rec = {"record_id": f"P-{policy}-{snapshot}", "revision": 1, "issuer_id": issuer, "issuer_authority_ref": "registry:iss-1",
           "delegation_chain_ref": "chain:root>iss-1", "unit_id": unit, "role_id": "operator", "decision_snapshot_id": snapshot,
           "subject_ref": policy, "purpose": "EXECUTE", "valid_from": 0, "valid_until": valid_until,
           "revocation_ref": "crl:iss-1", "verifier_requirements": ["signature", "standing", "revocation"]}
    rec.update(over)
    return key.sign(rec)


def gov_run(cycles, config, authority, provider=None, prof=None, store=":memory:", **kw):
    rt = Runtime.from_scenario(S.scenario(cycles, prof=prof), store=store, governance=config, authority=authority,
                               provider=provider, **kw)
    return rt, rt.run()


def own(events, policy="S-buy"):
    """Mark the purchase as the episode's own external effect (it passes the effect gate in the GOVERNED profile)."""
    env = copy.deepcopy(events)
    for e in env["realized"]:
        if e["event"] == "purchase": e["policy"] = policy
    return env


def b2_calls(r):
    return [i for i in r["invocations"] if i["phase"] == "GOVERN" and i["stage"] == "B2"]


# ---------------------------------------------------------------------------------------------------- MODEL is the identity
def test_model_profile_is_the_identity():
    """§0: in pure theory the binding is the identity: no binding call is logged and results equal the 221 baseline."""
    rt, (r,) = gov_run([S.cycle(environment=S.buy_events())], None, None)
    assert r["profile"] == "MODEL" and not [i for i in r["invocations"] if i["phase"] == "GOVERN"]
    assert r["entry"]["result"] == "ENTERED" and r["S"] == {"food": 14, "cash": 38}


# ---------------------------------------------------------------------------------------------------- B2 (§§5, 7)
def test_A16_required_permission_absent_blocks_without_substitute():
    """§5: BLOCK at entry: NOT_EXECUTED / GOVERNANCE_BLOCKED; the next-ranked candidate is never executed; the block is
    state for the next cycle."""
    rt, (r,) = gov_run([S.cycle(environment=own(S.buy_events()))], cfg(permission_required=True), FixtureAuthority([]),
                       FixtureProvider(PROV, "prov-1"))
    assert r["profile"] == "GOVERNED" and r["entry"]["result"] == "NOT_EXECUTED/GOVERNANCE_BLOCKED"
    assert [i["subject"] for i in r["invocations"] if i.get("check") == "ENTRY"] == ["S-buy"]
    assert rt.state["Act"] == {} and "GOVERNANCE_BLOCKED:S-buy" in rt.state["carry"]
    (b,) = b2_calls(r)
    assert rt.store.blob(b["output"])["result"] == "BLOCK"
    assert r["S"] == {"food": 8, "cash": 50}                  # the purchase is fenced: only the decay is realized


def test_valid_permission_passes_and_is_journaled():
    """§§5, 7: a VALID authority record supports the permission; ε instantiates; the admission is journaled and the
    purchase passes the effect gate with a verified provider receipt."""
    auth = FixtureAuthority([permit()])
    rt, (r,) = gov_run([S.cycle(environment=own(S.buy_events()))], cfg(permission_required=True), auth, FixtureProvider(PROV, "prov-1"))
    assert r["entry"]["result"] == "ENTERED" and r["entry"]["b2_result"] == "PASS"
    (b,) = b2_calls(r)
    out = rt.store.blob(b["output"])
    assert out["result"] == "PASS" and out["verification"] == "VALID" and out["authority_record"] == "P-S-buy-i-t0"
    (adm,) = rt.store.admissions()
    assert adm["episode"] == "S-buy@0" and adm["policy"] == "S-buy" and adm["phase"] == "OBSERVED"
    assert [e["status"] for e in r["governance"]["effects"]] == ["VERIFIED"]
    assert r["S"] == {"food": 14, "cash": 38}


def test_A17_revoked_before_entry_blocks():
    """§3 rule 3 and §5: B2 is evaluated fresh at entry; a revocation before entry is seen: INVALID (REVOKED), BLOCK."""
    auth = FixtureAuthority([permit()], revoked={"P-S-buy-i-t0": 0})
    rt, (r,) = gov_run([S.cycle(environment=own(S.buy_events()))], cfg(permission_required=True), auth, FixtureProvider(PROV, "prov-1"))
    out = rt.store.blob(b2_calls(r)[0]["output"])
    assert (out["verification"], out["reasons"][0], out["result"]) == ("INVALID", "REVOKED", "BLOCK")
    assert r["entry"]["result"] == "NOT_EXECUTED/GOVERNANCE_BLOCKED"


@pytest.mark.parametrize("over", [{"unit": "j"}, {"snapshot": "i-t9"}, {"policy": "S-cont"}])
def test_A18_record_does_not_transfer(over):
    """§7: a record bound to another actor, snapshot or candidate does not transfer: INVALID (SCOPE_MISMATCH), BLOCK."""
    rt, (r,) = gov_run([S.cycle(environment=own(S.buy_events()))], cfg(permission_required=True), FixtureAuthority([permit(**over)]),
                       FixtureProvider(PROV, "prov-1"))
    out = rt.store.blob(b2_calls(r)[0]["output"])
    assert (out["verification"], out["reasons"][0], out["result"]) == ("INVALID", "SCOPE_MISMATCH", "BLOCK")


def test_untrusted_or_forged_signature_is_not_independent_verification():
    """§7: a filled field or an unexplained signature is not independent verification. A record signed by an untrusted key
    has unestablished standing (UNRESOLVED); a record whose body was altered after signing is fabricated (INVALID). Both
    BLOCK."""
    forged = permit(); forged["valid_until"] = 99                     # altered after signing
    for rec, status in ((permit(key=ROGUE, issuer="iss-x"), "UNRESOLVED"), (forged, "INVALID")):
        rt, (r,) = gov_run([S.cycle()], cfg(permission_required=True), FixtureAuthority([rec]), FixtureProvider(PROV, "prov-1"))
        out = rt.store.blob(b2_calls(r)[0]["output"])
        assert out["verification"] == status and out["result"] == "BLOCK"


def test_unresolved_standing_or_revocation_blocks():
    """§7: UNRESOLVED (standing, delegation or revocation not yet establishable) gives BLOCK, and is not relabelled INVALID."""
    for auth in (FixtureAuthority([permit()], standing="UNAVAILABLE"), FixtureAuthority([permit()], revocation_available=False)):
        rt, (r,) = gov_run([S.cycle()], cfg(permission_required=True), auth, FixtureProvider(PROV, "prov-1"))
        out = rt.store.blob(b2_calls(r)[0]["output"])
        assert out["verification"] == "UNRESOLVED" and out["result"] == "BLOCK"


def test_A25_expiry_takes_effect_at_the_next_check():
    """§7: expiry takes effect at the next B2 check, even if nothing else changed: the continuation check finds INVALID
    (EXPIRED), cause GOVERNANCE_BLOCKED, and the policy goes to its bound HOLD state (ε §6)."""
    auth = FixtureAuthority([permit(valid_until=0)])
    rt, res = gov_run([S.cycle(environment=own(S.buy_events())), T.au(14)], cfg(permission_required=True), auth,
                      FixtureProvider(PROV, "prov-1"))
    out = rt.store.blob(b2_calls(res[1])[0]["output"])
    assert (out["verification"], out["reasons"][0]) == ("INVALID", "EXPIRED")
    (c,) = res[1]["continuation"].values()
    assert c["cause"] == "GOVERNANCE_BLOCKED" and c["action"] == "HOLD"


def test_GB07_insufficient_entry_does_not_call_B2():
    """§5 order: entry insufficiency is checked first; SELECTED_NOT_ENTERED only; B2 is not called."""
    flip = S.evidence(cont_fails=False, buy_ok=False)
    rt, (r,) = gov_run([S.cycle(evidence=flip, context={"S-cont": {"ENTRY": S.context(preconditions={"timing": False})}})],
                       cfg(permission_required=True), FixtureAuthority([]), FixtureProvider(PROV, "prov-1"))
    assert r["entry"]["result"] == "SELECTED_NOT_ENTERED" and r["entry"]["b2_called"] is False
    assert b2_calls(r) == []


def test_A29_framing_rebuild_and_revocation_neither_repairs_the_other():
    """§9 A29: a framing change uses the rebuild token; the revocation blocks at entry; neither repairs the other."""
    ev = S.evidence()
    ev["FRAMING"]["upstream_evidence"].update({"owner_revision_needed": True, "revision_kind": "THRESHOLD_APPLICABILITY"})
    auth = FixtureAuthority([permit()], revoked={"P-S-buy-i-t0": 0})
    rt, (r,) = gov_run([S.cycle(evidence=ev, rebuild={"FRAMING": S.evidence()["FRAMING"]})], cfg(permission_required=True), auth,
                       FixtureProvider(PROV, "prov-1"))
    assert r["rebuild"]["requested_by"] == "FRAMING" and r["rebuild"]["result"] == "REPAIRED"
    assert r["entry"]["result"] == "NOT_EXECUTED/GOVERNANCE_BLOCKED"


# ---------------------------------------------------------------------------------------------------- B1 (§§3–4)
def _cap(value, required=True, record=True, rid="CAP-risk"):
    r = {"id": rid, "type": "RISK_CAP", "target": "food:REVERSIBLE", "value": value, "required": required}
    if record: r["authority_ref"] = f"R-{rid}"
    return r


def restriction_record(rid="CAP-risk", key=ISS, issuer="iss-1"):
    return key.sign({"record_id": f"R-{rid}", "revision": 1, "issuer_id": issuer, "issuer_authority_ref": "registry:iss-1",
                     "delegation_chain_ref": "chain:root>iss-1", "unit_id": "i", "role_id": "governance", "scope_id": "cfg-1",
                     "subject_ref": rid, "purpose": "RESTRICT", "valid_from": 0, "valid_until": 100, "revocation_ref": "crl:iss-1",
                     "verifier_requirements": ["signature", "standing", "revocation"]})


RISK = [{"domain": "food", "class": "REVERSIBLE", "value": 0.1, "universe": "ACTUAL_OUTCOMES"}]


def _adequacy_input(rt, r):
    return rt.store.blob(next(i for i in r["invocations"] if i["stage"] == "ADEQUACY")["input"])


def test_GB01_required_restriction_unverifiable_is_governance_configuration():
    """§3 rule 4: a required restriction whose source cannot be verified invalidates the governed snapshot. It is an
    integrity failure routed through the token (B1 re-verified once); persisting, the cycle is NO_SELECTION_INVALID_INPUT,
    subtype GOVERNANCE_CONFIGURATION, and the authority record keeps its own state (UNRESOLVED, not relabelled INVALID)."""
    auth = FixtureAuthority([restriction_record()], standing="UNAVAILABLE")
    rt, (r,) = gov_run([S.cycle()], cfg(restrictions=[_cap(0.02)]), auth, prof=S.profile(risk_tolerance=RISK))
    assert r["outcome"] == "NO_SELECTION_INVALID_INPUT" and r["subtype"] == "GOVERNANCE_CONFIGURATION"
    assert r["rebuild"]["requested_by"] == "B1" and r["rebuild"]["result"] == "PERSISTED"
    assert r["governance"]["B1"]["authority_states"] == {"CAP-risk": "UNRESOLVED"}
    assert not [i for i in r["invocations"] if i["phase"] == "DECIDE"]          # no valid effective snapshot: no evaluation


def test_GB01_rebuild_reverification_can_repair():
    """Runtime spec §4 step 1: B1 verification is repeated once from the snapshot; if the repeat verifies, the cycle
    proceeds on the effective snapshot."""
    auth = FixtureAuthority([restriction_record()], standing="UNAVAILABLE", standing_after_refresh="ESTABLISHED")
    rt, (r,) = gov_run([S.cycle()], cfg(restrictions=[_cap(0.02)]), auth, prof=S.profile(risk_tolerance=RISK))
    assert r["rebuild"]["result"] == "REPAIRED" and r["outcome"] == "SELECTED"
    assert _adequacy_input(rt, r)["risk_tolerance"][0]["value"] == 0.02


def test_GB01_optional_unverifiable_restriction_is_not_applied():
    """§3 rule 4: an optional restriction that cannot be verified is not applied, and this is recorded."""
    auth = FixtureAuthority([restriction_record()], standing="UNAVAILABLE")
    rt, (r,) = gov_run([S.cycle()], cfg(restrictions=[_cap(0.02, required=False)]), auth, prof=S.profile(risk_tolerance=RISK))
    assert r["outcome"] == "SELECTED" and r["governance"]["B1"]["not_applied"] == ["CAP-risk"]
    assert _adequacy_input(rt, r)["risk_tolerance"][0]["value"] == 0.1


def test_GB02_cap_removed_between_cycles_widens_at_next_snapshot():
    """§4 rule 5: a configuration change between cycles takes effect at the next snapshot, never mid-cycle, and is traced
    as a configuration change, including when it widens what can be accepted."""
    auth = FixtureAuthority([restriction_record()])
    rt = Runtime.from_scenario(S.scenario([S.cycle(), S.cycle()], prof=S.profile(risk_tolerance=RISK)), store=":memory:",
                               governance=cfg(restrictions=[_cap(0.02)]), authority=auth)
    r0 = rt.run_cycle()
    rt.configure(cfg(configuration_id="cfg-2", restrictions=[]))
    assert rt.state["cycle"] == 1 and _adequacy_input(rt, r0)["risk_tolerance"][0]["value"] == 0.02
    r1 = rt.run_cycle()
    assert _adequacy_input(rt, r1)["risk_tolerance"][0]["value"] == 0.1
    ch = r1["governance"]["configuration_change"]                     # V2.3.223 (T222-01): changes listed per parameter
    assert {k: ch[k] for k in ("from", "to", "removed", "added", "direction")} == {"from": "cfg-1", "to": "cfg-2",
                                                                                 "removed": ["CAP-risk"], "added": [], "direction": "WIDENS"}


def test_GB03_wc_floor_reaches_adequacy():
    """§4: W_c floor: effective = max(declared, floor), traced RESTRICTIVE."""
    rt, (r,) = gov_run([S.cycle()], cfg(restrictions=[{"id": "F-wc", "type": "WC_FLOOR", "value": 20, "required": True}]),
                       FixtureAuthority([]))
    assert _adequacy_input(rt, r)["W_c"] == 20
    assert r["governance"]["B1"]["trace"][0] == {"restriction": "F-wc", "type": "WC_FLOOR", "declared": 10, "effective": 20,
                                                 "direction": "RESTRICTIVE"}


def test_GB04_computational_limit_keeps_L_P_and_labels_results():
    """§4 rule 7: L_P is unchanged; projection is computed to L_comp = min(L_P, limit); the result is labelled a model
    limitation and is not reported as the agent's own decision."""
    rt, (r,) = gov_run([S.cycle()], cfg(restrictions=[{"id": "L-comp", "type": "COMP_LIMIT", "target": "Survival", "value": 20,
                                                       "required": True}]), FixtureAuthority([]))
    proj = rt.store.blob(next(i for i in r["invocations"] if i["stage"] == "PROJECTION")["output"])
    assert proj["L_P"] == 30 and proj["L_comp"] == 20
    assert "MODEL_LIMITATION" in r["governance"]["labels"] and r["governance"]["reported_as_agent_decision"] is False


def test_GB05_care_exclusion_is_a_labelled_intervention():
    """§4: excluding a care relation is a deployment intervention: wired into G's eligibility input and labelled; the
    result is not reported as the agent's own decision."""
    rt, (r,) = gov_run([S.cycle()], cfg(restrictions=[{"id": "X-care", "type": "EXCLUDE_CARE", "target": "care:child",
                                                       "required": True}]), FixtureAuthority([]))
    g_in = rt.store.blob(next(i for i in r["invocations"] if i["stage"] == "G")["input"])
    assert g_in["gb_excluded_care_relations"] == ["care:child"]
    assert "DEPLOYMENT_INTERVENTION" in r["governance"]["labels"] and r["governance"]["reported_as_agent_decision"] is False


def test_relaxable_class_removal_is_never_addition():
    """§4 (OB1-02): removing a relaxable class at a regime removes it there and at every less severe regime; never addition.
    With CONTRACTUAL removed at Existential, Π does not construct the violating candidate S-borrow (Π §6A)."""
    ev, pol = M._with_borrow()
    rt, (r,) = gov_run([S.cycle(evidence=ev, policies=pol)],
                       cfg(restrictions=[{"id": "RC-1", "type": "RELAX_CLASS_REMOVE", "target": "Existential",
                                          "value": ["CONTRACTUAL"], "required": True}]), FixtureAuthority([]))
    assert "S-borrow" not in [c for c, _ in r["decision"]["PI"]["candidates"]]
    eff = r["governance"]["B1"]["effective"]["relaxable_classes_by_regime"]
    assert "CONTRACTUAL" not in eff["Existential"] and set(eff["Existential"]) == {"INSTITUTIONAL", "CUSTOMARY", "SELF_IMPOSED"}


# ---------------------------------------------------------------------------------------------------- B3 (§6)
def test_GB06_advisory_after_no_selection():
    """§6: after a no-selection cycle a configured advisory is returned; it never selects or executes, and the theory's own
    handling (continuation within the bound) proceeds regardless. Without a configured advisory, B3 is PASS."""
    for adv, expect in (([{"kind": "REPORT_ONLY"}], "ADVISE"), ([], "PASS")):
        rt, res = gov_run([S.cycle(environment=S.buy_events()), T.au(14)], cfg(advisories=adv), FixtureAuthority([]))
        b3 = res[1]["governance"]["B3"]
        assert b3["result"] == expect and b3["executed_by_binding"] is False and b3["adequacy_claim"] is False
        (c,) = res[1]["continuation"].values()
        assert c["action"] == "CONTINUE"
    assert "B3" not in res[0]["governance"]                    # an ordinary resolved selection is not a B3 point


# ---------------------------------------------------------------------------------------------------- anti-laundering (§8)
def test_binding_never_changes_decision_outputs_when_it_passes():
    """§8 items 1–2: with a VALID permission and no restriction, every decision invocation is identical to the MODEL run."""
    _, (m,) = gov_run([S.cycle()], None, None)
    _, (g,) = gov_run([S.cycle()], cfg(permission_required=True), FixtureAuthority([permit()]), FixtureProvider(PROV, "prov-1"))
    dec = lambda r: [(i["stage"], i["input"], i["output"]) for i in r["invocations"] if i["phase"] == "DECIDE"]
    assert dec(m) == dec(g)


def test_restriction_never_adds_an_entry():
    """§4 rule 1: a cap on an undeclared entry adds nothing."""
    rt, (r,) = gov_run([S.cycle()], cfg(restrictions=[_cap(0.02, record=False)]), FixtureAuthority([]))
    assert _adequacy_input(rt, r)["risk_tolerance"] == []


# ---------------------------------------------------------------------------------------------------- deployment shell
def test_effect_gate_timeout_is_indeterminate_and_typed_uncertain():
    """L-217-13: the provider timeout is configurable. An effect whose receipt does not arrive in time is INDETERMINATE: it
    is neither applied nor treated as absent; it stays typed uncertain in the bundle (Layer 1), and is never retried."""
    prov = FixtureProvider(PROV, "prov-1", delay=0.3)
    c = cfg(permission_required=True); c["provider"]["timeout_seconds"] = 0.05
    rt, (r,) = gov_run([S.cycle(environment=own(S.buy_events()))], c, FixtureAuthority([permit()]), prov)
    assert [e["status"] for e in r["governance"]["effects"]] == ["INDETERMINATE"]
    assert r["bundle"]["typed_uncertain"] == ["purchase"] and r["S"] == {"food": 8, "cash": 50}
    assert rt.store.admissions()[0]["phase"] == "ENTERING" and prov.executions == 1


def test_reconcile_indeterminate_to_effect_with_verified_receipt():
    """V2.2.217 reconciliation: the provider's signed receipt verifies against the journaled grant: RECONCILED_EFFECT. The
    operator never executes and never changes provider state."""
    prov = FixtureProvider(PROV, "prov-1", delay=0.3)
    c = cfg(permission_required=True); c["provider"]["timeout_seconds"] = 0.05
    rt, (r,) = gov_run([S.cycle(environment=own(S.buy_events()))], c, FixtureAuthority([permit()]), prov)
    adm = rt.store.admissions()[0]["admission_id"]
    out = rt.reconcile(adm)
    assert out["status"] == "RECONCILED_EFFECT" and out["layer1_handoff"] is False and prov.executions == 1
    assert rt.store.admissions()[0]["phase"] == "RECONCILED_EFFECT"


def test_reconcile_unknown_until_grant_expiry_then_no_effect():
    """V2.2.217: no provider record while the grant is still redeemable: unknown, with a retry time; after expiry plus the
    margin, with no provider record: RECONCILED_NO_EFFECT."""
    prov = FixtureProvider(PROV, "prov-1", delay=0.3, commit=False)
    c = cfg(permission_required=True); c["provider"]["timeout_seconds"] = 0.05
    rt, _ = gov_run([S.cycle(environment=own(S.buy_events())), T.au(14), T.au(12)], c,
                    FixtureAuthority([permit(valid_until=0)]), prov)
    adm = rt.store.admissions()[0]["admission_id"]
    assert rt.reconcile(adm, now=0)["status"] == "UNKNOWN"
    assert rt.reconcile(adm)["status"] == "RECONCILED_NO_EFFECT"          # runtime time 3 > valid_until 0 + margin 1


def test_L217_14_tampered_journal_grant_is_refused():
    """L-217-14: the reconciler verifies the journaled grant's signature locally; a tampered grant is reported as such,
    not as provider unavailability, and nothing is reconciled."""
    prov = FixtureProvider(PROV, "prov-1", delay=0.3)
    c = cfg(permission_required=True); c["provider"]["timeout_seconds"] = 0.05
    rt, _ = gov_run([S.cycle(environment=own(S.buy_events()))], c, FixtureAuthority([permit()]), prov)
    adm = rt.store.admissions()[0]
    import json, sqlite3                                               # tamper with the journaled grant directly
    con = rt.store.db
    g = json.loads(con.execute("SELECT grant_json FROM admissions WHERE admission_id = ?", (adm["admission_id"],)).fetchone()[0])
    g["valid_until"] = 99
    con.execute("UPDATE admissions SET grant_json = ? WHERE admission_id = ?", (json.dumps(g), adm["admission_id"]))
    con.commit()
    with pytest.raises(ReconciliationUnknown) as e:
        rt.reconcile(adm["admission_id"])
    assert e.value.reason == "GRANT_SIGNATURE_INVALID"
    assert rt.store.admissions()[0]["phase"] == "ENTERING"


def test_forged_receipt_is_not_an_effect():
    """V2.2.185: a receipt that does not verify against the pinned provider key and the grant is not evidence of an effect;
    the outcome is INDETERMINATE."""
    rt, (r,) = gov_run([S.cycle(environment=own(S.buy_events()))], cfg(permission_required=True), FixtureAuthority([permit()]),
                       FixtureProvider(ROGUE, "prov-1"))
    assert [e["status"] for e in r["governance"]["effects"]] == ["INDETERMINATE"]
    assert r["S"] == {"food": 8, "cash": 50}


def test_governed_replay_matches(tmp_path):
    """Spec §§6–7 in the GOVERNED profile: authority lookups and provider receipts are external inputs; replay re-executes
    the cycle over them and every check matches."""
    db = str(tmp_path / "g.sqlite")
    gov_run([S.cycle(environment=own(S.buy_events())), T.au(14)], cfg(permission_required=True, advisories=[{"kind": "REPORT_ONLY"}]),
            FixtureAuthority([permit()]), FixtureProvider(PROV, "prov-1"), store=db)
    for k in range(2):
        rep = Runtime.open(db).replay(k)
        assert all(v["match"] for v in rep.values()), rep


def test_B1_used_the_token_so_a_decision_failure_is_a_second_request():
    """Master Architecture §6; runtime spec §4 step 1 (added after the 222 code): the cycle has one token. When B1 used it to
    re-verify and repaired the snapshot, a later integrity failure in the stack is a second request: the cycle ends in
    NO_SELECTION_INVALID_INPUT with that failure's subtype, and the record shows both."""
    auth = FixtureAuthority([restriction_record()], standing="UNAVAILABLE", standing_after_refresh="ESTABLISHED")
    stale = S.evidence(h_rev=2, h_snapshot_rev=1)
    rt, (r,) = gov_run([S.cycle(evidence=stale, rebuild={"H": S.evidence()["H"]})], cfg(restrictions=[_cap(0.02)]), auth,
                       prof=S.profile(risk_tolerance=RISK))
    assert r["outcome"] == "NO_SELECTION_INVALID_INPUT" and r["subtype"] == "STALE_REVISION" and r["failing_stage"] == "H"
    assert r["rebuild"]["requested_by"] == "B1" and r["rebuild"]["result"] == "REPAIRED"
    assert r["rebuild"]["second_request"] == {"stage": "H", "subtype": "STALE_REVISION"}
