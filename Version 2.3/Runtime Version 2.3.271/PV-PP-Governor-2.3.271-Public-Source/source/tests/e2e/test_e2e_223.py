"""V2.3.223 regressions for ChatGPT's V2.3.222 findings (T222-01, T222-02) and its qualified rulings on G-5 and G-6, written
before the 223 code. Owner basis: Governance Binding §4 (parameter-specific directions; rule 5, configuration changes traced
with their direction) and §5 (execution permission), and the V2.2.179/185/217 shell contract (one grant, one effect; a receipt
is evidence of the effect only when it binds the recorded effect)."""
import copy
import json
import pytest
import scenarios as S
import test_e2e_cycle as T
from test_e2e_222_governed import cfg, permit, gov_run, own, PROV, ISS
from pvpp_runtime import Runtime
from pvpp_runtime import governed as G
from pvpp_runtime.governed import FixtureAuthority, FixtureProvider, ReconciliationUnknown


def _c(cid, *restrictions, **over):
    return {**cfg(configuration_id=cid, restrictions=list(restrictions)), **over}


def _r(rid, typ, value, target=None, required=True):
    r = {"id": rid, "type": typ, "value": value, "required": required}
    if target is not None: r["target"] = target
    return r


# ---------------------------------------------------------------------------------------------------- T222-01
@pytest.mark.parametrize("prev,cur,direction", [
    # ChatGPT's reproduction: the same id, a tighter staleness cap
    ((_r("r", "STALENESS_CAP", 10),), (_r("r", "STALENESS_CAP", 1),), "NARROWS"),
    ((_r("r", "STALENESS_CAP", 1),), (_r("r", "STALENESS_CAP", 10),), "WIDENS"),
    ((_r("r", "RISK_CAP", 0.1, "food:REVERSIBLE"),), (_r("r", "RISK_CAP", 0.02, "food:REVERSIBLE"),), "NARROWS"),
    ((_r("w", "WC_FLOOR", 10),), (_r("w", "WC_FLOOR", 20),), "NARROWS"),                 # a higher floor is restrictive
    ((_r("w", "WC_FLOOR", 20),), (_r("w", "WC_FLOOR", 10),), "WIDENS"),
    ((_r("a", "STALENESS_CAP", 5),), (_r("b", "STALENESS_CAP", 5),), "UNCHANGED"),        # a renamed id changes nothing
    ((_r("r", "STALENESS_CAP", 10), _r("w", "WC_FLOOR", 20)),
     (_r("r", "STALENESS_CAP", 1), _r("w", "WC_FLOOR", 10)), "MIXED"),                      # one tighter, one looser
    ((), (_r("r", "STALENESS_CAP", 5),), "NARROWS"),                                       # a cap added
    ((_r("r", "STALENESS_CAP", 5),), (), "WIDENS"),                                        # a cap removed
    ((_r("d", "DEPTH_FLOOR", 40, "Survival"),), (_r("d", "DEPTH_FLOOR", 50, "Survival"),), "NOT_MONOTONE"),
    ((_r("rc", "RELAX_CLASS_REMOVE", ["CONTRACTUAL"], "Existential"),),
     (_r("rc", "RELAX_CLASS_REMOVE", ["CONTRACTUAL", "CUSTOMARY"], "Existential"),), "NARROWS"),
    ((_r("r", "STALENESS_CAP", 5, required=False),), (_r("r", "STALENESS_CAP", 5, required=True),), "NARROWS"),
])
def test_T222_01_direction_from_effective_parameters(prev, cur, direction):
    """GB §4 and rule 5: the direction of a configuration change is the change in what can be accepted, parameter by
    parameter, by each parameter's own direction (caps restrict downward, floors upward, class removals by inclusion; the
    planning-depth floor is not claimed monotone). Restriction ids carry no meaning."""
    out = G.config_change(_c("cfg-a", *prev), _c("cfg-b", *cur))
    assert out["direction"] == direction
    if direction != "UNCHANGED":
        assert out["changes"] and all("parameter" in c and "direction" in c for c in out["changes"])


def test_T222_01_permission_requirement_change_is_directional():
    """GB §5: requiring a permission narrows what can execute; dropping the requirement widens it."""
    assert G.config_change(_c("a"), _c("b", permission_required=True))["direction"] == "NARROWS"
    assert G.config_change(_c("a", permission_required=True), _c("b"))["direction"] == "WIDENS"


def test_T222_01_runtime_traces_a_tightened_cap_under_the_same_id():
    """§4 rule 5 through the runtime: tightening an existing cap between cycles is traced NARROWS at the next snapshot."""
    rt = Runtime.from_scenario(S.scenario([S.cycle(), S.cycle()]), store=":memory:",
                               governance=_c("cfg-1", _r("r", "STALENESS_CAP", 10)), authority=FixtureAuthority([]))
    rt.run_cycle()
    rt.configure(_c("cfg-2", _r("r", "STALENESS_CAP", 1)))
    r1 = rt.run_cycle()
    ch = r1["governance"]["configuration_change"]
    assert ch["direction"] == "NARROWS" and ch["changes"] == [{"parameter": ["STALENESS_CAP", None], "from": 10, "to": 1,
                                                                 "direction": "NARROWS"}]


# ---------------------------------------------------------------------------------------------------- T222-02
def _indeterminate(provider):
    c = cfg(permission_required=True); c["provider"]["timeout_seconds"] = 0.05
    rt, (r,) = gov_run([S.cycle(environment=own(S.buy_events()))], c, FixtureAuthority([permit()]), provider)
    return rt, r


