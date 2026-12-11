"""V2.3.230 regressions: RD-229-01, de-escalation per condition (ℛ v0.7 §7 item 2).

Up to V2.3.229, ℛ required a certified h_G,cert above the level's threshold to leave every level, whatever condition had held
the prior regime. So a regime held by the precautionary floor, a pressure, a multiplicity, a breach or an interruption could
leave only when some domain had a certified exact-finite crossing beyond the threshold, and with every horizon censored (a
healthy agent, typed empty G) it never de-escalated. Found in the Asterion M15 adapter-completeness audit (7 Nov 2026); present
since V2.3.224. Lance ruled it a runtime defect on 7 November 2026.

Owner basis:
- ℛ §7 item 2: de-escalation needs current inputs showing that the lower-severity condition holds: for a horizon condition, a
  certified h_G,cert above the relevant threshold by more than δ_H^deesc; for a pressure, multiplicity or breach condition, its
  clearing under the current records; for leaving Stabilization for Mission, the precautionary floor no longer holding.
  Partial de-escalation is decided level by level (OB1-10).
- ℛ §11 conformance examples: "Prior Survival; h_G,ub now longer, h_G,cert absent" gives "No de-escalation on the horizon
  condition"; "Prior Survival; current mapping Mission; h_G,cert above τ_H^S + δ but not above τ_H^Stab + δ" gives
  Stabilization (partial de-escalation, recorded).
- ℛ §2: Rpers holds the prior regime and the persistence information the hysteresis rules need; §8: a contradictory record is
  INVALID (CORRUPT).

Disclosed reading: §7 item 2 does not name the interruption condition (X_c). Its clearing under the current records (χ = 0) is
treated like a pressure, multiplicity or breach condition, by the general rule that the lower-severity condition must hold.

Not changed (owner-level question O-1): a regime held by a horizon condition still cannot de-escalate when every domain is
censored, because h_G,cert is then typed absent and ℛ §4 forbids making one from a censor bound."""
import os, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "core"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import scenarios as S
from test_input_discipline import hin, hdom, gin_chain, rin, SCOPE
from pvpp_runtime import Runtime
from pvpp_runtime.core.common import run_guarded
from pvpp_runtime.core.r import r
from pvpp_runtime.core.stages import STAGES

ABSENT = object()


def _g(window=30, **branch):
    d = hdom(); d["branches"][0].update(branch)
    return STAGES["_raw_H_G"]({"H": hin(window=window, domains=[d]), "G": gin_chain(window=window)})["G"]


G_EMPTY = dict(rate=0)               # zero net change: RIGHT_CENSORED (H §6); G typed empty (G §5.4)
G_UNRESOLVED = dict(evidence="MISSING")
G_AT_20 = dict(rate=-0.5)            # reserve 10: exact crossing at 20, inside the window of 30
G_AT_5 = dict(rate=-2)               # exact crossing at 5


def _r(prior, holding=ABSENT, g=G_EMPTY, delta=0, window=30, prior_ub=None, scope=None, chi=0):
    R = rin(chi=chi); R["thresholds"]["delta_deesc"] = delta
    R["rpers"] = {"prior_regime": prior, "prior_h_G_ub": prior_ub, "scope": dict(SCOPE) if scope is None else scope}
    if holding is not ABSENT:
        R["rpers"]["holding"] = holding
    return run_guarded(r, {"G": _g(window, **g), "severity": {"food": "NONE"}, "R": R, "current_h_revision": 3})


# ---------------------------------------------------------------------------------------------------- the defect
def test_floor_held_stabilization_leaves_for_mission_when_the_floor_clears():
    """ℛ §7 item 2: leaving Stabilization for Mission needs the precautionary floor no longer holding. G typed empty: it does
    not hold. No certified horizon is needed (229 held Stabilization here)."""
    out = _r("Stabilization", ["Stab_d"])
    assert out["regime"] == "Mission" and out["de_escalation_supported"] is True and out["basis"] == ["MISSION"]
    assert out["de_escalation_levels"] == [{"level": "Stabilization", "held_by": ["Stab_d"],
                                            "test": "CLEARED_UNDER_CURRENT_RECORDS", "supported": True}]
    assert out["holding"] == []


