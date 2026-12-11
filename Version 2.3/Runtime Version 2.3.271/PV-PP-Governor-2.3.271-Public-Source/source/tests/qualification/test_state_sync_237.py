"""Build 2.3.237 additive governed host state synchronization qualification.

Every test ID maps to BUILD237_TEST_MATRIX.json. Host identity/source integrity
remain trusted integration inputs; this module verifies the runtime boundary.
"""
import copy
import hashlib
import json
import os
import subprocess
import sqlite3
import sys
from pathlib import Path

import pytest

from pvpp_runtime import Runtime
from pvpp_runtime.trace import dumps, sha

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "e2e"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from reference_host import setup, scenario as host_scenario, Authority, LedgerProvider, key


SOURCE_ROOT = Path(__file__).resolve().parents[2]


def child_paths():
    return [str(SOURCE_ROOT), str(SOURCE_ROOT / "tests" / "e2e"), str(SOURCE_ROOT / "tests" / "qualification")]


def resume_runtime(folder, saved, provider=None):
    folder = Path(folder)
    scenario = host_scenario(2)
    scenario["cycles"][1]["environment"] = {"realized": [], "projected_only": [], "unknown": []}
    auth = Authority(saved["grants"])
    provider = provider or LedgerProvider(folder / "effects.sqlite", key(), saved["cfg"]["trusted_issuers"]["issuer"])
    return Runtime.from_scenario(scenario, store=str(folder / "runtime.sqlite"), resume=True,
                                 governance=saved["cfg"], authority=auth, provider=provider), provider


def prepared(tmp_path):
    rt, provider, issuer, signer, cfg, auth = setup(
        tmp_path / "run", mode="timeout_after_commit", n=2)
    prior = rt.run_cycle()
    assert provider.finished.wait(2)
    admission_id = rt.store.admissions()[0]["admission_id"]
    settled = rt.reconcile(admission_id, now=2)
    assert settled["status"] == "RECONCILED_EFFECT"
    assert settled["layer1_handoff"] is False
    # Keep the continuation cycle effect-free so crash/retry tests exercise only
    # host-state commit behavior; cycle zero remains the same reference-host run.
    rt.env.cycles[1]["environment"] = {"realized": [], "projected_only": [], "unknown": []}
    rt.adapter.cycles[1]["environment"] = {"realized": [], "projected_only": [], "unknown": []}
    rt._qualification_host = provider
    return rt, provider, cfg, auth, admission_id, prior


def submit(rt, aid, *, state=None, sync_id="host-sync-1", revision=1):
    if state is None:
        state = rt._qualification_host.read_layer1_state(rt.state["S"])
    return rt.synchronize_state(
        state,
        sync_id=sync_id, source_id="host-ledger", source_revision=revision,
        observed_at=2, admission_ids=[aid])


def saved_cycle_bytes(rt, index):
    result = rt.store.db.execute("SELECT result FROM cycles WHERE idx=?", (index,)).fetchone()[0]
    state = rt.store.db.execute("SELECT body FROM state WHERE idx=?", (index,)).fetchone()[0]
    inv = [(e["input"], e["output"]) for e in rt.store.cycle(index)["invocations"]]
    bodies = [(x, rt.store.db.execute("SELECT body FROM blobs WHERE sha=?", (x,)).fetchone()[0])
              for pair in inv for x in pair]
    return result, state, bodies


def test_HS237_01_timeout_receipt_snapshot_and_no_reexecution(tmp_path):
    rt, provider, _, _, aid, _ = prepared(tmp_path)
    before_calls = provider.calls
    saved = submit(rt, aid)
    assert saved["status"] == "PENDING" and saved["layer1_changed"] is False
    assert rt.store.admission(aid)["phase"] == "RECONCILED_EFFECT"
    assert provider.calls == before_calls == 1
    assert rt.store.state_sync(saved["sync_id"])["snapshot"] == {"cash": 38, "food": 14}


