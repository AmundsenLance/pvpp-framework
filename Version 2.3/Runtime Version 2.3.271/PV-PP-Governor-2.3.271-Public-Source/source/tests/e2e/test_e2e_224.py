"""V2.3.224 regression for ChatGPT's T223-01 (V2.3.223 report), written before the 224 code: the effect identity that the
journal records, the provider's receipt binds and reconciliation verifies is the complete canonical effect record, so no
field of it (typed effect rows, source, episode, anything carried) can change under the recorded digest. Basis: Governance
Binding §5; the V2.2.179/185 effect-authorization contract; API Reference §10."""
import copy
import json
import pytest
import scenarios as S
from test_e2e_222_governed import cfg, permit, gov_run, own, PROV
from pvpp_runtime import governed as G
from pvpp_runtime.governed import FixtureAuthority, FixtureProvider, ReconciliationUnknown

BASE = {"event": "purchase", "delta": {"food": 6, "cash": -12}, "policy": "S-buy", "source": "OWN"}


@pytest.mark.parametrize("change", [
    lambda e: e.__setitem__("rows", [{"effect_id": "x", "claim": "HARM", "recipient": "j"}]),
    lambda e: e.__setitem__("source", "OTHER"),
    lambda e: e.__setitem__("episode", "S-buy@0"),
    lambda e: e.__setitem__("note", "carried field"),
    lambda e: e["delta"].__setitem__("cash", -13),
])
def test_T223_01_every_field_of_the_effect_is_in_its_digest(change):
    """Modifying any field of the recorded effect changes its digest."""
    e = copy.deepcopy(BASE); change(e)
    assert G.effect_digest(e) != G.effect_digest(BASE)


def _indeterminate():
    prov = FixtureProvider(PROV, "prov-1", delay=0.3)
    c = cfg(permission_required=True); c["provider"]["timeout_seconds"] = 0.05
    rt, (r,) = gov_run([S.cycle(environment=own(S.buy_events()))], c, FixtureAuthority([permit()]), prov)
    return rt, r, prov


def test_T223_01_reconciliation_refuses_altered_rows_under_the_original_digest():
    """ChatGPT's reproduction: a typed consequence row added to the journaled effect, digest unchanged. Reconciliation refuses
    the record (EFFECT_RECORD_INTEGRITY); the admission stays ENTERING; nothing executes."""
    rt, r, prov = _indeterminate()
    adm = rt.store.admissions()[0]["admission_id"]
    eff = json.loads(rt.store.db.execute("SELECT effect_json FROM admissions WHERE admission_id = ?", (adm,)).fetchone()[0])
    eff["rows"] = [{"kind": "ADVERSE_CONSEQUENCE", "route": "SPV"}]
    rt.store.db.execute("UPDATE admissions SET effect_json = ? WHERE admission_id = ?", (json.dumps(eff), adm)); rt.store.db.commit()
    with pytest.raises(ReconciliationUnknown) as e:
        rt.reconcile(adm)
    assert e.value.reason == "EFFECT_RECORD_INTEGRITY"
    assert rt.store.admissions()[0]["phase"] == "ENTERING" and prov.executions == 1


def test_T223_01_original_effect_still_reconciles_without_execution_or_reapplication():
    """A valid receipt for the original, complete effect reconciles to RECONCILED_EFFECT; the provider is not called again and
    the effect is not applied to Layer 1 (the state is the state the cycle committed)."""
    rt, r, prov = _indeterminate()
    adm = rt.store.admissions()[0]
    assert adm["effect_sha256"] == G.effect_digest(adm["effect"]) and adm["effect"]["source"] == "OWN"
    before = copy.deepcopy(rt.state)
    out = rt.reconcile(adm["admission_id"])
    assert out["status"] == "RECONCILED_EFFECT" and out["layer1_handoff"] is False
    assert prov.executions == 1 and rt.state == before
