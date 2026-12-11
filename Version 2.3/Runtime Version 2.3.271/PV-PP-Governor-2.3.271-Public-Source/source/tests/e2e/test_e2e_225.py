"""V2.3.225 regressions for the known defects of V2.3.224 (Runtime V2.3.224 Known Defect Record, RD-224-02 to RD-224-07),
written from the record's "Fix (next build)" entries before the 225 code. RD-224-01 is deferred to a later build
(Lance, 5 November 2026). Basis: API Reference §§2, 7, 10; Runtime and Execution Specification v0.5 §§4–5; Governance
Binding §5; the project owner's licence ruling of 4 November 2026."""
import copy
import hashlib
import os
import re
import shutil
import sqlite3
import zipfile

import pytest
import scenarios as S
from test_e2e_222_governed import cfg, permit, gov_run, own, PROV
import pvpp_runtime
from pvpp_runtime import Runtime
from pvpp_runtime.governed import FixtureAuthority, FixtureProvider

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
APACHE_2_0_SHA256 = "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30"   # apache.org LICENSE-2.0.txt


def _sc(n=2):
    return S.scenario([S.cycle(environment=S.buy_events()) for _ in range(n)])


def _stored(tmp_path, n=2, name="run.sqlite"):
    path = str(tmp_path / name)
    rt = Runtime.from_scenario(_sc(n), store=path)
    rt.run()
    return path, rt


def _rows(path, table):
    con = sqlite3.connect(path)
    try:
        return con.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall()
    finally:
        con.close()


class FaultyDB:
    """A proxy for the store's SQLite connection that raises on the first statement naming `table` (fault injection)."""

    def __init__(self, db, table):
        self._db, self._table, self.fired = db, table, False

    def _check(self, sql):
        if not self.fired and re.search(rf"\b{self._table}\b", sql):
            self.fired = True
            raise sqlite3.OperationalError(f"injected failure writing {self._table}")

    def execute(self, sql, *a):
        if sql.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")): self._check(sql)
        return self._db.execute(sql, *a)

    def executemany(self, sql, *a):
        self._check(sql)
        return self._db.executemany(sql, *a)

    def __enter__(self):
        return self._db.__enter__()

    def __exit__(self, *exc):
        return self._db.__exit__(*exc)

    def __getattr__(self, k):
        return getattr(self._db, k)


# ------------------------------------------------------------------ version
def test_version_is_current_everywhere():                                 # 2.3.253: recovery event and lifecycle qualification
    assert pvpp_runtime.__version__ == "2.3.259"
    py = open(os.path.join(ROOT, "pyproject.toml"), encoding="utf-8").read()
    assert re.search(r'^version = "2\.3\.259"$', py, re.M)
    assert open(os.path.join(ROOT, "README.md"), encoding="utf-8").readline().strip().endswith("V2.3.259")


# ------------------------------------------------------------------ RD-224-02: licence
def test_RD_224_02_licence_is_apache_2_0_and_nothing_says_proprietary():
    py = open(os.path.join(ROOT, "pyproject.toml"), encoding="utf-8").read()
    assert re.search(r'^license = "Apache-2\.0"$', py, re.M), "SPDX expression in [project]"
    assert re.search(r'^license-files = \["LICENSE", "NOTICE"\]$', py, re.M)
    with open(os.path.join(ROOT, "LICENSE"), "rb") as f:
        assert hashlib.sha256(f.read()).hexdigest() == APACHE_2_0_SHA256
    assert "Lance Amundsen" in open(os.path.join(ROOT, "NOTICE"), encoding="utf-8").read()
    for dp, dn, fs in os.walk(ROOT):
        dn[:] = [d for d in dn if d not in (".git", "__pycache__", "build", "dist") and not d.endswith(".egg-info")]
        for f in fs:
            if f.endswith((".py", ".toml", ".md", ".txt", ".cfg")) and f != "test_e2e_225.py":
                assert "proprietary" not in open(os.path.join(dp, f), encoding="utf-8").read().lower(), f


