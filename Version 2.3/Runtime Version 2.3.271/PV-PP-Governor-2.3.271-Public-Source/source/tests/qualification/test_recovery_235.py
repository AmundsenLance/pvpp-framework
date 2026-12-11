"""Real crash points; recovered state is compared to an uninterrupted control, not implementation internals."""
import copy,json,os,sqlite3,subprocess,sys,time
from pathlib import Path
import pytest
import pvpp_runtime
from pvpp_runtime import Runtime
from pvpp_runtime.adapter import FixtureAdapter
from pvpp_runtime.recovery import RecoveryBlocked
from pvpp_runtime.errors import RecordIntegrityError
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"e2e"))
from reference_host import setup,scenario,Authority,LedgerProvider,key

CHILD='''import sys,json,os
from pathlib import Path
sys.path[:0]=sys.argv[4:]
from reference_host import setup
p=Path(sys.argv[1]);idx=int(sys.argv[2]);point=sys.argv[3]
rt,provider,iss,prov,cfg,auth=setup(p,n=3)
(p/'restart.json').write_text(json.dumps({'cfg':cfg,'grants':auth.grants,'provider_key':prov.public_b64}))
for _ in range(idx):rt.run_cycle()
if point=='effect':provider.mode='crash_after_commit'
elif point=='observed':
 original=rt.store.set_phase
 def crash(*a,**kw):original(*a,**kw);os._exit(71)
 rt.store.set_phase=crash
elif point=='commit':
 def crash(*a,**kw):os._exit(71)
 rt.store.commit_cycle=crash
elif point=='reserved':
 def crash(*a,**kw):os._exit(71)
 rt.store.enter=crash
elif point=='precheckpoint':
 def crash(*a,**kw):os._exit(71)
 rt.store.put_checkpoint=crash
rt.run_cycle()
'''
def paths():
    return [str(Path(pvpp_runtime.__file__).resolve().parent.parent),str(Path(__file__).resolve().parents[1]/'e2e'),str(Path(__file__).resolve().parent)]
def crashed(p,idx=0,point='effect'):
    child=subprocess.run([sys.executable,'-c',CHILD,str(p),str(idx),point,*paths()],capture_output=True,text=True,timeout=15)
    assert child.returncode==71,child.stdout+child.stderr
    saved=json.loads((p/'restart.json').read_text())
    provider=LedgerProvider(p/'effects.sqlite',key(),saved['cfg']['trusted_issuers']['issuer'])
    return saved,provider
class PureTrailing:
    def begin(self,idx):self.idx=idx
    def derive_avs(self,state):return None
    def __getattr__(self,name):raise AssertionError('Recovery called upstream adapter method: '+name)
def openr(p,saved,provider,adapter=None):
    return Runtime.open_recovery(str(p/'runtime.sqlite'),saved['cfg'],provider,adapter=PureTrailing() if adapter is None else adapter)
def control(p,cycles):
    rt,pr,*_=setup(p,n=3)
    for _ in range(cycles):rt.run_cycle()
    return rt.state
@pytest.mark.parametrize('idx',[0,1])
@pytest.mark.parametrize('point',['effect','observed','commit'])
def test_crash_recovers_state_and_fresh_continuation(tmp_path,idx,point):
    p=tmp_path/'crash';saved,provider=crashed(p,idx,point)
    session=openr(p,saved,provider);result=session.recover_cycle(now=2)
    assert provider.count()==idx+1 and provider.calls==0
    assert session.store.state(idx)==control(tmp_path/'control',idx+1)
    assert session.store.checkpoint() is None
    audit=Runtime.open(str(p/'runtime.sqlite')).replay(idx)
    assert all(audit[k]['match'] for k in ['integrity','orchestration','operators','decision','execution','transition'])
    assert audit['reexecution']['match'] is True, audit['reexecution']
    assert [e['stage'] for e in result['invocations'] if e['operator']=='PROVIDER']==['lookup']
    with pytest.raises(RecoveryBlocked,match='NO_CHECKPOINT'):session.recover_cycle(now=2)
    # Only the next new cycle gets execution-capable credentials/provider.
    from pvpp_runtime.governed import IssuerKey
    # A new provider signing key must be configured explicitly for new receipts.
    cfg=copy.deepcopy(saved['cfg']);cfg['provider']['trusted_keys']['ledger']=provider.signer.public_b64
    rt=Runtime.from_scenario(scenario(3),store=str(p/'runtime.sqlite'),resume=True,governance=saved['cfg'],authority=Authority(saved['grants']),provider=provider)
    rt.configure(cfg);rt.run_cycle()
    assert provider.calls==1 and provider.count()==idx+2
    assert rt.state==control(tmp_path/'control_next',idx+2)

@pytest.mark.parametrize('point',['reserved','precheckpoint'])
def test_insufficient_evidence_stops_without_dispatch(tmp_path,point):
    saved,provider=crashed(tmp_path,point=point)
    with pytest.raises(RecoveryBlocked,match='EFFECT_NOT_ESTABLISHED|NO_CHECKPOINT'):
        openr(tmp_path,saved,provider).recover_cycle(now=2)
    assert provider.count()==provider.calls==0

