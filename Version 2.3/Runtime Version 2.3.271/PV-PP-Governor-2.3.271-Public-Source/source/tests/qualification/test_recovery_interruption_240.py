"""Build 2.3.241 repeated recovery, crash-boundary and malformed-evidence tests."""
import copy
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from pvpp_runtime import Runtime
from pvpp_runtime.recovery import RecoveryBlocked
from pvpp_runtime.trace import dumps

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_recovery_state_sync_238 import checkpointed_run, replace_checkpoint
from test_recovery_state_sync_239 import durable_snapshot, source_event
from test_state_sync_237 import child_paths, prepared, resume_runtime, submit


def lookup_counter(provider):
    calls = []
    original = provider.lookup
    provider.lookup = lambda admission: (calls.append(admission), original(admission))[1]
    return calls


def checkpointed_with_auth(tmp_path):
    rt, provider, cfg, auth, aid, _ = prepared(tmp_path)
    submit(rt, aid)
    def abort_commit(*args, **kwargs):
        raise RuntimeError("injected commit interruption")
    rt.store.commit_cycle = abort_commit
    with pytest.raises(RuntimeError, match="commit interruption"):
        rt.run_cycle()
    assert rt.store.checkpoint() is not None
    return rt, provider, cfg, auth


def test_HS240_01_completed_recovery_cannot_be_repeated(tmp_path):
    rt, provider, cfg, _, _ = checkpointed_run(tmp_path)
    session = Runtime.open_recovery(rt.store.path, cfg, provider, adapter=rt.adapter)
    session.recover_cycle(now=3)
    assert session.store.last_index() == 1
    assert session.store.state_sync("host-sync-1")["status"] == "APPLIED"
    assert session.store.checkpoint() is None
    before = durable_snapshot(SimpleNamespace(store=session.store))
    lookups = lookup_counter(provider)
    with pytest.raises(RecoveryBlocked, match="NO_CHECKPOINT"):
        Runtime.open_recovery(rt.store.path, cfg, provider, adapter=rt.adapter)
    assert lookups == []
    assert durable_snapshot(SimpleNamespace(store=session.store)) == before
    assert session.store.db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert not session.store.db.in_transaction
    session.close()


def test_HS240_02_process_death_inside_recovery_commit_rolls_back_then_retry_succeeds(tmp_path):
    rt, provider, cfg, auth = checkpointed_with_auth(tmp_path)
    saved = {"cfg": cfg, "grants": auth.grants}
    (tmp_path / "restart.json").write_text(json.dumps(saved))
    store_path = Path(rt.store.path)
    rt.store.close()
    db = sqlite3.connect(store_path)
    db.executescript("CREATE TRIGGER crash240_before_cycle BEFORE INSERT ON cycles BEGIN SELECT crash240(); END;")
    db.commit(); db.close()
    child = '''import json,os,sys
from pathlib import Path
sys.path[:0]=sys.argv[2:]
from test_state_sync_237 import resume_runtime
from pvpp_runtime import Runtime
p=Path(sys.argv[1]);saved=json.loads((p/'restart.json').read_text())
rt,provider=resume_runtime(p/'run',saved)
session=Runtime.open_recovery(rt.store.path,saved['cfg'],provider,adapter=rt.adapter)
session.store.db.create_function('crash240',0,lambda:os._exit(85))
session.recover_cycle(now=3)
'''
    proc = subprocess.run([sys.executable, "-c", child, str(tmp_path), *child_paths()], timeout=30)
    assert proc.returncode == 85
    resumed, provider = resume_runtime(tmp_path / "run", saved)
    assert resumed.store.db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert resumed.store.last_index() == 0
    assert resumed.store.state_sync("host-sync-1")["status"] == "PENDING"
    assert resumed.store.checkpoint() is not None
    assert not resumed.store.db.in_transaction
    resumed.store.db.execute("DROP TRIGGER crash240_before_cycle")
    effect_count = provider.count()
    recovery = Runtime.open_recovery(resumed.store.path, cfg, provider, adapter=resumed.adapter)
    result = recovery.recover_cycle(now=4)
    assert result["S_before"] == {"cash": 38, "food": 14}
    assert recovery.store.last_index() == 1
    assert recovery.store.state_sync("host-sync-1")["status"] == "APPLIED"
    assert recovery.store.pending_state_sync() is None
    assert recovery.store.checkpoint() is None
    assert provider.count() == effect_count
    recovery.close()