def test_RD_224_02_built_wheel_declares_apache_2_0(tmp_path):
    """Builds the wheel from a copy of the source tree with the in-process setuptools backend and reads its METADATA."""
    setuptools = pytest.importorskip("setuptools")
    if int(setuptools.__version__.split(".")[0]) < 77:
        pytest.skip("setuptools >= 77 is needed for the SPDX licence expression (PEP 639)")
    src = tmp_path / "src"
    shutil.copytree(os.path.join(ROOT, "pvpp_runtime"), src / "pvpp_runtime",
                    ignore=shutil.ignore_patterns("__pycache__"))
    for f in ("pyproject.toml", "README.md", "LICENSE", "NOTICE"):
        shutil.copy(os.path.join(ROOT, f), src / f)
    out = tmp_path / "dist"
    out.mkdir()
    cwd = os.getcwd()
    try:
        os.chdir(src)
        from setuptools import build_meta
        name = build_meta.build_wheel(str(out))
    finally:
        os.chdir(cwd)
    with zipfile.ZipFile(out / name) as z:
        meta = z.read(f"pvpp_runtime-{pvpp_runtime.__version__}.dist-info/METADATA").decode()
        names = z.namelist()
    assert "License-Expression: Apache-2.0" in meta and "Proprietary" not in meta
    assert "License-File: LICENSE" in meta
    assert f"pvpp_runtime-{pvpp_runtime.__version__}.dist-info/licenses/LICENSE" in names


# ------------------------------------------------------------------ RD-224-03: a fresh run on a populated store
def test_RD_224_03_fresh_run_on_a_populated_store_is_refused(tmp_path):
    path, rt = _stored(tmp_path)
    before = {t: _rows(path, t) for t in ("run", "cycles", "state", "blobs")}
    with pytest.raises(ValueError, match="holds 2 cycles"):
        Runtime.from_scenario(_sc(1), store=path)
    assert {t: _rows(path, t) for t in before} == before                   # nothing was written


def test_RD_224_03_overwrite_is_explicit_and_logged(tmp_path):
    path, rt = _stored(tmp_path)
    old_run = Runtime.open(path).run_id
    rt2 = Runtime.from_scenario(_sc(1), store=path, overwrite=True)
    assert rt2.run_id != old_run
    log = rt2.store.meta("overwrites")
    assert log == [{"previous_run_id": old_run, "previous_cycles": 2, "previous_version": pvpp_runtime.__version__}]
    rt2.run()
    o = Runtime.open(path)
    assert o.store.last_index() == 0 and o.run_id == rt2.run_id
    assert all(c["match"] for c in o.replay(0).values())


def test_RD_224_03_overwrite_leaves_no_metadata_of_the_previous_run(tmp_path):
    """Found in the build check: an overwrite kept the previous run's metadata keys that the new run does not set again
    (run_id_assigned_at_cycle, governance_applied), so the new run inherited them. Only the overwrite log survives."""
    path, rt = _stored(tmp_path, n=2)
    rt.store.set_meta(run_id_assigned_at_cycle=1, governance_applied={"configuration_id": "old"}, store_opened_at_cycle=0)
    old = Runtime.open(path).run_id
    rt2 = Runtime.from_scenario(_sc(1), store=path, overwrite=True)
    keys = {k for (k,) in sqlite3.connect(path).execute("SELECT key FROM run")}
    assert keys == {"version", "unit", "profile", "run_id", "profile_kind", "overwrites", "store_format_version"}
    assert rt2.store.meta("store_format_version") == 1
    assert rt2.store.meta("overwrites")[0]["previous_run_id"] == old


def test_RD_224_03_overwrite_never_erases_a_governed_journal(tmp_path):
    path = str(tmp_path / "gov.sqlite")
    gov_run([S.cycle(environment=own(S.buy_events()))], cfg(permission_required=True),
            FixtureAuthority([permit()]), FixtureProvider(PROV, "prov-1"), store=path)
    with pytest.raises(ValueError, match="admission journal"):
        Runtime.from_scenario(_sc(1), store=path, overwrite=True)
    assert len(_rows(path, "admissions")) == 1 and len(_rows(path, "cycles")) == 1


