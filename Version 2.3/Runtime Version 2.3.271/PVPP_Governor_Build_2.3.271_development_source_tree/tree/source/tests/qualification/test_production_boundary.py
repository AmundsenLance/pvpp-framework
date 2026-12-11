"""Controlled scenario adapter; real durable effects and real process termination."""
import json,subprocess,sys,sqlite3
from pathlib import Path
from fractions import Fraction
from concurrent.futures import ThreadPoolExecutor
import pytest
import pvpp_runtime
from pvpp_runtime import Runtime
from pvpp_runtime.governed import verify_authority,check_config,ReconciliationUnknown
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'e2e'))
from reference_host import setup,grant,key,config,Authority,LedgerProvider,scenario
BAD=[float('nan'),float('inf'),float('-inf'),True,'0',[]]
@pytest.mark.parametrize('field',['valid_from','valid_until'])
@pytest.mark.parametrize('value',BAD)
def test_malformed_signed_validity_never_executes(tmp_path,field,value):
    rt,p,*_=setup(tmp_path,{field:value});r=rt.run_cycle()
    assert r['entry']['result']=='NOT_EXECUTED/GOVERNANCE_BLOCKED'
    assert p.calls==p.count()==0 and rt.store.admissions()==[]
@pytest.mark.parametrize('value',BAD)
def test_malformed_revocation_cannot_authorize(tmp_path,value):
    rt,p,*_=setup(tmp_path,revoked=value);r=rt.run_cycle()
    assert r['entry']['result']=='NOT_EXECUTED/GOVERNANCE_BLOCKED' and p.calls==p.count()==0
@pytest.mark.parametrize('value',BAD)
def test_invalid_reconciliation_clock_cannot_settle(tmp_path,value):
    rt,p,*_=setup(tmp_path,mode='before_commit_error');rt.run_cycle();a=rt.store.admissions()[0]
    with pytest.raises(ValueError,match='finite'):rt.reconcile(a['admission_id'],now=value)
    assert rt.store.admission(a['admission_id'])['phase']=='ENTERING' and rt.store.reconciliations()==[]
    assert p.calls==1 and p.count()==0
@pytest.mark.parametrize('value',BAD)
def test_invalid_verification_clock_never_valid(value):
    iss=key();rec=grant(iss);ev=Authority([rec]).evidence(rec,0)
    v=verify_authority(rec,ev,{'unit_id':'i','snapshot_id':'i-t0','subject':'S-buy','purpose':'EXECUTE'},{'issuer':iss.public_b64},value)
    assert v['status']=='UNRESOLVED' and v['reasons']==['CURRENT_TIME_INVALID']
@pytest.mark.parametrize('field',['timeout_seconds','expiry_margin'])
@pytest.mark.parametrize('value',BAD+[-1])
def test_bad_provider_timing_rejected(field,value):
    c=config(key(),key());c['provider'][field]=value
    with pytest.raises(ValueError,match=field):check_config(c)
def test_zero_timeout_rejected_zero_margin_supported():
    c=config(key(),key());c['provider']['timeout_seconds']=0
    with pytest.raises(ValueError):check_config(c)
    c['provider']['timeout_seconds']=1;c['provider']['expiry_margin']=0
    assert check_config(c)==c
@pytest.mark.parametrize('t,status',[(0,'VALID'),(10,'VALID'),(Fraction(1,2),'VALID'),(-1,'INVALID'),(11,'INVALID')])
def test_finite_interval_boundaries(t,status):
    iss=key();rec=grant(iss);ev=Authority([rec]).evidence(rec,0)
    assert verify_authority(rec,ev,{'unit_id':'i','snapshot_id':'i-t0','subject':'S-buy','purpose':'EXECUTE'},{'issuer':iss.public_b64},t)['status']==status
@pytest.mark.parametrize('over',[{'unit_id':'other'},{'decision_snapshot_id':'wrong'},{'subject_ref':'other'},{'valid_until':-1,'valid_from':-2},{'valid_from':2},{'valid_from':10,'valid_until':1},{'issuer_id':[]}])
def test_denial_controls_no_effect(tmp_path,over):
    rt,p,*_=setup(tmp_path,over);rt.run_cycle();assert p.calls==p.count()==0
@pytest.mark.parametrize('kind',['missing','revoked','unavailable','forged'])
def test_authority_controls_no_effect(tmp_path,kind):
    rt,p,iss,prov,cfg,auth=setup(tmp_path)
    if kind=='missing':auth.grants=[]
    if kind=='revoked':auth.revoked=0
    if kind=='unavailable':auth.available=False
    if kind=='forged':auth.grants[0]['valid_until']=99
    rt.run_cycle();assert p.calls==p.count()==0

def test_valid_effect_duplicate_event_and_replay(tmp_path):
    rt,p,*_=setup(tmp_path,duplicate=True);r=rt.run_cycle()
    assert p.count()==p.calls==1
    assert [e['status'] for e in r['governance']['effects']]==['VERIFIED','REFUSED_ADMISSION_CONSUMED']
    assert rt.store.admissions()[0]['phase']=='OBSERVED'
    assert all(v['match'] for v in rt.replay(0).values())
def test_timeout_reconciles_actual_commit_without_retry(tmp_path):
    rt,p,*_=setup(tmp_path,mode='timeout_after_commit');r=rt.run_cycle()
    assert r['governance']['effects'][0]['status']=='INDETERMINATE'
    assert p.finished.wait(2) and p.count()==1
    a=rt.store.admissions()[0];out=rt.reconcile(a['admission_id'],now=0)
    assert out['status']=='RECONCILED_EFFECT' and out['layer1_handoff'] is False
    assert rt.reconcile(a['admission_id'])['basis']=='ALREADY_SETTLED'
    assert p.calls==1 and p.count()==1 and len(rt.store.reconciliations())==1

