"""Explicit interrupted-cycle recovery. No path in this module calls provider.execute.
Trusted single runtime owner; original pure trailing callbacks; build-235 checkpoint required.
"""
import copy
import threading
from pathlib import Path
from . import __version__
from . import governed as G
from .store import Store
from .trace import InvocationLog, canonical, sha, loads
from .audit import Recorder

class RecoveryBlocked(ValueError):
    """Required recovery evidence is absent, inconsistent or unavailable. Preserve the store."""


def _lookup(provider, admission, timeout):
    box = {}
    def call():
        try: box['receipt'] = provider.lookup(admission)
        except Exception as e: box['error'] = f'{type(e).__name__}: {e}'
    worker = threading.Thread(target=call, daemon=True)
    worker.start(); worker.join(timeout)
    if worker.is_alive(): raise RecoveryBlocked('LOOKUP_TIMEOUT; no absence inferred')
    if 'error' in box: raise RecoveryBlocked('LOOKUP_ERROR: '+box['error'])
    return box.get('receipt')


def recover_effects(events, admissions, store, cfg, provider, log, now):
    realized, records, used = [], [], set()
    for e in events:
        if 'policy' not in e and 'episode' not in e:
            realized.append(e); continue
        row = {'event': e['event'], 'policy': e.get('policy'), 'episode': e.get('episode')}
        if 'episode' in e:
            match = [a for a in admissions.values() if a['episode'] == e['episode'] and ('policy' not in e or a['policy'] == e['policy'])]
        else:
            match = [a for a in admissions.values() if a['policy'] == e['policy']]
        if len(match)>1:
            records.append({**row,'status':'REFUSED_AMBIGUOUS_EPISODE'}); continue
        if not match:
            records.append({**row,'status':'REFUSED_NO_ADMISSION'}); continue
        expected = match[0]; aid = expected['admission_id']
        if aid in used:
            records.append({**row,'status':'REFUSED_ADMISSION_CONSUMED','admission_id':aid}); continue
        used.add(aid)
        adm = store.admission(aid)
        if adm is None or any(adm[k] != expected[k] for k in ('unit','snapshot_id','episode','policy','point','record_id','grant')) or str(adm['t']) != str(expected['t']):
            raise RecoveryBlocked('ADMISSION_BINDING_MISMATCH')
        if adm['phase'] not in ('ENTERING','OBSERVED','RECONCILED_EFFECT'):
            raise RecoveryBlocked('EFFECT_NOT_ESTABLISHED: '+adm['phase'])
        grant = adm['grant']
        if not G._grant_interval_ok(grant) or not G.signature_ok(grant,cfg['trusted_issuers'].get(grant.get('issuer_id'))):
            raise RecoveryBlocked('GRANT_INVALID')
        digest=G.effect_digest(e)
        if adm['effect'] != e or adm['effect_sha256'] != digest:
            raise RecoveryBlocked('EFFECT_RECORD_INTEGRITY')
        request={k:adm[k] for k in ('admission_id','episode','policy','record_id','grant')}
        receipt=_lookup(provider,request,cfg['provider']['timeout_seconds'])
        try: valid_receipt=G.receipt_ok(receipt,adm,digest,cfg['provider']['trusted_keys'])
        except (TypeError,ValueError,KeyError): valid_receipt=False
        if not valid_receipt:
            raise RecoveryBlocked('RECEIPT_MISSING_OR_INVALID; no absence inferred')
        log.record('EXTERNAL','lookup','PROVIDER',{'admission':request},{'receipt':receipt})
        if adm['phase']=='ENTERING':store.settle(aid,'RECONCILED_EFFECT','RECOVERY_SIGNED_RECEIPT_VERIFIED',now)
        elif adm['phase']=='RECONCILED_EFFECT' and not store.has_reconciliation(aid):
            raise RecoveryBlocked('SETTLED_ROW_MISSING')
        realized.append(e);records.append({**row,'status':'VERIFIED','admission_id':aid})
    return realized, [], records