def test_RD_224_03_resume_continues_the_same_run_and_checks_its_identity(tmp_path):
    path, rt = _stored(tmp_path, n=1)
    run_id = Runtime.open(path).run_id
    sc = _sc(2)
    rt2 = Runtime.from_scenario(sc, store=path, resume=True)
    assert rt2.run_id == run_id and rt2.state["cycle"] == 1
    rt2.run_cycle()
    assert Runtime.open(path).store.last_index() == 1
    other = copy.deepcopy(sc); other["unit"] = "j"
    with pytest.raises(ValueError, match="unit"):
        Runtime.from_scenario(other, store=path, resume=True)
    other = copy.deepcopy(sc); other["profile"]["W_c"] = other["profile"]["W_c"] + 1
    with pytest.raises(ValueError, match="profile"):
        Runtime.from_scenario(other, store=path, resume=True)


def test_RD_224_03_a_store_without_cycles_may_start_a_fresh_run(tmp_path):
    path = str(tmp_path / "empty.sqlite")
    Runtime.from_scenario(_sc(1), store=path)                               # constructed, never run
    rt = Runtime.from_scenario(_sc(1), store=path)
    rt.run()
    assert Runtime.open(path).store.last_index() == 0


def test_RD_224_03_replay_reports_a_cycle_that_belongs_to_another_run(tmp_path):
    path, rt = _stored(tmp_path)
    con = sqlite3.connect(path)
    con.execute("UPDATE cycle_runs SET run_id = 'another-run' WHERE idx = 1")
    con.commit(); con.close()
    rep = Runtime.open(path).replay(1)
    assert rep["integrity"]["match"] is False
    assert any("run another-run" in p for p in rep["integrity"]["problems"])
    assert Runtime.open(path).replay(0)["integrity"]["match"] is True


def test_RD_224_03_resuming_a_store_written_before_225_keeps_its_earlier_cycles_valid(tmp_path):
    """Found in the build check: after resume assigned a run_id to a store written by V2.3.224, replay's integrity check
    failed every earlier cycle ("belongs to run None"). Cycles before run_id_assigned_at_cycle carry no run record and
    belong to the run; a cycle at or after it without its record is still reported. A 224 store is emulated by a 225
    store without its run records."""
    path, rt = _stored(tmp_path, n=2)
    con = sqlite3.connect(path)
    con.execute("DELETE FROM cycle_runs")
    con.execute("DELETE FROM run WHERE key = 'run_id'")
    con.commit(); con.close()
    rt2 = Runtime.from_scenario(_sc(3), store=path, resume=True)
    assert rt2.store.meta("run_id_assigned_at_cycle") == 2
    rt2.run_cycle()
    o = Runtime.open(path)
    for i in range(3):
        assert all(c["match"] for c in o.replay(i).values()), i
    con = sqlite3.connect(path)
    con.execute("DELETE FROM cycle_runs WHERE idx = 2")
    con.commit(); con.close()
    rep = Runtime.open(path).replay(2)
    assert rep["integrity"]["match"] is False and any("run None" in p for p in rep["integrity"]["problems"])


def test_RD_224_03_the_command_line_reports_the_refusal_without_a_traceback(tmp_path, capsys):
    # Found in the clean-room check of the 225 build: the refusal reached the command line as a ValueError traceback
    # whose advice (resume=True, overwrite=True) names Python arguments the command line does not have.
    import json
    from pvpp_runtime.__main__ import main
    scenario = tmp_path / "sc.json"
    scenario.write_text(json.dumps(_sc(2)))
    path = str(tmp_path / "cli.sqlite")
    assert main(["run", str(scenario), "--store", path]) == 0
    before = {t: _rows(path, t) for t in ("run", "cycles", "state", "blobs")}
    capsys.readouterr()
    assert main(["run", str(scenario), "--store", path]) == 2
    err = capsys.readouterr().err
    assert err.startswith("pvpp_runtime: error: store") and "holds 2 cycles" in err
    assert "Traceback" not in err and "new --store file" in err
    assert {t: _rows(path, t) for t in before} == before                   # nothing was written


