"""Pinned local MODEL candidate evidence, not a Layer4A live-set attestation."""
import re
import sqlite3
from pathlib import Path
from .store import Store
from .trace import sha,canonical
from .api import Runtime
from .learning import default_learn,default_remember

class BindingRefused(ValueError):
    """The source or request cannot satisfy this bounded binding contract."""

def _need(condition,kind):
    if not condition:raise BindingRefused(kind)
def _record(value,keys,kind):
    _need(isinstance(value,dict) and set(value)==set(keys),kind)
def _id(value,reference=False):
    expression=r'[A-Za-z][A-Za-z0-9_-]{0,63}' if reference else r'[A-Za-z][A-Za-z0-9_]{0,63}'
    _need(isinstance(value,str) and re.fullmatch(expression,value,re.ASCII) is not None,'IDENTIFIER_PROFILE_REFUSED')
def _hex(value,length):
    return isinstance(value,str) and re.fullmatch('[0-9a-f]{'+str(length)+'}',value,re.ASCII) is not None

class _ReadOnlyStore(Store):
    def __init__(self,path):
        self.path=str(Path(path).resolve())
        self.db=sqlite3.connect(Path(self.path).as_uri()+'?mode=ro',uri=True,timeout=2)
        try:self.db.execute('BEGIN')  # one consistent read snapshot; no schema creation
        except Exception:
            self.db.close()
            raise

def _snapshot_request(value):
    """Copy only exact built-in JSON types; never preserve subclass behavior."""
    if type(value) is dict:
        _need(all(type(key) is str for key in value),'REQUEST_TYPE_INVALID')
        return {key:_snapshot_request(item) for key,item in value.items()}
    if type(value) is list:
        return [_snapshot_request(item) for item in value]
    _need(type(value) in (str,int,float,bool,type(None)),'REQUEST_TYPE_INVALID')
    return value

