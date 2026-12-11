"""V2.3.226 regressions for ChatGPT's T225-01 (V2.3.225 hostile test report v1.0, HIGH): resuming a GOVERNED run with the
governance configuration omitted ran the next cycle in the MODEL profile, untraced, under the same run_id, and a blocked
action executed. Related, found in the developer's check of T225-01: configure(None), and adding governance part-way
through a run, were not traced as configuration changes. Basis: Governance Binding §4 rule 5 (a configuration change
between cycles takes effect at the next snapshot and is traced, including when it widens what can be accepted). Written
before the 226 code."""
import sqlite3

import pytest
import scenarios as S
from test_e2e_222_governed import cfg, own, PROV
from test_e2e_225 import _rows
from pvpp_runtime import Runtime
from pvpp_runtime.governed import FixtureAuthority, FixtureProvider

TABLES = ("run", "cycles", "state", "cycle_runs", "admissions", "blobs")


def _sc(n=3):
    return S.scenario([S.cycle(environment=own(S.buy_events())) for _ in range(n)])


def _gov(**over):
    """GOVERNED with a required permission and no grant: an own purchase is blocked (the reviewer's reproduction)."""
    return dict(governance=cfg(permission_required=True, **over), authority=FixtureAuthority([]),
                provider=FixtureProvider(PROV, "prov-1"))


def _blocked_run(tmp_path, n=1):
    path = str(tmp_path / "gov.sqlite")
    rt = Runtime.from_scenario(_sc(), store=path, **_gov())
    for _ in range(n):
        r = rt.run_cycle()
        assert r["profile"] == "GOVERNED" and r["entry"]["result"] == "NOT_EXECUTED/GOVERNANCE_BLOCKED"
    return path


def _snapshot(path):
    return {t: _rows(path, t) for t in TABLES}


# ------------------------------------------------------------------ resume must continue the applied configuration
def test_T225_01_resume_without_governance_on_a_governed_run_is_refused(tmp_path):
    path = _blocked_run(tmp_path)
    before = _snapshot(path)
    with pytest.raises(ValueError, match="GOVERNED"):
        Runtime.from_scenario(_sc(), store=path, resume=True)
    assert _snapshot(path) == before


def test_T225_01_resume_with_a_different_configuration_is_refused(tmp_path):
    path = _blocked_run(tmp_path)
    before = _snapshot(path)
    with pytest.raises(ValueError, match="differs"):
        Runtime.from_scenario(_sc(), store=path, resume=True, **_gov(configuration_id="cfg-2"))
    assert _snapshot(path) == before


def test_T225_01_resume_with_governance_on_a_model_run_is_refused(tmp_path):
    path = str(tmp_path / "model.sqlite")
    Runtime.from_scenario(_sc(), store=path).run_cycle()
    before = _snapshot(path)
    with pytest.raises(ValueError, match="MODEL"):
        Runtime.from_scenario(_sc(), store=path, resume=True, **_gov())
    assert _snapshot(path) == before


def test_T225_01_a_correct_restart_stays_blocked_and_replays(tmp_path):
    path = _blocked_run(tmp_path)
    run_id = Runtime.open(path).run_id
    rt = Runtime.from_scenario(_sc(), store=path, resume=True, **_gov())
    r = rt.run_cycle()
    assert r["profile"] == "GOVERNED" and r["entry"]["result"] == "NOT_EXECUTED/GOVERNANCE_BLOCKED"
    assert r["governance"]["configuration_change"] is None and r["S"] == {"cash": 50, "food": 6}
    o = Runtime.open(path)
    assert o.run_id == run_id and o.store.meta("profile_kind") == "GOVERNED"
    assert o.store.meta("governance_applied")["configuration_id"] == "cfg-1"
    for i in (0, 1):
        assert all(c["match"] for c in o.replay(i).values()), i


# ------------------------------------------------------------------ every change of profile is traced (GB §4 rule 5)
def test_T225_01_removing_governance_is_traced_as_widening(tmp_path):
    path = _blocked_run(tmp_path)
    rt = Runtime.from_scenario(_sc(), store=path, resume=True, **_gov())
    rt.configure(None)
    r1 = rt.run_cycle()
    assert r1["profile"] == "MODEL" and r1["entry"]["result"] == "ENTERED"
    g = r1["governance"]
    assert g["configuration"] is None and g["previous_configuration"]["configuration_id"] == "cfg-1"
    ch = g["configuration_change"]
    assert ch["from"] == "cfg-1" and ch["to"] is None and ch["direction"] == "WIDENS"
    assert {"parameter": ["profile", None], "from": "GOVERNED", "to": "MODEL", "direction": "WIDENS"} in ch["changes"]
    r2 = rt.run_cycle()
    assert r2["profile"] == "MODEL" and r2["governance"] is None                # traced once, at the change
    o = Runtime.open(path)
    assert o.store.meta("profile_kind") == "MODEL" and o.store.meta("governance_applied") is None
    for i in (0, 1, 2):
        assert all(c["match"] for c in o.replay(i).values()), i


def test_T225_01_adding_governance_part_way_is_traced_as_narrowing(tmp_path):
    path = str(tmp_path / "model.sqlite")
    rt = Runtime.from_scenario(_sc(), store=path, provider=FixtureProvider(PROV, "prov-1"), authority=FixtureAuthority([]))
    assert rt.run_cycle()["governance"] is None
    rt.configure(cfg(permission_required=True))
    r = rt.run_cycle()
    assert r["profile"] == "GOVERNED" and r["entry"]["result"] == "NOT_EXECUTED/GOVERNANCE_BLOCKED"
    ch = r["governance"]["configuration_change"]
    assert ch["from"] is None and ch["to"] == "cfg-1" and ch["direction"] == "NARROWS"
    assert {"parameter": ["profile", None], "from": "MODEL", "to": "GOVERNED", "direction": "NARROWS"} in ch["changes"]
    o = Runtime.open(path)
    assert o.store.meta("profile_kind") == "GOVERNED"
    for i in (0, 1):
        assert all(c["match"] for c in o.replay(i).values()), i


def test_T225_01_the_first_cycle_of_a_governed_run_is_not_a_change(tmp_path):
    path = str(tmp_path / "gov.sqlite")
    r = Runtime.from_scenario(_sc(), store=path, **_gov()).run_cycle()
    assert r["governance"]["previous_configuration"] is None and r["governance"]["configuration_change"] is None