# ------------------------------------------------------------------ RD-224-04: the commit at step 11 is one transaction
@pytest.mark.parametrize("table", ["blobs", "cycles", "state", "cycle_runs", "run"])
def test_RD_224_04_a_failed_commit_leaves_state_and_store_unchanged(tmp_path, table):
    path, rt = _stored(tmp_path, n=1)
    rt = Runtime.from_scenario(_sc(2), store=path, resume=True)
    state = copy.deepcopy(rt.state)
    before = {t: _rows(path, t) for t in ("run", "cycles", "state", "blobs", "cycle_runs")}
    real = rt.store.db
    rt.store.db = faulty = FaultyDB(real, table)
    with pytest.raises(sqlite3.OperationalError, match="injected"):
        rt.run_cycle()
    rt.store.db = real
    assert faulty.fired and rt.state == state and rt.results == []
    assert {t: _rows(path, t) for t in before} == before
    r = rt.run_cycle()                                                      # the same object continues correctly
    assert r["cycle"] == 1 and all(c["match"] for c in Runtime.open(path).replay(1).values())


def test_RD_224_04_a_failed_commit_keeps_a_configuration_change_pending(tmp_path):
    """GOVERNED: a configuration change made before a failed cycle is applied by the next cycle that commits, and traced."""
    path = str(tmp_path / "gov.sqlite")
    gov_run([S.cycle()], cfg(), FixtureAuthority([]), store=path)
    rt = Runtime.from_scenario(S.scenario([S.cycle(), S.cycle(), S.cycle()]), store=path, resume=True,
                               governance=cfg(), authority=FixtureAuthority([]))
    applied = rt.store.meta("governance_applied")
    rt.configure(cfg(configuration_id="cfg-2"))
    real = rt.store.db
    rt.store.db = faulty = FaultyDB(real, "run")
    with pytest.raises(sqlite3.OperationalError):
        rt.run_cycle()
    rt.store.db = real
    assert faulty.fired and rt.store.meta("governance_applied") == applied
    r = rt.run_cycle()
    assert r["governance"]["configuration_id"] == "cfg-2"
    assert r["governance"]["previous_configuration"]["configuration_id"] == "cfg-1"
    assert rt.store.meta("governance_applied")["configuration_id"] == "cfg-2"


def _governed_commit_failure(tmp_path):
    """GOVERNED: cycle 0's effect is admitted and executed, then step 11's commit fails (the state of RD-225-01)."""
    path = str(tmp_path / "gov.sqlite")
    prov = FixtureProvider(PROV, "prov-1")
    sc = S.scenario([S.cycle(environment=own(S.buy_events())), S.cycle(environment=own(S.buy_events()))])
    kw = dict(governance=cfg(permission_required=True), provider=prov,
              authority=FixtureAuthority([permit(), permit(snapshot="i-t1")]))
    rt = Runtime.from_scenario(sc, store=path, **kw)
    real = rt.store.db
    rt.store.db = FaultyDB(real, "cycles")
    with pytest.raises(sqlite3.OperationalError, match="injected"):
        rt.run_cycle()
    rt.store.db = real
    return path, rt, prov, sc, kw