def test_HS237_02_snapshot_is_effective_before_decision(tmp_path):
    rt, _, _, _, aid, _ = prepared(tmp_path)
    submit(rt, aid)
    result = rt.run_cycle()
    assert result["S_before"] == {"cash": 38, "food": 14}
    event = next(e for e in result["invocations"] if e["stage"] == "state_snapshot")
    assert event["seq"] < next(e["seq"] for e in result["invocations"] if e["phase"] == "DECIDE")
    assert result["version"] == "2.3.259"


def test_HS237_03_previous_cycle_is_byte_unchanged(tmp_path):
    rt, _, _, _, aid, _ = prepared(tmp_path)
    before = saved_cycle_bytes(rt, 0)
    submit(rt, aid)
    rt.run_cycle()
    assert saved_cycle_bytes(rt, 0) == before


def test_HS237_04_replay_both_cycles_from_snapshot_evidence(tmp_path):
    rt, _, _, _, aid, _ = prepared(tmp_path)
    submit(rt, aid)
    rt.run_cycle()
    for i in (0, 1):
        report = rt.replay(i)
        assert all(report[k]["match"] for k in ("integrity", "orchestration", "operators",
                                                 "decision", "execution", "transition")), report
        assert report["reexecution"]["match"], report["reexecution"]


def test_HS237_05_restart_after_durable_stage_applies_snapshot(tmp_path):
    child = '''import json,os,sys
from pathlib import Path
sys.path[:0]=sys.argv[2:]
from reference_host import setup
p=Path(sys.argv[1]);rt,provider,issuer,signer,cfg,auth=setup(p/'run',mode='timeout_after_commit',n=2)
rt.run_cycle();provider.finished.wait(2);aid=rt.store.admissions()[0]['admission_id']
rt.reconcile(aid,now=2);snapshot=provider.read_layer1_state(rt.state['S'])
rt.synchronize_state(snapshot,'host-sync-1','host-ledger',1,2,[aid])
(p/'restart.json').write_text(json.dumps({'cfg':cfg,'grants':auth.grants}))
os._exit(71)
'''
    proc = subprocess.run([sys.executable, "-c", child, str(tmp_path), *child_paths()], timeout=20)
    assert proc.returncode == 71
    saved = json.loads((tmp_path / "restart.json").read_text())
    resumed, _ = resume_runtime(tmp_path / "run", saved)
    result = resumed.run_cycle()
    assert result["S_before"] == {"cash": 38, "food": 14}
    assert resumed.store.state_sync("host-sync-1")["status"] == "APPLIED"


def test_HS237_06_failure_before_cycle_commit_keeps_sync_pending_then_retry(tmp_path):
    rt, provider, cfg, auth, aid, _ = prepared(tmp_path)
    submit(rt, aid)
    saved = {"cfg": cfg, "grants": auth.grants}
    (tmp_path / "restart.json").write_text(json.dumps(saved))
    rt.store.close()
    child = '''import os,sys,json
from pathlib import Path
sys.path[:0]=sys.argv[2:]
from test_state_sync_237 import resume_runtime
p=Path(sys.argv[1]);saved=json.loads((p/'restart.json').read_text())
rt,provider=resume_runtime(p/'run',saved);rt.adapter.evidence=lambda *a,**k:os._exit(72);rt.run_cycle()
'''
    proc = subprocess.run([sys.executable, "-c", child, str(tmp_path), *child_paths()], timeout=20)
    assert proc.returncode == 72
    resumed, _ = resume_runtime(tmp_path / "run", saved, provider)
    assert resumed.store.state_sync("host-sync-1")["status"] == "PENDING"
    result = resumed.run_cycle()
    assert result["S_before"] == {"cash": 38, "food": 14}
    assert resumed.store.state_sync("host-sync-1")["status"] == "APPLIED"


def test_HS237_07_commit_failure_rolls_back_sync_consumption(tmp_path):
    rt, provider, cfg, _, aid, _ = prepared(tmp_path)
    submit(rt, aid)
    rt.store.db.execute("CREATE TRIGGER fail237 BEFORE INSERT ON cycles BEGIN SELECT RAISE(ABORT,'injected commit failure'); END")
    with pytest.raises(sqlite3.IntegrityError, match="injected commit failure"):
        rt.run_cycle()
    assert rt.store.last_index() == 0
    assert rt.store.state_sync("host-sync-1")["status"] == "PENDING"
    assert rt.state["cycle"] == 1
    rt.store.db.execute("DROP TRIGGER fail237")
    recovery = Runtime.open_recovery(rt.store.path, cfg, provider, adapter=rt.adapter)
    result = recovery.recover_cycle(now=3)
    assert result["S_before"] == {"cash": 38, "food": 14}
    assert recovery.store.state_sync("host-sync-1")["status"] == "APPLIED"