def _validate_deferred_checkpoint(store, cfg, decision):
    """C4 (R-25): the saved checkpoint of a deferred cycle, checked as RecoverySession._load_checkpoint checks a legacy one,
    plus the deferred identity. Returns the checkpoint record; raises RecoveryBlocked on any mismatch."""
    from types import SimpleNamespace
    record=store.checkpoint()
    if record is None:raise RecoveryBlocked('NO_CHECKPOINT')
    if sha(record) != decision['checkpoint_hash']:raise RecoveryBlocked('CHECKPOINT_HASH_MISMATCH')
    ids=record.get('deferred')
    if not isinstance(ids,dict) or ids.get('decision_id') != decision['decision_id'] or ids.get('proposal_id') != decision['proposal_id']:
        raise RecoveryBlocked('DEFERRED_IDENTITY_MISMATCH')
    c=record['context']
    if c['version'] != __version__:raise RecoveryBlocked('CHECKPOINT_VERSION_MISMATCH')
    if c['run_id'] != store.meta('run_id') or c['unit'] != store.meta('unit') or c['P'] != store.meta('profile'):
        raise RecoveryBlocked('RUN_BINDING_MISMATCH')
    if cfg is None or canonical(cfg) != c['cfg']:raise RecoveryBlocked('CONFIGURATION_MISMATCH')
    idx=c['idx'];last=store.last_index()
    if last != (idx-1 if idx else None) or idx != decision['cycle_index']:raise RecoveryBlocked('CYCLE_POSITION_MISMATCH')
    if store.state(idx-1) != c['pre_state'] or c['pre_state']['cycle'] != idx:raise RecoveryBlocked('PRESTATE_MISMATCH')
    for ref,body in record['blobs'].items():
        if sha(loads(body)) != ref:raise RecoveryBlocked('CHECKPOINT_BLOB_INTEGRITY')
    for i,e in enumerate(record['entries']):
        if e['seq'] != i or any(e[k] not in record['blobs'] for k in ('input','output')):
            raise RecoveryBlocked('CHECKPOINT_LOG_INTEGRITY')
    RecoverySession._check_state_sync_checkpoint(SimpleNamespace(store=store),record,c,idx)
    return record


