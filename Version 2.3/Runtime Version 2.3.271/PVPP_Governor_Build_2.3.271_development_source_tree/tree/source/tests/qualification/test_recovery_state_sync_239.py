"""Build 2.3.239 recovery success, event identity and preservation qualification."""
import copy
import sys
from pathlib import Path

import pytest

from pvpp_runtime import Runtime
from pvpp_runtime.recovery import RecoveryBlocked
from pvpp_runtime.trace import dumps, sha

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_recovery_state_sync_238 import checkpointed_run, replace_checkpoint


def durable_snapshot(rt):
    db=rt.store.db
    names=[r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    result={}
    for name in names:
        first=db.execute(f'PRAGMA table_info("{name}")').fetchone()[1]
        result[name]=db.execute(f'SELECT * FROM "{name}" ORDER BY "{first}"').fetchall()
    return result


def assert_recovery_refused_without_mutation(rt,provider,cfg,*,pending_state="PENDING"):
    lookups=[]
    original=provider.lookup
    provider.lookup=lambda admission:(lookups.append(admission),original(admission))[1]
    before=durable_snapshot(rt)
    with pytest.raises(RecoveryBlocked,match="STATE_SYNC"):
        Runtime.open_recovery(rt.store.path,cfg,provider,adapter=rt.adapter)
    assert lookups==[]
    assert durable_snapshot(rt)==before
    assert rt.store.last_index()==0
    if pending_state=="PENDING":
        assert rt.store.state_sync("host-sync-1")["status"]=="PENDING"
        assert rt.store.checkpoint() is not None
    elif pending_state=="NONE":
        assert rt.store.pending_state_sync() is None
        assert rt.store.checkpoint() is not None
    elif pending_state=="WRONG_CYCLE":
        assert rt.store.db.execute("SELECT target_cycle FROM state_syncs WHERE sync_id='host-sync-1'").fetchone()[0]==2
        assert rt.store.checkpoint() is not None


def source_event(record):
    return next(e for e in record["entries"] if e.get("stage")=="state_snapshot")


def test_HS239_01_valid_pending_host_sync_recovers_and_commits(tmp_path):
    rt,provider,cfg,_,record=checkpointed_run(tmp_path)
    assert record["context"]["state_sync"]["status"]=="PENDING"
    assert provider.count()==1
    session=Runtime.open_recovery(rt.store.path,cfg,provider,adapter=rt.adapter)
    result=session.recover_cycle(now=3)
    assert result["S_before"]=={"cash":38,"food":14}
    assert session.store.last_index()==1
    assert session.store.state_sync("host-sync-1")["status"]=="APPLIED"
    assert session.store.state_sync("host-sync-1")["applied_cycle"]==1
    assert session.store.pending_state_sync() is None
    assert session.store.checkpoint() is None
    assert provider.count()==1
    session.close()


def test_HS239_02_operator_identity_is_required(tmp_path):
    rt,provider,cfg,_,record=checkpointed_run(tmp_path)
    source_event(record)["operator"]="UNEXPECTED_SOURCE"
    replace_checkpoint(rt,record)
    assert_recovery_refused_without_mutation(rt,provider,cfg)


def test_HS239_03_source_event_phase_is_required(tmp_path):
    rt,provider,cfg,_,record=checkpointed_run(tmp_path)
    source_event(record)["phase"]="TRANSITION"
    replace_checkpoint(rt,record)
    assert_recovery_refused_without_mutation(rt,provider,cfg)


def test_HS239_04_source_event_stage_is_required(tmp_path):
    rt,provider,cfg,_,record=checkpointed_run(tmp_path)
    source_event(record)["stage"]="unexpected_snapshot_stage"
    replace_checkpoint(rt,record)
    assert_recovery_refused_without_mutation(rt,provider,cfg)


def test_HS239_05_duplicate_source_event_is_rejected(tmp_path):
    rt,provider,cfg,_,record=checkpointed_run(tmp_path)
    duplicate=copy.deepcopy(source_event(record))
    duplicate["seq"]=len(record["entries"])
    record["entries"].append(duplicate)
    replace_checkpoint(rt,record)
    assert_recovery_refused_without_mutation(rt,provider,cfg)


def test_HS239_06_source_event_must_precede_other_invocations(tmp_path):
    rt,provider,cfg,_,record=checkpointed_run(tmp_path)
    event=source_event(record)
    record["entries"].remove(event)
    record["entries"].append(event)
    for i,e in enumerate(record["entries"]): e["seq"]=i
    replace_checkpoint(rt,record)
    assert_recovery_refused_without_mutation(rt,provider,cfg)


def test_HS239_07_applied_sync_cannot_be_recovered_as_pending(tmp_path):
    rt,provider,cfg,_,record=checkpointed_run(tmp_path)
    rt.store.db.execute("UPDATE state_syncs SET status='APPLIED', applied_cycle=1 WHERE sync_id='host-sync-1'")
    replace_checkpoint(rt,record)
    assert_recovery_refused_without_mutation(rt,provider,cfg,pending_state="NONE")


def test_HS239_08_sync_for_another_cycle_is_rejected(tmp_path):
    rt,provider,cfg,_,record=checkpointed_run(tmp_path)
    rt.store.db.execute("UPDATE state_syncs SET target_cycle=2 WHERE sync_id='host-sync-1'")
    replace_checkpoint(rt,record)
    assert_recovery_refused_without_mutation(rt,provider,cfg,pending_state="WRONG_CYCLE")


def test_HS239_09_malformed_durable_snapshot_is_rejected_without_mutation(tmp_path):
    rt,provider,cfg,_,record=checkpointed_run(tmp_path)
    rt.store.db.execute("UPDATE state_syncs SET snapshot_json='not-json' WHERE sync_id='host-sync-1'")
    replace_checkpoint(rt,record)
    assert_recovery_refused_without_mutation(rt,provider,cfg,pending_state="UNCHECKED")


def test_HS239_10_malformed_source_metadata_is_rejected(tmp_path):
    rt,provider,cfg,_,record=checkpointed_run(tmp_path)
    event=source_event(record)
    malformed=[]
    ref=sha(malformed)
    record["blobs"][ref]=dumps(malformed)
    event["input"]=ref
    replace_checkpoint(rt,record)
    assert_recovery_refused_without_mutation(rt,provider,cfg)