def test_HS237_07_process_death_inside_commit_rolls_back_transaction(tmp_path):
    rt, _, cfg, auth, aid, _ = prepared(tmp_path)
    submit(rt, aid)
    (tmp_path / "restart.json").write_text(json.dumps({"cfg": cfg, "grants": auth.grants}))
    store_path = Path(rt.store.path)
    rt.store.close()
    db = sqlite3.connect(store_path)
    db.create_function("crash237", 0, lambda: 0)
    db.execute("CREATE TRIGGER crash237_before_cycle BEFORE INSERT ON cycles BEGIN SELECT crash237(); END")
    db.commit()
    db.close()
    child = "\n".join([
        "import os,sys,json",
        "from pathlib import Path",
        "sys.path[:0]=sys.argv[2:]",
        "from test_state_sync_237 import resume_runtime",
        "p=Path(sys.argv[1]);saved=json.loads((p/'restart.json').read_text());rt,provider=resume_runtime(p/'run',saved)",
        "rt.store.db.create_function('crash237',0,lambda:os._exit(73));rt.run_cycle()",
    ])
    proc = subprocess.run([sys.executable, "-c", child, str(tmp_path), *child_paths()], timeout=20)
    assert proc.returncode == 73
    resumed, provider = resume_runtime(tmp_path / "run", json.loads((tmp_path / "restart.json").read_text()))
    assert resumed.store.last_index() == 0
    assert resumed.store.state_sync("host-sync-1")["status"] == "PENDING"
    assert resumed.store.checkpoint() is not None
    resumed.store.db.execute("DROP TRIGGER crash237_before_cycle")
    recovery = Runtime.open_recovery(resumed.store.path, cfg, provider, adapter=resumed.adapter)
    result = recovery.recover_cycle(now=3)
    assert result["S_before"] == {"cash": 38, "food": 14}
    assert recovery.store.state_sync("host-sync-1")["status"] == "APPLIED"


def test_HS237_08_after_commit_restart_does_not_reapply(tmp_path):
    rt, _, cfg, auth, aid, _ = prepared(tmp_path)
    submit(rt, aid)
    (tmp_path / "restart.json").write_text(json.dumps({"cfg": cfg, "grants": auth.grants}))
    rt.store.close()
    child = "\n".join([
        "import os,sys,json",
        "from pathlib import Path",
        "sys.path[:0]=sys.argv[2:]",
        "from test_state_sync_237 import resume_runtime",
        "p=Path(sys.argv[1]);saved=json.loads((p/'restart.json').read_text());rt,provider=resume_runtime(p/'run',saved)",
        "commit=rt.store.commit_cycle",
        "def exit_after_commit(*a,**k):",
        " commit(*a,**k);os._exit(74)",
        "rt.store.commit_cycle=exit_after_commit;rt.run_cycle()",
    ])
    proc = subprocess.run([sys.executable, "-c", child, str(tmp_path), *child_paths()], timeout=20)
    assert proc.returncode == 74
    resumed, _ = resume_runtime(tmp_path / "run", json.loads((tmp_path / "restart.json").read_text()))
    assert resumed.state["cycle"] == 2
    assert resumed.store.state_sync("host-sync-1")["status"] == "APPLIED"
    assert resumed.store.pending_state_sync() is None


def test_HS237_09_identical_sync_id_and_body_is_idempotent(tmp_path):
    rt, _, _, _, aid, _ = prepared(tmp_path)
    first = submit(rt, aid)
    second = submit(rt, aid)
    assert second["status"] == first["status"] == "PENDING"
    assert len(rt.store.state_syncs()) == 1


