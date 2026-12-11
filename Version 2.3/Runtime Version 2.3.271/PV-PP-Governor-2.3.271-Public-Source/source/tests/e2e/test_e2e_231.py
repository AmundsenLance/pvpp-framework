"""V2.3.231 regressions: T230-01, the holding record of RD-229-01 (ℛ v0.7 §7 item 2).

ChatGPT's test of V2.3.230 (REVISE, 7 November 2026) found that ℛ accepted an incomplete horizon-holding record (T230-01).
Claude's review found that 230 also writes such records itself:
- Sequence A: a horizon-held Survival, held through a cycle whose mapping is Stabilization by the floor, lost Stab_a. A later
  certified h_G,cert above τ_H^S + δ but not above τ_H^Stab + δ then gave Mission. ℛ §11 gives Stabilization, as 229 did.
- Sequence B: a horizon label at the level of the current mapping was dropped, so an uncertified horizon threat was forgotten
  after one floor-mapped cycle. 230 gave Mission; 229 held Stabilization.
Lance's ruling (7 November 2026): a horizon condition stays on record until a certified horizon clears it, even through a cycle
where another condition holds that level.

Rules implemented in 231:
1. Closure: every record ℛ writes is closed under X_a ⇒ S_a ⇒ Stab_a (τ_H^X < τ_H^S < τ_H^Stab, ℛ §5).
2. Persistence: a horizon label at or below the resulting regime is kept until h_G,cert exceeds its level's threshold by more
   than δ_H^deesc, or the scope changes (§7 item 4). Labels at levels held above the current mapping are kept, as in 230.
   Non-horizon labels at other levels are kept only while they hold now.
3. Integrity (ℛ §8): a supplied record that is not closed, or (same scope) that lacks the horizon label the persisted prior
   h_G,ub proves, is CORRUPT.
4. An unrecorded holding (absent or null) stays unknown until the regime returns to Mission or the scope changes."""
import os, random, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "core"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import scenarios as S
from test_input_discipline import hin, hdom, gin_chain, rin, SCOPE
from pvpp_runtime import Runtime
from pvpp_runtime.core.common import run_guarded
from pvpp_runtime.core.r import r
from pvpp_runtime.core.stages import STAGES

ABSENT = object()


def _g(window=60, **branch):
    d = hdom(); d["branches"][0].update(branch)
    return STAGES["_raw_H_G"]({"H": hin(window=window, domains=[d]), "G": gin_chain(window=window)})["G"]


def _r(prior, holding=ABSENT, g=None, sev="NONE", delta=5, window=60, prior_ub=None, scope=None):
    R = rin(); R["thresholds"]["delta_deesc"] = delta
    if prior is not ABSENT:
        R["rpers"] = {"prior_regime": prior, "prior_h_G_ub": prior_ub, "scope": dict(SCOPE) if scope is None else scope}
        if holding is not ABSENT:
            R["rpers"]["holding"] = holding
    return run_guarded(r, {"G": _g(window, **(g or dict(rate=0))), "severity": {"food": sev}, "R": R, "current_h_revision": 3})


def _chain(steps, delta=5, window=60):
    """Run ℛ cycle after cycle, feeding each output into the next Rpers exactly as Runtime does (api.py step 11)."""
    prior, outs = ABSENT, []
    for g, sev in steps:
        if prior is ABSENT:
            o = _r(ABSENT, g=g, sev=sev, delta=delta, window=window)
        else:
            o = _r(prior[0], prior[2], g=g, sev=sev, delta=delta, window=window, prior_ub=prior[1])
        assert "integrity" not in o, o.get("integrity")
        outs.append(o); prior = (o["regime"], o["h_G_ub"], o["holding"])
    return outs


AT = lambda t: dict(reserve=t, rate=-1)      # exact crossing at t
UNRESOLVED = dict(evidence="MISSING")
CENSORED = dict(rate=0)


