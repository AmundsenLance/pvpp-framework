"""Build 2.3.238 recovery checkpoint binding for staged host snapshots."""
import copy
import sqlite3
import sys
from pathlib import Path

import pytest

from pvpp_runtime import Runtime
from pvpp_runtime.recovery import RecoveryBlocked
from pvpp_runtime.trace import dumps, sha

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_state_sync_237 import prepared, submit


def checkpointed_run(tmp_path):
    rt, provider, cfg, auth, aid, _ = prepared(tmp_path)
    submit(rt, aid)
    def abort_commit(*args, **kwargs):
        raise RuntimeError("injected cycle commit interruption")
    rt.store.commit_cycle = abort_commit
    with pytest.raises(RuntimeError, match="commit interruption"):
        rt.run_cycle()
    record = rt.store.checkpoint()
    assert record is not None
    return rt, provider, cfg, aid, record


def replace_checkpoint(rt, record):
    rt.store.db.execute("DELETE FROM recovery_checkpoint WHERE id=1")
    rt.store.put_checkpoint(record)


def assert_recovery_refused_before_lookup(rt, provider, cfg):
    lookups = []
    original = provider.lookup
    provider.lookup = lambda admission: (lookups.append(admission), original(admission))[1]
    with pytest.raises(RecoveryBlocked, match="STATE_SYNC"):
        Runtime.open_recovery(rt.store.path, cfg, provider, adapter=rt.adapter)
    assert lookups == []
    assert rt.store.last_index() == 0
    assert rt.store.state_sync("host-sync-1")["status"] == "PENDING"
    assert rt.store.checkpoint() is not None


def test_HS238_01_checkpoint_snapshot_must_match_durable_pending_row(tmp_path):
    rt, provider, cfg, _, record = checkpointed_run(tmp_path)
    record["context"]["state_sync"]["snapshot"]["food"] += 5
    replace_checkpoint(rt, record)
    assert_recovery_refused_before_lookup(rt, provider, cfg)


def test_HS238_02_pending_sync_cannot_be_hidden_from_checkpoint(tmp_path):
    rt, provider, cfg, _, record = checkpointed_run(tmp_path)
    record["context"]["state_sync"] = None
    replace_checkpoint(rt, record)
    assert_recovery_refused_before_lookup(rt, provider, cfg)


def test_HS238_03_logged_state_source_must_match_staged_snapshot(tmp_path):
    rt, provider, cfg, _, record = checkpointed_run(tmp_path)
    event = next(e for e in record["entries"] if e.get("stage") == "state_snapshot")
    altered = {**record["context"]["state_sync"]["snapshot"], "food": 700}
    ref = sha(altered)
    record["blobs"][ref] = dumps(altered)
    event["output"] = ref
    replace_checkpoint(rt, record)
    assert_recovery_refused_before_lookup(rt, provider, cfg)


def test_HS238_04_effective_prestate_must_equal_staged_snapshot(tmp_path):
    rt, provider, cfg, _, record = checkpointed_run(tmp_path)
    record["context"]["X"]["S"]["food"] += 1
    replace_checkpoint(rt, record)
    assert_recovery_refused_before_lookup(rt, provider, cfg)