def _bind(store_path,pin,registry):
    from . import __version__
    _record(pin,['unit_id','run_id','cycle','snapshot_id','cycle_sha256','pre_state_sha256','post_state_sha256','profile_sha256'],'SOURCE_PIN_SHAPE')
    _id(pin['unit_id'])
    _need(_hex(pin['run_id'],32),'SOURCE_RUN_ID')
    _need(type(pin['cycle']) is int and pin['cycle']>=0,'SOURCE_CYCLE_INDEX')
    _need(isinstance(pin['snapshot_id'],str) and 0<len(pin['snapshot_id'])<=160 and pin['snapshot_id'].isascii(),'SOURCE_SNAPSHOT_ID')
    for key in ['cycle_sha256','pre_state_sha256','post_state_sha256','profile_sha256']:_need(_hex(pin[key],64),'SOURCE_PIN_HASH')
    _record(registry,['identifier_profile','registry_id','revision','registrations'],'REGISTRY_SHAPE')
    _need(registry['identifier_profile']=='ASCII_OPAQUE_V1','IDENTIFIER_PROFILE_REFUSED')
    _id(registry['registry_id']);_need(type(registry['revision']) is int and registry['revision']>0,'REGISTRY_REVISION')
    _need(isinstance(registry['registrations'],list),'REGISTRY_ROWS')
    classes=set()
    for row in registry['registrations']:
        _record(row,['class_id','candidate_id','counterparty_id'],'REGISTRATION_SHAPE')
        _id(row['class_id']);_id(row['candidate_id'],True);_id(row['counterparty_id'])
        _need(row['class_id'] not in classes,'DUPLICATE_CLASS_ID');classes.add(row['class_id'])
        _need(row['counterparty_id']!=pin['unit_id'],'SELF_COUNTERPARTY')
    store=_ReadOnlyStore(store_path)
    try:
        idx=pin['cycle']
        _need(store.last_index()==idx,'STALE_SOURCE_PIN')
        _need(store.meta('unit')==pin['unit_id'] and store.meta('run_id')==pin['run_id'] and store.cycle_run(idx)==pin['run_id'],'SOURCE_IDENTITY_MISMATCH')
        result=store.cycle(idx);pre=store.state(idx-1);post=store.state(idx);profile=store.meta('profile')
        for key,value in [('cycle_sha256',result),('pre_state_sha256',pre),('post_state_sha256',post),('profile_sha256',profile)]:
            _need(sha(value)==pin[key],'SOURCE_PIN_MISMATCH')
        _need(result['cycle']==idx and result['snapshot_id']==pin['snapshot_id'],'SOURCE_SNAPSHOT_MISMATCH')
        _need(result['version']==__version__ and store.meta('version')==__version__,'SOURCE_VERSION_UNSUPPORTED')
        _need(result['profile']=='MODEL' and result['governance'] is None and not store.has_admissions(),'SOURCE_PROFILE_UNSUPPORTED')
        _need(result['outcome']=='SELECTED' and result['rebuild'] is None and not result['validation'] and 'recovery' not in result,'SOURCE_SCOPE_UNSUPPORTED')
        _need(store.db.execute('select 1 from recovery_checkpoint limit 1').fetchone() is None,'SOURCE_CHECKPOINT_PENDING')
        _need(store.db.execute("select 1 from state_syncs where status='PENDING' limit 1").fetchone() is None,'SOURCE_SYNC_PENDING')
        _need(not any(e['stage']=='state_snapshot' for e in result['invocations']),'SOURCE_SYNC_UNSUPPORTED')
        # Replay uses only recorded adapter/environment replies and fixed pure
        # defaults. No original callbacks, authority source or provider is used.
        replay_runtime=Runtime.__new__(Runtime)
        replay_runtime.unit=pin['unit_id'];replay_runtime.profile=profile;replay_runtime.store=store
        replay_runtime.learn=default_learn;replay_runtime.remember=default_remember
        replay=replay_runtime.replay(idx)
        _need(all(part['match'] for part in replay.values()),'SOURCE_REPLAY_MISMATCH')
        stages={}
        for name in ['GRAPH','PI','PI_COMPLETENESS','CONSTRAINTS','PROJECTION','ADEQUACY']:
            events=[e for e in result['invocations'] if e['phase']=='DECIDE' and e['stage']==name]
            _need(len(events)==1 and events[0]['operator']==name,'SOURCE_STAGE_IDENTITY')
            e=events[0];stages[name]={'input':e['input'],'output':e['output'],'record':store.blob(e['output'])}
        _need(stages['PI_COMPLETENESS']['record']['route']=='PROCEED','CANDIDATE_COMPLETENESS_UNSETTLED')
        candidates={c['id']:c for c in stages['PI']['record']['candidates']}
        _need(len(candidates)==len(stages['PI']['record']['candidates']),'DUPLICATE_SOURCE_CANDIDATE')
        result_rows={}
        for row in registry['registrations']:
            cid=row['candidate_id'];_need(cid in candidates,'CANDIDATE_NOT_IN_PI')
            candidate=candidates[cid];reasons=[]
            if candidate['family'] not in stages['GRAPH']['record']['families_present']:reasons.append('GRAPH_FAMILY_NOT_RECORDED')
            valid=cid in stages['CONSTRAINTS']['record']['valid']
            if not valid:reasons.append('CONSTRAINTS_NOT_VALID')
            adequacy=stages['ADEQUACY']['record'].get(cid)
            cls=adequacy['class'] if adequacy else None
            if cls not in ['ROBUSTLY_ADEQUATE','RISK_TOLERANT_ADEQUATE']:reasons.append('ADEQUACY_NOT_QUALIFIED')
            result_rows[row['class_id']]={'candidate_id':cid,'counterparty_id':row['counterparty_id'],'family':candidate['family'],
                'qualified':not reasons,'qualification_reasons':reasons,'adequacy_class':cls,'flags':adequacy['flags'] if adequacy else []}
        out={'scope':'CANDIDATE_EVIDENCE_ONLY','source_pin':pin,'source_profile':'MODEL','identifier_profile':'ASCII_OPAQUE_V1',
             'registry_association':'CALLER_DECLARED_NOT_SEMANTICALLY_VERIFIED','registry_sha256':sha(registry),
             'source_trust':'CALLER_PINNED_LOCAL_STORE; NOT AUTHENTICATED_HOST_EVIDENCE','replay':replay,
             'candidate_support':'PI + GRAPH_FAMILY + CONSTRAINTS + ADEQUACY; NOT POLICY_EDGE OR JOINT_LIVENESS_PROOF',
             'candidates':dict(sorted(result_rows.items())),
             'stage_refs':{k:{'input':v['input'],'output':v['output']} for k,v in stages.items()},
             'context_refs':{k:sha(pre[k]) for k in ['S','K','M','Com','Act']}}
        out=canonical(out);out['export_sha256']=sha(out);return out
    finally:store.close()

def bind_candidate_evidence(store_path,source_pin,registry):
    """Read only; raises BindingRefused without a partial export on refusal.

    Only latest clean current-version MODEL cycles reproducible with pure
    defaults are supported. Pins must come from a caller-trusted source.
    Registry semantics, real world evidence and counterpart identity are not
    verified. No alignment, live set, selection or authority is produced.
    """
    try:return _bind(store_path,_snapshot_request(source_pin),_snapshot_request(registry))
    except BindingRefused:raise
    except Exception as error:
        raise BindingRefused('SOURCE_OR_REQUEST_INVALID') from error