# ---------------------------------------------------------------------------------------------------- the two sequences
def test_sequence_a_a_hold_through_a_floor_cycle_keeps_the_implied_horizon():
    """ℛ §11: prior Survival (horizon), certified 32 > 7 + 5 but not > 30 + 5: Stabilization (230: Mission)."""
    o = _chain([(AT(5), "NONE"), (UNRESOLVED, "NONE"), (AT(32), "NONE")])
    assert [x["regime"] for x in o] == ["Survival", "Survival", "Stabilization"]
    assert o[1]["holding"] == ["S_a", "Stab_a", "Stab_d"]
    assert o[2]["de_escalation_partial"] is True and o[2]["holding"] == ["Stab_a", "Stab_d"]


def test_sequence_b_an_uncertified_horizon_survives_a_cycle_at_the_mapping():
    """Lance's ruling: the horizon threat that held Stabilization is not forgotten when the floor holds that level for a cycle
    (230: Mission at cycle 3)."""
    o = _chain([(AT(20), "SURVIVAL"), (UNRESOLVED, "NONE"), (CENSORED, "NONE")])
    assert [x["regime"] for x in o] == ["Survival", "Stabilization", "Stabilization"]
    assert o[1]["holding"] == ["Stab_a", "Stab_d"]
    assert "HYSTERESIS_HOLD" in o[2]["basis"] and o[2]["holding"] == ["Stab_a", "Stab_d"]


def test_a_certified_horizon_clears_the_persisting_label():
    o = _chain([(AT(20), "SURVIVAL"), (UNRESOLVED, "NONE"), (AT(40), "NONE")])
    assert [x["regime"] for x in o] == ["Survival", "Stabilization", "Mission"] and o[2]["holding"] == []


def test_the_floor_alone_still_clears():
    """RD-229-01 unchanged: a level held only by the floor is left when the floor clears."""
    o = _chain([(UNRESOLVED, "NONE"), (CENSORED, "NONE")])
    assert [x["regime"] for x in o] == ["Stabilization", "Mission"]


# ---------------------------------------------------------------------------------------------------- integrity (T230-01)
def test_chatgpt_minimized_case_is_corrupt():
    """T230-01: prior Survival, prior h_G,ub 5, holding [S_a] (Stab_a missing), certified 32. 230 returned Mission."""
    out = _r("Survival", ["S_a"], g=AT(32), prior_ub=5)
    assert out["integrity"]["kind"] == "CONTRADICTORY_RECORDS" and out["integrity"]["field"] == "R.rpers.holding"
    ok = _r("Survival", ["S_a", "Stab_a"], g=AT(32), prior_ub=5)
    assert ok["regime"] == "Stabilization" and ok["de_escalation_partial"] is True


def test_an_unclosed_record_is_corrupt():
    for prior, holding in (("Existential", ["X_a"]), ("Existential", ["X_a", "S_a"]), ("Existential", ["X_a", "Stab_a"]),
                           ("Survival", ["S_a", "S_b"])):
        assert _r(prior, holding)["integrity"]["field"] == "R.rpers.holding", (prior, holding)
    assert "integrity" not in _r("Existential", ["X_a", "S_a", "Stab_a"])


def test_a_record_contradicting_the_prior_horizon_is_corrupt():
    """Same scope: prior h_G,ub 20 ≤ τ_H^Stab proves Stab_a held at the prior cycle."""
    assert _r("Stabilization", ["Stab_d"], prior_ub=20)["integrity"]["field"] == "R.rpers.holding"
    assert _r("Survival", ["S_b"], prior_ub=5)["integrity"]["field"] == "R.rpers.holding"
    assert "integrity" not in _r("Stabilization", ["Stab_a", "Stab_d"], prior_ub=20)
    assert "integrity" not in _r("Stabilization", ["Stab_d"], prior_ub=40)                 # 40 > 30: no horizon label due
    # another scope: the prior values are incomparable (§7 item 4), so nothing is checked against them
    assert "integrity" not in _r("Stabilization", ["Stab_d"], prior_ub=20, scope=dict(SCOPE, model="M-0"))


def test_valid_sparse_non_horizon_records_stay_valid():
    for prior, holding in (("Survival", ["S_b"]), ("Survival", ["S_c"]), ("Survival", ["S_d"]), ("Existential", ["X_c"]),
                           ("Existential", ["X_d"]), ("Stabilization", ["Stab_b"]), ("Stabilization", ["Stab_d"])):
        assert "integrity" not in _r(prior, holding), (prior, holding)