class RecoverySession:
    """Recovery only. Holds no environment or authority source and cannot start a new cycle."""
    def __init__(self,path,governance,provider,adapter,learn,remember):
        if not Path(path).is_file():raise RecoveryBlocked('STORE_MISSING')
        self.store=Store(str(path));self.cfg=G.check_config(governance)
        self.provider,self.adapter,self.learn,self.remember=provider,adapter,learn,remember
        self._load()

    def _load(self):
        try:
            return self._load_checkpoint()
        except RecoveryBlocked:
            raise
        except Exception as exc:
            # RecoverySession exposes one fail-closed error contract for malformed
            # checkpoint structures as well as semantic evidence mismatches. Keep
            # the original exception as the cause for diagnostics.
            raise RecoveryBlocked('CHECKPOINT_EVIDENCE_INVALID') from exc

    def _load_checkpoint(self):
        record=self.store.checkpoint()
        if record is None:raise RecoveryBlocked('NO_CHECKPOINT; completed or legacy journal requires separate investigation')
        if 'deferred' in record:raise RecoveryBlocked('DEFERRED_CHECKPOINT')
        c=record['context']
        if c['version'] != __version__:raise RecoveryBlocked('CHECKPOINT_VERSION_MISMATCH')
        if c['run_id'] != self.store.meta('run_id') or c['unit'] != self.store.meta('unit') or c['P'] != self.store.meta('profile'):
            raise RecoveryBlocked('RUN_BINDING_MISMATCH')
        if self.cfg is None or canonical(self.cfg) != c['cfg']:raise RecoveryBlocked('CONFIGURATION_MISMATCH')
        idx=c['idx'];last=self.store.last_index()
        if last != (idx-1 if idx else None):raise RecoveryBlocked('CYCLE_POSITION_MISMATCH')
        if self.store.state(idx-1) != c['pre_state'] or c['pre_state']['cycle'] != idx:
            raise RecoveryBlocked('PRESTATE_MISMATCH')
        for ref,body in record['blobs'].items():
            if sha(loads(body)) != ref:raise RecoveryBlocked('CHECKPOINT_BLOB_INTEGRITY')
        for i,e in enumerate(record['entries']):
            if e['seq'] != i or any(e[k] not in record['blobs'] for k in ('input','output')):
                raise RecoveryBlocked('CHECKPOINT_LOG_INTEGRITY')
        self._check_state_sync_checkpoint(record,c,idx)
        return record

    def _check_state_sync_checkpoint(self,record,c,idx):
        """Bind a recovered host snapshot to its durable pending row and logged source event.

        The checkpoint is an input to recovery, so its checksum alone is not a
        substitute for cross-checking it against the separately staged sync row.
        This runs during session construction, before any provider lookup.
        """
        try:
            staged=self.store.pending_state_sync(idx)
            sync=c.get('state_sync')
            # Identify source-event candidates by their canonical identity, stage,
            # or content-addressed metadata. This catches malformed variants whose
            # phase, stage, or operator was altered independently.
            events=[]
            for e in record['entries']:
                input_record=loads(record['blobs'][e['input']])
                metadata_candidate=(isinstance(input_record,dict) and
                                    {'sync_id','target_cycle','snapshot_sha256'}.issubset(input_record))
                if (e.get('operator')=='STATE_SOURCE' or e.get('stage')=='state_snapshot' or
                        metadata_candidate):
                    events.append(e)
            if sync is None:
                if staged is not None or events:
                    raise RecoveryBlocked('STATE_SYNC_CHECKPOINT_MISSING')
                return
            if not isinstance(sync,dict) or staged is None or staged.get('sync_id')!=sync.get('sync_id'):
                raise RecoveryBlocked('STATE_SYNC_DURABLE_ROW_MISSING')
            durable=self.store.state_sync(sync['sync_id'])
            if durable is None or durable['status']!='PENDING' or durable['applied_cycle'] is not None:
                raise RecoveryBlocked('STATE_SYNC_NOT_PENDING')
            if sync!=durable or durable['unit']!=c['unit'] or durable['run_id']!=c['run_id'] or durable['target_cycle']!=idx:
                raise RecoveryBlocked('STATE_SYNC_CHECKPOINT_BINDING_MISMATCH')
            if durable['base_state_sha256']!=sha(c['pre_state']['S']) or c['S_before']!=durable['snapshot'] or c['X']['S']!=durable['snapshot']:
                raise RecoveryBlocked('STATE_SYNC_EFFECTIVE_PRESTATE_MISMATCH')
            if len(events)!=1:
                raise RecoveryBlocked('STATE_SYNC_SOURCE_EVENT_MISMATCH')
            event=events[0]
            if (event.get('phase')!='EXTERNAL' or event.get('stage')!='state_snapshot' or
                    event.get('operator')!='STATE_SOURCE' or event.get('seq')!=0):
                raise RecoveryBlocked('STATE_SYNC_SOURCE_EVENT_IDENTITY_MISMATCH')
            metadata=loads(record['blobs'][event['input']])
            snapshot=loads(record['blobs'][event['output']])
            keys=('sync_id','unit','run_id','target_cycle','source_id','source_revision','observed_at',
                  'base_state_sha256','snapshot_sha256','admission_ids')
            expected={k:durable[k] for k in keys}
            if metadata!=expected or snapshot!=durable['snapshot'] or sha(snapshot)!=durable['snapshot_sha256']:
                raise RecoveryBlocked('STATE_SYNC_SOURCE_EVENT_MISMATCH')
        except RecoveryBlocked:
            raise
        except Exception as exc:
            raise RecoveryBlocked('STATE_SYNC_EVIDENCE_INVALID') from exc

    def recover_cycle(self,now):
        """Verify actual effects, finish the saved cycle, atomically commit state and retire checkpoint.
        Missing receipts never become no-effect assertions. Trailing callbacks must be original and pure.
        """
        if not G._finite_time(now):raise RecoveryBlocked('RECOVERY_TIME_INVALID')
        record=self._load();c=copy.deepcopy(record['context'])
        if self.adapter is None:raise RecoveryBlocked('TRAILING_ADAPTER_REQUIRED')
        from .api import Runtime
        rt=Runtime.__new__(Runtime)
        rt.store=self.store;rt.unit=c['unit'];rt.profile=c['P'];rt.run_id=c['run_id'];rt.state=c['pre_state']
        rt.governance=self.cfg;rt._applied=self.store.meta('governance_applied');rt._pending=None
        rt.provider=self.provider;rt.adapter=self.adapter;rt.env=rt.authority=None;rt.results=[]
        rt.learn=self.learn;rt.remember=self.remember
        if hasattr(rt.adapter,'begin'):rt.adapter.begin(c['idx'])
        log=InvocationLog();log.entries=copy.deepcopy(record['entries']);log.blobs=copy.deepcopy(record['blobs'])
        result=rt._finish_cycle(c,log,Recorder(rt.adapter,log,'ADAPTER'),
                                recovery={'method':'SAVED_CYCLE_AND_SIGNED_RECEIPTS','now':now,'effect_dispatch':False})
        return result

    def close(self):self.store.close()