@pytest.mark.parametrize('what',['checkpoint','prestate','grant','effect','configuration','missing_receipt','bad_receipt','lookup_error','lookup_timeout','missing_adapter','invalid_time','malformed_receipt'])
def test_corrupt_or_missing_recovery_evidence_never_commits(tmp_path,what):
    saved,p=crashed(tmp_path)
    if what=='configuration':saved['cfg']['configuration_id']='wrong'
    if what in ('checkpoint','prestate','grant','effect'):
        with sqlite3.connect(tmp_path/'runtime.sqlite') as db:
            sql={'checkpoint':"UPDATE recovery_checkpoint SET body='{}'",'prestate':"UPDATE state SET body='{}' WHERE idx=-1",'grant':"UPDATE admissions SET grant_json='{}'",'effect':"UPDATE admissions SET effect_json='{}'"}[what];db.execute(sql)
    if what=='missing_receipt':p.lookup=lambda a:None
    if what=='bad_receipt':p.lookup=lambda a:{'provider_id':'ledger','signature':'invalid'}
    if what=='malformed_receipt':p.lookup=lambda a:{'provider_id':[]}
    if what=='lookup_error':
        def lookup(a):raise OSError('offline')
        p.lookup=lookup
    if what=='lookup_timeout':p.lookup=lambda a:time.sleep(1.3)
    with pytest.raises((RecoveryBlocked,RecordIntegrityError)):
        if what=='missing_adapter':Runtime.open_recovery(str(tmp_path/'runtime.sqlite'),saved['cfg'],p).recover_cycle(now=2)
        else:openr(tmp_path,saved,p).recover_cycle(now=float('nan') if what=='invalid_time' else 2)
    with sqlite3.connect(tmp_path/'runtime.sqlite') as db:assert db.execute('SELECT COUNT(*) FROM cycles').fetchone()[0]==0
    assert p.count()==1 and p.calls==0

@pytest.mark.parametrize('point',['settle','commit_before','commit_after'])
@pytest.mark.parametrize('idx',[0,1])
def test_crash_during_recovery_is_restartable(tmp_path,point,idx):
    saved,p=crashed(tmp_path,idx)
    code='''import sys,json,os
from pathlib import Path
sys.path[:0]=sys.argv[3:]
from test_recovery_235 import openr
from reference_host import LedgerProvider,key
p=Path(sys.argv[1]);point=sys.argv[2];saved=json.loads((p/'restart.json').read_text())
provider=LedgerProvider(p/'effects.sqlite',key(),saved['cfg']['trusted_issuers']['issuer']);s=openr(p,saved,provider)
method='settle' if point=='settle' else 'commit_cycle';original=getattr(s.store,method)
def crash(*a,**kw):
 if point!='commit_before':original(*a,**kw)
 os._exit(72)
setattr(s.store,method,crash);s.recover_cycle(now=2)
'''
    child=subprocess.run([sys.executable,'-c',code,str(tmp_path),point,*paths()],capture_output=True,text=True,timeout=15)
    assert child.returncode==72,child.stderr
    if point=='commit_after':
        with pytest.raises(RecoveryBlocked,match='NO_CHECKPOINT'):openr(tmp_path,saved,p)
    else:openr(tmp_path,saved,p).recover_cycle(now=2)
    rt=Runtime.open(str(tmp_path/'runtime.sqlite'))
    assert rt.state==control(tmp_path/'control',idx+1) and p.count()==idx+1 and p.calls==0
    assert len(rt.store.reconciliations())==1

def test_recovery_transaction_rollback_keeps_checkpoint(tmp_path):
    saved,p=crashed(tmp_path);session=openr(tmp_path,saved,p)
    # SQLite abort on checkpoint retirement must roll back the new cycle/state too.
    session.store.db.execute("CREATE TRIGGER fail_retire BEFORE DELETE ON recovery_checkpoint BEGIN SELECT RAISE(ABORT,'injected retirement failure'); END")
    with pytest.raises(sqlite3.IntegrityError,match='injected'):session.recover_cycle(now=2)
    assert session.store.last_index() is None and session.store.state(-1)['cycle']==0 and session.store.checkpoint()
    session.store.db.execute('DROP TRIGGER fail_retire');session.recover_cycle(now=2)
    assert session.store.state(0)==control(tmp_path/'control',1) and p.count()==1 and p.calls==0


def test_checkpoint_write_failure_prevents_effect(tmp_path):
    rt,p,*_=setup(tmp_path,n=3)
    rt.store.db.execute("CREATE TRIGGER fail_checkpoint BEFORE INSERT ON recovery_checkpoint BEGIN SELECT RAISE(ABORT,'checkpoint unavailable'); END")
    with pytest.raises(sqlite3.IntegrityError,match='checkpoint unavailable'):rt.run_cycle()
    assert p.count()==p.calls==0 and rt.store.last_index() is None
    assert rt.store.admissions()[0]['phase']=='RESERVED'
    assert rt.store.checkpoint() is None

def test_wrong_run_identity_is_not_recovered(tmp_path):
    saved,p=crashed(tmp_path)
    with sqlite3.connect(tmp_path/'runtime.sqlite') as db:db.execute("UPDATE run SET value='\"other-run\"' WHERE key='run_id'")
    with pytest.raises(RecoveryBlocked,match='RUN_BINDING'):openr(tmp_path,saved,p)
    assert p.count()==1 and p.calls==0

def test_trailing_callback_failure_is_retryable_without_effect(tmp_path):
    saved,p=crashed(tmp_path)
    class Broken(PureTrailing):
        def derive_avs(self,state):raise ValueError('injected pure callback failure')
    with pytest.raises(ValueError,match='callback failure'):openr(tmp_path,saved,p,Broken()).recover_cycle(now=2)
    session=openr(tmp_path,saved,p)
    assert session.store.last_index() is None and session.store.checkpoint()
    session.recover_cycle(now=2)
    assert session.store.state(0)==control(tmp_path/'control',1) and p.calls==0 and p.count()==1
