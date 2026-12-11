"""V2.3.220 regression for ChatGPT's T219-01 (V2.3.219 targeted report): every state-dependent external invocation records an
immutable reference to the exact state view it received, and replay verifies the reconstructed view against that reference
before accepting the recorded output (Runtime spec §§6–7). Written before the 220 code."""
import json
import sqlite3
import scenarios as S
import test_e2e_cycle as T
from pvpp_runtime import Runtime

STATEFUL = ("evidence", "refresh", "context", "derive_avs", "realize")


def _external(rt, r, method):
    return [rt.store.blob(e["input"]) for e in r["invocations"] if e["phase"] == "EXTERNAL" and e["stage"] == method]


def test_T219_01_state_argument_is_recorded():
    """ChatGPT's reproduction: two runs that differ only in the initial state give different recorded inputs for the
    state-dependent calls, and each recorded reference resolves to the exact view passed."""
    recs = []
    for food in (8, 50):
        rt = Runtime.from_scenario(S.scenario([S.cycle(environment=S.buy_events())], S={"food": food, "cash": 50}), store=":memory:")
        r = rt.run_cycle()
        ev, (rz,) = _external(rt, r, "evidence"), _external(rt, r, "realize")
        assert "state" in ev[0] and "state" in rz
        view = rt.store.blob(rz["state"])
        assert view["S"] == {"food": food, "cash": 50} and view["t"] == 0
        recs.append((ev[0], rz))
    assert recs[0][0] != recs[1][0] and recs[0][1] != recs[1][1]


def test_T219_01_every_state_dependent_call_carries_its_reference(tmp_path):
    """Every logged call of a state-dependent method (evidence, refresh, context, derive_avs, realize) holds a state
    reference that resolves in the store."""
    stale = S.evidence(h_rev=2, h_snapshot_rev=1)
    rt = Runtime.from_scenario(S.scenario([S.cycle(evidence=stale, rebuild={"H": S.evidence()["H"]}, environment=S.buy_events()),
                                           T.au(14)]), store=str(tmp_path / "r.sqlite"))
    seen = set()
    for r in rt.run():
        for e in r["invocations"]:
            if e["phase"] == "EXTERNAL" and e["stage"] in STATEFUL:
                ref = rt.store.blob(e["input"])["state"]
                assert isinstance(rt.store.blob(ref), dict)
                seen.add(e["stage"])
    assert {"evidence", "refresh", "context", "realize"} <= seen


def test_T219_01_replay_rejects_a_mismatched_state(tmp_path):
    """Replay reconstructs the state view from the stored pre-state; if it does not match the recorded reference, the recorded
    external output is not accepted and re-execution fails."""
    db = str(tmp_path / "r.sqlite")
    Runtime.from_scenario(S.scenario([S.cycle(environment=S.buy_events())]), store=db).run()
    assert Runtime.open(db).replay(0)["reexecution"]["match"] is True
    con = sqlite3.connect(db)
    pre = json.loads(con.execute("SELECT body FROM state WHERE idx = -1").fetchone()[0])
    pre["S"]["food"] = 11
    con.execute("UPDATE state SET body = ? WHERE idx = -1", (json.dumps(pre, sort_keys=True, separators=(",", ":")),))
    con.commit(); con.close()
    rep = Runtime.open(db).replay(0)
    assert rep["reexecution"]["match"] is False
    assert any("state" in d for d in rep["reexecution"]["differences"])