def test_pressure_held_survival_leaves_when_the_pressure_clears():
    """ℛ §7 item 2: for a pressure condition, its clearing under the current records. Nothing held Stabilization."""
    out = _r("Survival", ["S_b"])
    assert out["regime"] == "Mission" and out["de_escalation_supported"] is True
    assert [(x["level"], x["held_by"], x["test"]) for x in out["de_escalation_levels"]] == [
        ("Survival", ["S_b"], "CLEARED_UNDER_CURRENT_RECORDS"), ("Stabilization", [], "CLEARED_UNDER_CURRENT_RECORDS")]


def test_multiplicity_and_breach_held_levels_leave_when_cleared():
    for holding in (["S_c", "Stab_c"], ["S_d"]):
        out = _r("Survival", holding)
        assert out["regime"] == "Mission" and out["holding"] == [], holding


def test_interruption_held_existential_leaves_when_chi_clears():
    """Disclosed reading (module docstring): χ = 0 now, so the interruption condition no longer holds."""
    out = _r("Existential", ["X_c"])
    assert out["regime"] == "Mission" and out["de_escalation_supported"] is True


# ---------------------------------------------------------------------------------------------------- horizon conditions
def test_horizon_held_stabilization_still_needs_a_certified_horizon():
    """ℛ §7 item 2 and §11 ("No de-escalation on the horizon condition"). This is O-1, unchanged by 230."""
    out = _r("Stabilization", ["Stab_a"])
    assert out["regime"] == "Stabilization" and "HYSTERESIS_HOLD" in out["basis"] and out["de_escalation_supported"] is False
    assert out["de_escalation_levels"] == [{"level": "Stabilization", "held_by": ["Stab_a"], "test": "CERTIFIED_HORIZON",
                                            "supported": False}]
    assert out["holding"] == ["Stab_a"]


def test_a_hold_never_forgets_what_held_it():
    """The holding record is carried through any number of holds: no leak after one cycle (the reason prior_h_G_ub alone was
    rejected as the fix)."""
    holding = ["Stab_a"]
    for _ in range(3):
        out = _r("Stabilization", holding)
        assert out["regime"] == "Stabilization" and "HYSTERESIS_HOLD" in out["basis"]
        holding = out["holding"]
    assert holding == ["Stab_a"]


def test_floor_and_horizon_together_need_the_horizon():
    out = _r("Stabilization", ["Stab_a", "Stab_d"])
    assert out["regime"] == "Stabilization" and out["holding"] == ["Stab_a", "Stab_d"]


def test_breach_cleared_and_horizon_held_stabilization_is_a_partial_deescalation():
    """ℛ §7 item 2 (level by level, OB1-10): Survival was held by a breach (cleared now), Stabilization by a horizon."""
    out = _r("Survival", ["S_d", "Stab_a"])
    assert out["regime"] == "Stabilization" and out["de_escalation_partial"] is True
    assert out["de_escalation_stopped_at"] == "Stabilization" and "PARTIAL_DEESCALATION" in out["basis"]
    assert out["holding"] == ["Stab_a"]


def test_conformance_example_partial_deescalation_on_the_horizon():
    """ℛ §11: prior Survival; current mapping Mission; h_G,cert above τ_H^S + δ but not above τ_H^Stab + δ: Stabilization,
    partial de-escalation, recorded. Window 60, crossing at 32, δ 5: 32 > 7 + 5 and 32 ≤ 30 + 5. Same with the holding not
    recorded (the pre-230 rule agrees for a horizon-held regime)."""
    for holding in (["S_a", "Stab_a"], ABSENT, None):
        out = _r("Survival", holding, g=dict(reserve=32, rate=-1), delta=5, window=60)
        assert out["h_G_cert"] == 32
        assert out["regime"] == "Stabilization" and out["de_escalation_partial"] is True, holding


def test_escalation_monotonicity_carries_the_holding():
    """§7 item 1 keeps the prior Survival; what held it is carried (S_a), with what holds now (Stab_a at h 20)."""
    out = _r("Survival", ["S_a", "Stab_a"], g=G_AT_20, prior_ub=1000)
    assert out["regime"] == "Survival" and "ESCALATION_MONOTONICITY" in out["basis"]
    assert out["holding"] == ["S_a", "Stab_a"]


# ---------------------------------------------------------------------------------------------------- the record
def test_holding_records_the_conditions_that_hold_now():
    assert _r(None, g=G_UNRESOLVED)["holding"] == ["Stab_d"]
    assert _r(None, g=G_AT_20)["holding"] == ["Stab_a"]
    assert _r(None, g=G_AT_5)["holding"] == ["S_a", "Stab_a"]
    assert _r(None)["holding"] == []