def test_late_confirmed_effect_is_not_incorporated_after_cycle_commit(tmp_path):
    """A late receipt settles the admission but cannot rewrite the committed Layer 1 state."""
    rt,p,*_=setup(tmp_path,mode='timeout_after_commit',n=2)
    first=rt.run_cycle()
    assert first['governance']['effects'][0]['status']=='INDETERMINATE'
    assert p.finished.wait(2) and p.count()==1
    committed=rt.store.cycle(0);committed_state=rt.store.state(0);adm=rt.store.admissions()[0]
    out=rt.reconcile(adm['admission_id'],now=0)
    assert out['status']=='RECONCILED_EFFECT' and out['layer1_handoff'] is False
    assert rt.store.cycle(0)==committed and rt.store.state(0)==committed_state
    assert rt.store.admission(adm['admission_id'])['phase']=='RECONCILED_EFFECT'
    second=rt.run_cycle()
    assert second['S_before']==first['S']
    assert rt.replay(0)['reexecution']['match'] is True

def test_before_commit_failure_and_expiry(tmp_path):
    rt,p,*_=setup(tmp_path,mode='before_commit_error');rt.run_cycle();a=rt.store.admissions()[0]
    assert rt.reconcile(a['admission_id'],now=10)['status']=='UNKNOWN'
    assert rt.reconcile(a['admission_id'],now=12)['status']=='RECONCILED_NO_EFFECT'
    assert p.count()==0 and p.calls==1

def test_tampered_receipt_then_authentic_lookup(tmp_path):
    rt,p,*_=setup(tmp_path,mode='tampered_receipt');r=rt.run_cycle()
    assert r['governance']['effects'][0]['status']=='INDETERMINATE' and p.count()==1
    assert rt.reconcile(rt.store.admissions()[0]['admission_id'])['status']=='RECONCILED_EFFECT'
    assert p.calls==p.count()==1

def test_journal_tampering_cannot_settle(tmp_path):
    rt,p,*_=setup(tmp_path,mode='tampered_receipt');rt.run_cycle();a=rt.store.admissions()[0]
    rt.store.db.execute('UPDATE admissions SET effect_json=? WHERE admission_id=?',('{}',a['admission_id']));rt.store.db.commit()
    with pytest.raises(ReconciliationUnknown,match='EFFECT_RECORD_INTEGRITY'):rt.reconcile(a['admission_id'])
    assert rt.store.admission(a['admission_id'])['phase']=='ENTERING'
@pytest.mark.parametrize('field',['valid_from','valid_until'])
def test_legacy_nonfinite_grant_cannot_settle(tmp_path,field):
    rt,p,iss,*_=setup(tmp_path,mode='before_commit_error');rt.run_cycle();a=rt.store.admissions()[0]
    rec=iss.sign({**a['grant'],field:float('nan')})
    rt.store.db.execute('UPDATE admissions SET grant_json=? WHERE admission_id=?',(json.dumps(rec),a['admission_id']));rt.store.db.commit()
    with pytest.raises(ReconciliationUnknown,match='GRANT_MALFORMED'):rt.reconcile(a['admission_id'],now=12)
    assert rt.store.admission(a['admission_id'])['phase']=='ENTERING'

def test_provider_duplicate_race_one_effect(tmp_path):
    rt,p,*_=setup(tmp_path);rt.run_cycle();a=rt.store.admissions()[0]
    with ThreadPoolExecutor(max_workers=8) as pool:receipts=list(pool.map(lambda _:p.execute(a,a['effect']),range(100)))
    assert p.count()==1 and all(x==receipts[0] for x in receipts)

def test_process_crash_after_commit_reconciles_without_retry(tmp_path):
    root=Path(__file__).resolve().parents[1];runtime_root=str(Path(pvpp_runtime.__file__).resolve().parent.parent)
    code='''import sys,json
from pathlib import Path
sys.path[:0]=sys.argv[2:]
from reference_host import setup
p=Path(sys.argv[1]);rt,provider,iss,prov,cfg,auth=setup(p,n=2)
(p/'restart.json').write_text(json.dumps({'cfg':cfg,'grants':auth.grants}))
rt.run_cycle()
provider.mode='crash_after_commit'
rt.run_cycle()
'''
    proc=subprocess.run([sys.executable,'-c',code,str(tmp_path),runtime_root,str(root/'e2e'),str(Path(__file__).parent)],capture_output=True,text=True,timeout=10)
    assert proc.returncode==71,proc.stdout+proc.stderr
    saved=json.loads((tmp_path/'restart.json').read_text());provider=LedgerProvider(tmp_path/'effects.sqlite',key(),saved['cfg']['trusted_issuers']['issuer'])
    rt=Runtime.from_scenario(scenario(2),store=str(tmp_path/'runtime.sqlite'),resume=True,governance=saved['cfg'],authority=Authority(saved['grants']),provider=provider)
    assert rt.state['cycle']==1 and provider.count()==2
    a=next(x for x in rt.store.admissions() if x['phase']=='ENTERING')
    assert rt.reconcile(a['admission_id'],now=2)['status']=='RECONCILED_EFFECT'
    with pytest.raises(sqlite3.IntegrityError):rt.run_cycle()
    assert provider.count()==2 and provider.calls==0
