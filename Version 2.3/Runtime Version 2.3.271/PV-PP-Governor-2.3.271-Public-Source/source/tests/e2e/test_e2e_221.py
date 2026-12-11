"""V2.3.221 regression for ChatGPT's T220-01 (V2.3.220 targeted report): a content-addressed record is accepted only if the
SHA-256 of its canonical body equals its reference, and replay checks every record the cycle references, the state views
included (Runtime spec §§6–7: immutable, content-addressed records). Written before the 221 code."""
import json
import sqlite3
import pytest
import scenarios as S
import test_e2e_cycle as T
from pvpp_runtime import Runtime
from pvpp_runtime.__main__ import main
from pvpp_runtime.errors import RecordIntegrityError


def _run(tmp_path):
    db = str(tmp_path / "r.sqlite")
    Runtime.from_scenario(S.scenario([S.cycle(environment=S.buy_events()), T.au(14)]), store=db).run()
    return db


def _state_ref(db, idx, method="realize"):
    rt = Runtime.open(db)
    res = rt.store.cycle(idx)
    e = next(e for e in res["invocations"] if e["phase"] == "EXTERNAL" and e["stage"] == method)
    return rt.store.blob(e["input"])["state"], e


def _tamper(db, ref, edit):
    con = sqlite3.connect(db)
    body = json.loads(con.execute("SELECT body FROM blobs WHERE sha = ?", (ref,)).fetchone()[0])
    edit(body)
    con.execute("UPDATE blobs SET body = ? WHERE sha = ?", (json.dumps(body, sort_keys=True, separators=(",", ":")), ref))
    con.commit(); con.close()


def _snapshot(db):
    con = sqlite3.connect(db)
    rows = {t: con.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall() for t in ("cycles", "state", "defects", "run")}
    con.close()
    return rows


def test_T220_01_unchanged_records_replay(tmp_path):
    """An unchanged run replays: every referenced record, state views included, passes the integrity check."""
    db = _run(tmp_path)
    rep = Runtime.open(db).replay(1)
    assert rep["integrity"]["match"] is True and rep["integrity"]["records"] > 0
    assert all(v["match"] for v in rep.values())


def test_T220_01_modified_state_view_is_rejected(tmp_path):
    """ChatGPT's reproduction: the state view of the realize call is altered under its original reference. The record is
    rejected on load and replay reports the integrity failure instead of MATCH; the stored run is not modified."""
    db = _run(tmp_path)
    ref, _ = _state_ref(db, 1)
    _tamper(db, ref, lambda b: b["S"].__setitem__("food", 999))
    before = _snapshot(db)
    rt = Runtime.open(db)
    with pytest.raises(RecordIntegrityError):
        rt.store.blob(ref)
    rep = rt.replay(1)
    assert rep["integrity"]["match"] is False and any(ref[:12] in p for p in rep["integrity"]["problems"])
    assert not all(v["match"] for v in rep.values())
    assert _snapshot(db) == before
    assert main(["replay", db, "1"]) == 1


def test_T220_01_modified_operator_record_is_rejected(tmp_path):
    """The same holds for any referenced record: an operator output altered under its reference fails integrity."""
    db = _run(tmp_path)
    res = Runtime.open(db).store.cycle(0)
    e = next(e for e in res["invocations"] if e["stage"] == "SIGMA")
    _tamper(db, e["output"], lambda b: b.__setitem__("selected", "S-cont"))
    rep = Runtime.open(db).replay(0)
    assert rep["integrity"]["match"] is False and rep["operators"]["match"] is False