# ---------------------------------------------------------------------------------------------------- unknown records
def test_an_unrecorded_holding_stays_unknown_until_mission():
    held = _r("Stabilization", None, g=UNRESOLVED)            # mapping Stabilization: still unknown, never invented
    assert held["regime"] == "Stabilization" and held["holding"] is None
    hold = _r("Stabilization", ABSENT)                         # pre-230 rule: certified horizon needed; none
    assert hold["regime"] == "Stabilization" and hold["holding"] is None
    out = _r("Stabilization", None, g=AT(40))                  # 40 > 30 + 5: certified, Mission
    assert out["regime"] == "Mission" and out["holding"] == []
    assert _r("Stabilization", None, scope=dict(SCOPE, model="M-0"))["holding"] == []   # scope change: fresh record


# ---------------------------------------------------------------------------------------------------- end to end
def _ev(reserve=10, rate=-2, unresolved=False):
    e = S.evidence(reserve=reserve, rate=rate)
    e["H"]["window"] = 60; e["G"]["window"] = 60; e["R"]["thresholds"]["delta_deesc"] = 5
    if unresolved:
        e["H"]["domains"][0]["branches"][0]["evidence"] = "MISSING"
    return e


def test_runtime_sequence_a_with_store_replay_and_resume(tmp_path):
    evs = [_ev(reserve=10, rate=-2), _ev(unresolved=True), _ev(reserve=32, rate=-1)]
    rt = Runtime.from_scenario(S.scenario([S.cycle(evidence=e) for e in evs]))
    assert [x["regime"] for x in rt.run()] == ["Survival", "Survival", "Stabilization"]
    db = str(tmp_path / "a.sqlite")
    rt = Runtime.from_scenario(S.scenario([S.cycle(evidence=e) for e in evs]), store=db)
    rt.run_cycle(); rt.run_cycle()
    rt2 = Runtime.from_scenario(S.scenario([S.cycle(evidence=e) for e in evs]), store=db, resume=True)
    assert rt2.state["rpers"]["holding"] == ["S_a", "Stab_a", "Stab_d"]
    assert rt2.run_cycle()["regime"] == "Stabilization"
    fresh = Runtime.open(db)
    for k in range(3):
        rep = fresh.replay(k)
        assert rep["decision"]["match"] is True and rep["transition"]["match"] is True, k


# ---------------------------------------------------------------------------------------------------- property
def _closed(h):
    s = set(h)
    return ("X_a" not in s or {"S_a", "Stab_a"} <= s) and ("S_a" not in s or "Stab_a" in s)


def test_every_record_r_writes_passes_its_own_integrity_check():
    """Generated histories (seeded): crossings at 3–45, unresolved, censored; severity NONE, STABILIZATION, SURVIVAL. Every
    written record is closed, is accepted when fed back, and keeps every horizon label until a certified h_G,cert above its
    level's threshold by more than δ (or Mission). 400 histories × 6 cycles."""
    rng = random.Random(231)
    T = {"Existential": 2, "Survival": 7, "Stabilization": 30}
    lvl = {"X_a": "Existential", "S_a": "Survival", "Stab_a": "Stabilization"}
    for _ in range(400):
        steps = []
        for _ in range(6):
            kind = rng.choice(["at", "at", "unres", "cens"])
            g = AT(rng.randint(3, 45)) if kind == "at" else (UNRESOLVED if kind == "unres" else CENSORED)
            steps.append((g, rng.choice(["NONE", "NONE", "STABILIZATION", "SURVIVAL"])))
        outs = _chain(steps)
        for prev, cur in zip(outs, outs[1:]):
            assert _closed(cur["holding"])
            for k in ("X_a", "S_a", "Stab_a"):
                if k in prev["holding"] and k not in cur["holding"]:          # removed only by its certified test
                    hc = cur["h_G_cert"]
                    assert hc is not None and hc > T[lvl[k]] + 5, (k, prev, cur)