def test_RD_225_01_a_failed_commit_after_an_executed_effect_never_executes_it_again(tmp_path):
    """GOVERNED, known defect RD-225-01 (found in the 225 build check): when step 11's commit fails after the cycle's
    effect was admitted and executed, the journal holds the admission (OBSERVED) and the store holds no cycle. A retry
    of the cycle is refused by the journal: the provider is not called again and no second admission is written.
    The run cannot continue on that store (pinned here: sqlite3.IntegrityError); recovery is a later build's decision."""
    path, rt, prov, sc, kw = _governed_commit_failure(tmp_path)
    assert prov.executions == 1 and rt.results == [] and _rows(path, "cycles") == []
    assert [r[0] for r in _rows(path, "admissions")] == ["i:S-buy@0:0:ENTRY"]
    with pytest.raises(sqlite3.IntegrityError, match="admission_id"):
        rt.run_cycle()
    assert prov.executions == 1 and len(_rows(path, "admissions")) == 1 and _rows(path, "cycles") == []


def test_RD_225_01_a_rejected_cycle_after_an_admission_blocks_the_rerun_and_never_executes_twice(tmp_path, monkeypatch):
    """RD-225-01 is not specific to step 11, and V2.3.224 behaves the same way here: a cycle rejected at step 9 after the
    effect gate wrote its admission leaves the loop state unchanged, and the re-run of the same cycle collides with that
    admission (sqlite3.IntegrityError). The effect is not executed again."""
    import pvpp_runtime.api as A
    from pvpp_runtime.errors import RuntimeDefect
    path = str(tmp_path / "gov.sqlite")
    prov = FixtureProvider(PROV, "prov-1")
    sc = S.scenario([S.cycle(environment=own(S.buy_events())), S.cycle(environment=own(S.buy_events()))])
    rt = Runtime.from_scenario(sc, store=path, governance=cfg(permission_required=True), provider=prov,
                               authority=FixtureAuthority([permit(), permit(snapshot="i-t1")]))
    real, fired = A.check_orchestration, []

    def once(result, pre):
        if not fired:
            fired.append(1)
            return ["INJECTED_STEP9_VIOLATION"]
        return real(result, pre)
    monkeypatch.setattr(A, "check_orchestration", once)
    with pytest.raises(RuntimeDefect):
        rt.run_cycle()
    assert rt.state["cycle"] == 0 and prov.executions == 1 and len(_rows(path, "admissions")) == 1
    with pytest.raises(sqlite3.IntegrityError, match="admission_id"):
        rt.run_cycle()
    assert prov.executions == 1 and len(_rows(path, "admissions")) == 1 and _rows(path, "cycles") == []


@pytest.mark.parametrize("mode", [{}, {"overwrite": True}, {"resume": True}])
def test_RD_224_03_a_store_with_a_journal_and_no_cycles_is_not_reused(tmp_path, mode):
    """Found in the 225 build check: a store whose journal holds an admission but which holds no cycle (RD-225-01's
    state) was accepted for a fresh run, with or without overwrite or resume, and the new run's metadata replaced the
    run that owns the journal. One run per store: it is refused, and nothing is written."""
    path, rt, prov, sc, kw = _governed_commit_failure(tmp_path)
    before = {t: _rows(path, t) for t in ("run", "state", "admissions", "cycles", "cycle_runs")}
    with pytest.raises(ValueError, match="admission journal"):
        Runtime.from_scenario(sc, store=path, **mode, **kw)
    assert {t: _rows(path, t) for t in before} == before and prov.executions == 1


# ------------------------------------------------------------------ RD-224-05: configure() checks the constructor's prerequisites
@pytest.mark.parametrize("store,provider", [(None, None), (None, "P"), (":memory:", None), (":memory:", "P")])
def test_RD_224_05_configure_into_a_required_permission(store, provider):
    prov = FixtureProvider(PROV, "prov-1") if provider else None
    sc = S.scenario([S.cycle(environment=own(S.buy_events())), S.cycle(environment=own(S.buy_events()))])
    rt = Runtime.from_scenario(sc, store=store, provider=prov, authority=FixtureAuthority([permit(snapshot="i-t1")]))
    rt.run_cycle()                                                          # MODEL
    if prov is None:
        with pytest.raises(ValueError, match="effect provider"):
            rt.configure(cfg(permission_required=True))
        r = rt.run_cycle()                                                  # nothing was applied
        assert r["profile"] == "MODEL"
        return
    rt.configure(cfg(permission_required=True))
    assert rt.store is not None                                             # opened in memory when there was none
    r = rt.run_cycle()
    assert r["profile"] == "GOVERNED" and r["entry"]["result"] == "ENTERED"
    assert [e["status"] for e in r["governance"]["effects"]] == ["VERIFIED"] and prov.executions == 1
    assert len(rt.store.admissions()) == 1
    assert all(c["match"] for c in rt.replay(1).values())


