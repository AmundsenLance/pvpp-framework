"""HS241 bounded recovery regression and evidence tests; not real-host qualification."""
import copy
import json
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace
import pytest
from pvpp_runtime import Runtime
from pvpp_runtime.recovery import RecoveryBlocked
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_recovery_state_sync_238 import checkpointed_run, replace_checkpoint
from test_recovery_state_sync_239 import durable_snapshot
from test_state_sync_237 import prepared, submit


def test_HS241_01_valid_recovery_without_pending_host_sync(tmp_path):
    rt,provider,cfg,auth,aid,_=prepared(tmp_path)
    def fail_commit(*a,**kw): raise RuntimeError('interrupt')
    rt.store.commit_cycle=fail_commit
    with pytest.raises(RuntimeError,match='interrupt'):rt.run_cycle()
    record=rt.store.checkpoint()
    assert record is not None
    assert record['context'].get('state_sync') is None
    before=provider.count()
    session=Runtime.open_recovery(rt.store.path,cfg,provider,adapter=rt.adapter)
    session.recover_cycle(now=3)
    assert session.store.last_index()==1
    assert session.store.checkpoint() is None
    assert provider.count()==before
    session.close()

@pytest.mark.parametrize('damage', ['context_null','entries_null','blobs_null','context_list','entry_null','wrong_idx_type'])
def test_HS241_02_malformed_checkpoint_refuses_before_lookup_and_preserves_rows(tmp_path,damage):
    rt,provider,cfg,_,record=checkpointed_run(tmp_path)
    if damage=='context_null':record['context']=None
    elif damage=='entries_null':record['entries']=None
    elif damage=='blobs_null':record['blobs']=None
    elif damage=='context_list':record['context']=[]
    elif damage=='entry_null':record['entries'][0]=None
    else:record['context']['idx']='not-an-integer'
    replace_checkpoint(rt,record)
    before=durable_snapshot(rt)
    lookups=[]; original=provider.lookup
    provider.lookup=lambda admission:(lookups.append(admission),original(admission))[1]
    with pytest.raises(RecoveryBlocked):Runtime.open_recovery(rt.store.path,cfg,provider,adapter=rt.adapter)
    assert lookups==[]
    assert durable_snapshot(rt)==before
    assert rt.store.db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'

@pytest.mark.parametrize('status,applied', [('APPLIED',1),('APPLIED',None)])
def test_HS241_03_stale_sync_lifecycle_rejected(tmp_path,status,applied):
    rt,provider,cfg,_,record=checkpointed_run(tmp_path)
    rt.store.db.execute('UPDATE state_syncs SET status=?,applied_cycle=? WHERE sync_id=?',(status,applied,'host-sync-1'))
    rt.store.db.commit()
    before=durable_snapshot(rt)
    lookups=[]; original=provider.lookup
    provider.lookup=lambda admission:(lookups.append(admission),original(admission))[1]
    with pytest.raises(RecoveryBlocked,match='STATE_SYNC'):Runtime.open_recovery(rt.store.path,cfg,provider,adapter=rt.adapter)
    assert lookups==[]
    assert durable_snapshot(rt)==before


def test_HS241_04_checkpoint_loading_preserves_exception_cause(tmp_path):
    rt,provider,cfg,_,record=checkpointed_run(tmp_path)
    record['context']['idx']='bad-index'
    replace_checkpoint(rt,record)
    with pytest.raises(RecoveryBlocked,match='CHECKPOINT_EVIDENCE_INVALID') as exc:
        Runtime.open_recovery(rt.store.path,cfg,provider,adapter=rt.adapter)
    assert exc.value.__cause__ is not None

# HS241-05: Existing durable provider effect must not be re-dispatched during
# checkpoint recovery; this fixture has a real SQLite-backed signed receipt.
def test_HS241_05_recovery_of_previously_reconciled_effect_does_not_dispatch(tmp_path):
    from test_recovery_interruption_240 import checkpointed_with_auth
    rt, provider, cfg, _ = checkpointed_with_auth(tmp_path)
    before = provider.count()
    assert before == 1
    calls = []
    original_execute = provider.execute
    def forbidden_execute(*args, **kwargs):
        calls.append((args,kwargs))
        raise AssertionError('duplicate effect dispatch')
    provider.execute = forbidden_execute
    session = Runtime.open_recovery(rt.store.path,cfg,provider,adapter=rt.adapter)
    result = session.recover_cycle(now=3)
    assert result['S_before'] == {'cash':38,'food':14}
    assert provider.count() == before
    assert calls == []
    assert session.store.checkpoint() is None
    session.close()
    provider.execute = original_execute

# HS241-06: Existing provider effect remains durable after a completed recovery,
# and a second recovery cannot re-open the committed cycle.
def test_HS241_06_provider_ledger_preserved_on_recovery_retry(tmp_path):
    from test_recovery_interruption_240 import checkpointed_with_auth
    rt,provider,cfg,_ = checkpointed_with_auth(tmp_path)
    initial = provider.count()
    session=Runtime.open_recovery(rt.store.path,cfg,provider,adapter=rt.adapter)
    session.recover_cycle(now=3)
    before=durable_snapshot(SimpleNamespace(store=session.store))
    with pytest.raises(RecoveryBlocked,match='NO_CHECKPOINT'):
        Runtime.open_recovery(rt.store.path,cfg,provider,adapter=rt.adapter)
    assert provider.count()==initial
    assert durable_snapshot(SimpleNamespace(store=session.store))==before
    session.close()