def test_unrecorded_holding_keeps_the_pre_230_rule():
    """RCF-230-01: absent or null = not recorded (a state written before 2.3.230): every level being left is treated as
    horizon-held. The floor-held case therefore behaves as on 229, and the unknown is carried, never invented."""
    for holding in (ABSENT, None):
        out = _r("Stabilization", holding)
        assert out["regime"] == "Stabilization" and "HYSTERESIS_HOLD" in out["basis"], holding
        assert out["de_escalation_levels"] == [{"level": "Stabilization", "held_by": None, "test": "CERTIFIED_HORIZON",
                                                "supported": False}]
        assert out["holding"] is None


def test_a_scope_change_ignores_the_prior_record():
    """ℛ §7 item 4: a different model scope makes the prior record incomparable; the current mapping applies."""
    out = _r("Stabilization", ["Stab_a"], scope=dict(SCOPE, model="M-0"))
    assert out["regime"] == "Mission" and "HYSTERESIS_HOLD" not in out["basis"] and out["holding"] == []


def test_a_contradictory_holding_record_is_corrupt():
    """ℛ §8: Rpers is ℛ's own record; one that contradicts the prior regime is INVALID (CORRUPT), never repaired."""
    for prior, holding in (("Stabilization", ["MISSION"]), ("Stabilization", ["HYSTERESIS_HOLD"]),
                           ("Stabilization", ["S_a", "Stab_a"]), ("Survival", ["Stab_d"]), (None, ["Stab_d"]),
                           ("Mission", ["Stab_a"])):
        out = _r(prior, holding)
        integ = out["integrity"]
        assert integ["stage"] == "R" and integ["kind"] == "CONTRADICTORY_RECORDS" and integ["field"] == "R.rpers.holding", (prior, holding)
    assert _r("Stabilization", ["UNKNOWN_LABEL"])["integrity"]["stage"] == "R"      # outside RegimeBasis: a type failure


# ---------------------------------------------------------------------------------------------------- end to end
def _ev(rate=-2, unresolved=False):
    e = S.evidence(rate=rate)
    if unresolved:
        e["H"]["domains"][0]["branches"][0]["evidence"] = "MISSING"
    return e


def _run(evs, **kw):
    rt = Runtime.from_scenario(S.scenario([S.cycle(evidence=e) for e in evs]), **kw)
    return rt, rt.run()


def test_runtime_floor_held_stabilization_returns_to_mission():
    """The Asterion shape: a precautionary member puts the unit in Stabilization; next cycle every domain is censored (typed
    empty G). 229: Stabilization for ever. 230: Mission, and the persisted holding record is empty."""
    rt, res = _run([_ev(unresolved=True), _ev(rate=0), _ev(rate=0)])
    assert [x["regime"] for x in res] == ["Stabilization", "Mission", "Mission"]
    assert rt.state["rpers"]["holding"] == [] and rt.state["rpers"]["prior_regime"] == "Mission"


def test_runtime_horizon_held_survival_still_holds_when_the_threat_clears():
    """O-1 (owner-level, not changed): the record carries S_a and Stab_a through the holds."""
    rt, res = _run([_ev(rate=-2), _ev(rate=0), _ev(rate=0)])
    assert [x["regime"] for x in res] == ["Survival", "Survival", "Survival"]
    assert rt.state["rpers"]["holding"] == ["S_a", "Stab_a"]


def test_runtime_replay_and_resume_with_the_holding_record(tmp_path):
    """Spec §§5, 7: the holding record is persisted state; replay reproduces every cycle, and a resumed run equals a
    continuous one."""
    evs = [_ev(unresolved=True), _ev(rate=0), _ev(rate=0)]
    _, cont = _run(evs)
    db = str(tmp_path / "run.sqlite")
    _run(evs, store=db)
    fresh = Runtime.open(db)
    for k in range(3):
        rep = fresh.replay(k)
        assert rep["decision"]["match"] is True and rep["transition"]["match"] is True, k
    db2 = str(tmp_path / "run2.sqlite")
    rt = Runtime.from_scenario(S.scenario([S.cycle(evidence=e) for e in evs]), store=db2)
    rt.run_cycle()
    rt2 = Runtime.from_scenario(S.scenario([S.cycle(evidence=e) for e in evs]), store=db2, resume=True)
    r1 = rt2.run_cycle()
    assert rt2.state["rpers"]["holding"] == [] and r1["regime"] == "Mission"
    assert r1["decision_hash"] == cont[1]["decision_hash"]