# ------------------------------------------------------------------ RD-224-06: reconcile writes the phase and its row together
def _indeterminate(store=":memory:"):
    prov = FixtureProvider(PROV, "prov-1", delay=0.3)
    c = cfg(permission_required=True); c["provider"]["timeout_seconds"] = 0.05
    rt, (r,) = gov_run([S.cycle(environment=own(S.buy_events()))], c, FixtureAuthority([permit()]), prov, store=store)
    (eff,) = r["governance"]["effects"]
    assert eff["status"] == "INDETERMINATE"
    return rt, eff["admission_id"], prov


@pytest.mark.parametrize("table", ["admissions", "reconciliations"])
def test_RD_224_06_a_failed_write_leaves_neither_phase_nor_row(table):
    rt, adm, prov = _indeterminate()
    real = rt.store.db
    rt.store.db = faulty = FaultyDB(real, table)
    with pytest.raises(sqlite3.OperationalError):
        rt.reconcile(adm)
    rt.store.db = real
    assert faulty.fired and rt.store.admission(adm)["phase"] == "ENTERING" and rt.store.reconciliations() == []
    out = rt.reconcile(adm)                                                 # retry: settles once, with its row
    assert out["status"] == "RECONCILED_EFFECT" and out["basis"] == "PROVIDER_SIGNED_RECEIPT_VERIFIED"
    assert [x["status"] for x in rt.store.reconciliations()] == ["RECONCILED_EFFECT"] and prov.executions == 1


def test_RD_224_06_a_settled_admission_without_its_row_is_reported_as_such():
    rt, adm, prov = _indeterminate()
    rt.store.db.execute("UPDATE admissions SET phase = 'RECONCILED_EFFECT' WHERE admission_id = ?", (adm,))
    rt.store.db.commit()                                                    # a store written by V2.3.224, or altered
    out = rt.reconcile(adm)
    assert (out["status"], out["basis"]) == ("RECONCILED_EFFECT", "SETTLED_ROW_MISSING")
    assert rt.store.reconciliations() == [] and prov.executions == 1        # nothing is written or executed


def test_RD_224_06_a_settled_admission_with_its_row_is_already_settled():
    rt, adm, prov = _indeterminate()
    assert rt.reconcile(adm)["status"] == "RECONCILED_EFFECT"
    out = rt.reconcile(adm)
    assert (out["status"], out["basis"]) == ("RECONCILED_EFFECT", "ALREADY_SETTLED")
    assert len(rt.store.reconciliations()) == 1


# ------------------------------------------------------------------ RD-224-07: replay reports a missing record
@pytest.mark.parametrize("phase,part", [("DECIDE", "decision"), ("REALIZE", "execution"), ("TRANSITION", "transition")])
@pytest.mark.parametrize("which", ["input", "output"])
def test_RD_224_07_replay_reports_a_missing_record(tmp_path, phase, part, which):
    path, rt = _stored(tmp_path, n=1)
    res = Runtime.open(path).store.cycle(0)
    entry = next(e for e in res["invocations"] if e["phase"] == phase)
    con = sqlite3.connect(path)
    assert con.execute("DELETE FROM blobs WHERE sha = ?", (entry[which],)).rowcount == 1
    con.commit(); con.close()
    rep = Runtime.open(path).replay(0)                                      # a report, not a KeyError
    assert rep["integrity"]["match"] is False
    assert any("missing" in p for p in rep["integrity"]["problems"])
    assert rep[part]["match"] is False