def test_HS237_10_sync_id_conflict_fails_without_mutation(tmp_path):
    rt, _, _, _, aid, _ = prepared(tmp_path)
    submit(rt, aid)
    with pytest.raises(ValueError, match="different host state snapshot"):
        submit(rt, aid, state={"cash": 1, "food": 2})
    assert rt.store.last_index() == 0 and rt.store.state_sync("host-sync-1")["status"] == "PENDING"


def test_HS237_11_stale_or_nonmonotonic_revision_fails_closed(tmp_path):
    rt, _, _, _, aid, _ = prepared(tmp_path)
    submit(rt, aid, sync_id="one", revision=4)
    rt.run_cycle()
    with pytest.raises(ValueError, match="increase monotonically"):
        submit(rt, aid, sync_id="two", revision=3)
    assert len(rt.store.state_syncs()) == 1 and rt.store.state_sync("one")["status"] == "APPLIED"


@pytest.mark.parametrize("admissions", [[], ["unknown-admission"]], ids=["missing", "unknown"])
def test_HS237_12_missing_or_unknown_admission_fails_closed(tmp_path, admissions):
    rt, _, _, _, _, _ = prepared(tmp_path)
    with pytest.raises(ValueError):
        rt.synchronize_state({"cash": 1}, "sync", "host-ledger", 1, 2, admissions)
    assert rt.store.state_syncs() == []


def test_HS237_12_unsettled_admission_fails_closed(tmp_path):
    rt, _, _, _, aid, _ = prepared(tmp_path)
    rt.store.db.execute("UPDATE admissions SET phase='ENTERING' WHERE admission_id=?", (aid,))
    with pytest.raises(ValueError, match="not RECONCILED_EFFECT"):
        submit(rt, aid)
    assert rt.store.state_syncs() == []


def test_HS237_13_no_effect_admission_cannot_authorize_sync(tmp_path):
    rt, provider, _, _, _, _ = prepared(tmp_path)
    # Change the settled journal phase only to emulate a valid no-effect branch;
    # synchronization must reject the admission before writing a sync record.
    aid = rt.store.admissions()[0]["admission_id"]
    rt.store.db.execute("UPDATE admissions SET phase='RECONCILED_NO_EFFECT' WHERE admission_id=?", (aid,))
    with pytest.raises(ValueError, match="not RECONCILED_EFFECT"):
        submit(rt, aid)
    assert rt.store.state_syncs() == [] and provider.calls == 1


@pytest.mark.parametrize("state", [{}, [], {"cash": float("nan"), "food": 4}], ids=["incomplete", "wrong-type", "nonfinite"])
def test_HS237_14_malformed_or_missing_snapshot_fails_closed(tmp_path, state):
    rt, _, _, _, aid, _ = prepared(tmp_path)
    with pytest.raises((ValueError, TypeError)):
        submit(rt, aid, state=state)
    assert rt.store.state_syncs() == []


def test_HS237_14_missing_snapshot_fails_closed(tmp_path):
    rt, _, _, _, aid, _ = prepared(tmp_path)
    with pytest.raises(ValueError, match="complete object"):
        rt.synchronize_state(None, "sync", "host-ledger", 1, 2, [aid])
    assert rt.store.state_syncs() == []


def test_HS237_15_recovery_checkpoint_blocks_sync(tmp_path):
    rt, _, _, _, aid, _ = prepared(tmp_path)
    rt.store.put_checkpoint({"test": "pending"})
    with pytest.raises(sqlite3.IntegrityError, match="recovery checkpoint"):
        submit(rt, aid)
    assert rt.store.state_syncs() == []


def test_HS237_16_model_api_unused_has_no_change(tmp_path):
    from scenarios import cycle, scenario
    scenario = scenario([cycle()])
    model = Runtime.from_scenario(scenario, store=str(tmp_path / "model.sqlite"))
    result = model.run_cycle()
    assert result["profile"] == "MODEL"
    assert not any(e["stage"] == "state_snapshot" for e in result["invocations"])
    assert hasattr(model, "synchronize_state")  # additive method; GOVERNED check is the boundary
    with pytest.raises(ValueError, match="GOVERNED permission-required"):
        model.synchronize_state({"x": 1}, "s", "h", 1, 0, ["a"])