def test_HS240_03_process_death_after_commit_refuses_repeat_without_mutation(tmp_path):
    rt, provider, cfg, auth = checkpointed_with_auth(tmp_path)
    saved = {"cfg": cfg, "grants": auth.grants}
    (tmp_path / "restart.json").write_text(json.dumps(saved))
    rt.store.close()
    child = '''import json,os,sys
from pathlib import Path
sys.path[:0]=sys.argv[2:]
from test_state_sync_237 import resume_runtime
from pvpp_runtime import Runtime
p=Path(sys.argv[1]);saved=json.loads((p/'restart.json').read_text())
rt,provider=resume_runtime(p/'run',saved)
session=Runtime.open_recovery(rt.store.path,saved['cfg'],provider,adapter=rt.adapter)
commit=session.store.commit_cycle
def exit_after_commit(*a,**k):
 commit(*a,**k);os._exit(86)
session.store.commit_cycle=exit_after_commit
session.recover_cycle(now=3)
'''
    proc = subprocess.run([sys.executable, "-c", child, str(tmp_path), *child_paths()], timeout=30)
    assert proc.returncode == 86
    resumed, provider = resume_runtime(tmp_path / "run", saved)
    assert resumed.store.db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert resumed.store.last_index() == 1
    assert resumed.store.state_sync("host-sync-1")["status"] == "APPLIED"
    assert resumed.store.pending_state_sync() is None
    assert resumed.store.checkpoint() is None
    before = durable_snapshot(SimpleNamespace(store=resumed.store))
    effect_count = provider.count()
    lookups = lookup_counter(provider)
    with pytest.raises(RecoveryBlocked, match="NO_CHECKPOINT"):
        Runtime.open_recovery(resumed.store.path, cfg, provider, adapter=resumed.adapter)
    assert lookups == []
    assert provider.count() == effect_count
    assert durable_snapshot(SimpleNamespace(store=resumed.store)) == before
    assert not resumed.store.db.in_transaction


def test_HS240_04_source_event_with_all_identity_markers_changed_is_rejected(tmp_path):
    rt, provider, cfg, _, record = checkpointed_run(tmp_path)
    event = source_event(record)
    event["operator"] = "UNEXPECTED_SOURCE"
    event["stage"] = "unexpected_snapshot_stage"
    event["phase"] = "TRANSITION"
    # Remove the metadata fingerprint so candidate recognition must fail closed
    # because the checkpoint still claims a pending synchronization.
    metadata = json.loads(record["blobs"][event["input"]])
    metadata.pop("sync_id"); metadata.pop("target_cycle"); metadata.pop("snapshot_sha256")
    from pvpp_runtime.trace import sha
    ref = sha(metadata)
    record["blobs"][ref] = dumps(metadata)
    event["input"] = ref
    replace_checkpoint(rt, record)
    before = durable_snapshot(rt)
    lookups = lookup_counter(provider)
    with pytest.raises(RecoveryBlocked, match="STATE_SYNC"):
        Runtime.open_recovery(rt.store.path, cfg, provider, adapter=rt.adapter)
    assert lookups == []
    assert durable_snapshot(rt) == before
    assert rt.store.db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


@pytest.mark.parametrize("damage", ["missing_context", "missing_seq", "malformed_blob"])
def test_HS240_05_malformed_checkpoint_is_normalized_and_preserved(tmp_path, damage):
    rt, provider, cfg, _, record = checkpointed_run(tmp_path)
    if damage == "missing_context":
        del record["context"]["idx"]
    elif damage == "missing_seq":
        del record["entries"][0]["seq"]
    else:
        record["blobs"][next(iter(record["blobs"]))] = "not-json"
    replace_checkpoint(rt, record)
    before = durable_snapshot(rt)
    lookups = lookup_counter(provider)
    with pytest.raises(RecoveryBlocked, match="CHECKPOINT_EVIDENCE_INVALID"):
        Runtime.open_recovery(rt.store.path, cfg, provider, adapter=rt.adapter)
    assert lookups == []
    assert durable_snapshot(rt) == before
    assert rt.store.db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert not rt.store.db.in_transaction