def test_T222_02_intended_effect_is_journaled_before_the_provider_call():
    """V2.2.179/185 contract: the effect the admission is used for is recorded in the journal, by digest and content, when the
    admission moves to ENTERING, before the provider is called."""
    rt, r = _indeterminate(FixtureProvider(PROV, "prov-1", delay=0.3))
    (adm,) = rt.store.admissions()
    assert adm["phase"] == "ENTERING" and adm["effect"]["event"] == "purchase"
    assert adm["effect_sha256"] == G.effect_digest(adm["effect"])


def test_T222_02_receipt_for_a_different_effect_is_not_reconciled():
    """ChatGPT's reproduction: a correctly signed receipt with the right admission and grant but another effect's digest is
    not evidence of the recorded effect. Reconciliation refuses it; nothing changes."""
    other = {"event": "deposit", "delta": {"cash": 5000}, "policy": "S-buy"}
    rt, r = _indeterminate(FixtureProvider(PROV, "prov-1", delay=0.3, lookup_receipt_for=other))
    adm = rt.store.admissions()[0]["admission_id"]
    with pytest.raises(ReconciliationUnknown) as e:
        rt.reconcile(adm)
    assert e.value.reason == "PROVIDER_RECEIPT_FAILED_VERIFICATION"
    assert rt.store.admissions()[0]["phase"] == "ENTERING"


def test_T222_02_effect_identity_not_recorded_is_never_reconciled_as_effect():
    """If the intended effect cannot be established from the journal, reconciliation is unresolved: never RECONCILED_EFFECT."""
    rt, r = _indeterminate(FixtureProvider(PROV, "prov-1", delay=0.3))
    adm = rt.store.admissions()[0]["admission_id"]
    rt.store.db.execute("UPDATE admissions SET effect_json = NULL WHERE admission_id = ?", (adm,)); rt.store.db.commit()
    out = rt.reconcile(adm)
    assert out["status"] == "UNKNOWN" and out["basis"] == "EFFECT_IDENTITY_NOT_RECORDED"


def test_T222_02_altered_effect_record_is_refused():
    """The journaled effect must still match its recorded digest; an altered record is refused."""
    rt, r = _indeterminate(FixtureProvider(PROV, "prov-1", delay=0.3))
    adm = rt.store.admissions()[0]["admission_id"]
    eff = json.loads(rt.store.db.execute("SELECT effect_json FROM admissions WHERE admission_id = ?", (adm,)).fetchone()[0])
    eff["delta"]["cash"] = 9999
    rt.store.db.execute("UPDATE admissions SET effect_json = ? WHERE admission_id = ?", (json.dumps(eff), adm)); rt.store.db.commit()
    with pytest.raises(ReconciliationUnknown) as e:
        rt.reconcile(adm)
    assert e.value.reason == "EFFECT_RECORD_INTEGRITY"


def test_one_admission_one_effect():
    """V2.2.179: a grant authorizes one action. A second own effect under the same admission is refused, not executed."""
    env = own(S.buy_events())
    env["realized"].append({"event": "purchase2", "delta": {"food": 6, "cash": -12}, "source": "OWN", "policy": "S-buy"})
    rt, (r,) = gov_run([S.cycle(environment=env)], cfg(permission_required=True), FixtureAuthority([permit()]),
                       FixtureProvider(PROV, "prov-1"))
    assert [e["status"] for e in r["governance"]["effects"]] == ["VERIFIED", "REFUSED_ADMISSION_CONSUMED"]
    assert r["S"] == {"food": 14, "cash": 38}


# ---------------------------------------------------------------------------------------------------- G-5
def test_G5_effect_naming_an_unadmitted_episode_is_refused():
    """G-5 (qualified): the policy name triggers the gate, but the event must belong to an admitted episode."""
    env = own(S.buy_events())
    env["realized"][1]["episode"] = "S-buy@9"
    rt, (r,) = gov_run([S.cycle(environment=env)], cfg(permission_required=True), FixtureAuthority([permit()]),
                       FixtureProvider(PROV, "prov-1"))
    assert [e["status"] for e in r["governance"]["effects"]] == ["REFUSED_NO_ADMISSION"]


def test_G5_two_admitted_episodes_of_one_policy_need_the_episode_named():
    """G-5 (qualified): when two episodes of the same policy hold admissions this cycle (an active episode continuing and a
    new one entered), an effect naming only the policy is ambiguous and refused; naming the episode resolves it."""
    auth = FixtureAuthority([permit(snapshot="i-t0"), permit(snapshot="i-t1")])
    env1 = own(S.buy_events())
    env1["realized"].append({"event": "restock", "delta": {"food": 1}, "source": "OWN", "policy": "S-buy", "episode": "S-buy@1"})
    rt, res = gov_run([S.cycle(environment=own(S.buy_events())), S.cycle(environment=env1)], cfg(permission_required=True),
                      auth, FixtureProvider(PROV, "prov-1"))
    r = res[1]
    assert r["entry"]["result"] == "ENTERED" and sorted(r["governance"]["admissions"]) == ["i:S-buy@0:1:CONTINUATION", "i:S-buy@1:1:ENTRY"]
    assert [(e["event"], e["status"]) for e in r["governance"]["effects"]] == [("purchase", "REFUSED_AMBIGUOUS_EPISODE"),
                                                                              ("restock", "VERIFIED")]
