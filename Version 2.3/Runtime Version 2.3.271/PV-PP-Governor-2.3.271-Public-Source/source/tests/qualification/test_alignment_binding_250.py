from pathlib import Path
from copy import deepcopy
import sqlite3,sys,json
import pytest
from pvpp_runtime import Runtime
from pvpp_runtime.trace import sha,dumps
from pvpp_runtime.alignment_binding import bind_candidate_evidence,BindingRefused
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'e2e'))
from scenarios import scenario,cycle

def rename(x,unit):
 if isinstance(x,dict):return {k:rename(v,unit) for k,v in x.items()}
 if isinstance(x,list):return [rename(v,unit) for v in x]
 return unit if x=='i' else x
def make_runtime(tmp_path,unit='a',**cycle_args):
 p=tmp_path/(unit+'.sqlite');rt=Runtime.from_scenario(rename(scenario([cycle(**cycle_args),cycle()]),unit),store=str(p));rt.run_cycle()
 return rt,p
def pin(rt):
 i=rt.store.last_index();c=rt.store.cycle(i)
 return {'unit_id':rt.unit,'run_id':rt.run_id,'cycle':i,'snapshot_id':c['snapshot_id'],'cycle_sha256':sha(c),'pre_state_sha256':sha(rt.store.state(i-1)),'post_state_sha256':sha(rt.store.state(i)),'profile_sha256':sha(rt.store.meta('profile'))}
def registry(candidate='S-buy'):
 return {'identifier_profile':'ASCII_OPAQUE_V1','registry_id':'Registry1','revision':1,'registrations':[{'class_id':'Trade','candidate_id':candidate,'counterparty_id':'b'}]}
def db_dump(path):
 with sqlite3.connect(path) as db:return '\n'.join(db.iterdump())
def refused(path,pin0,reg):
 with pytest.raises(BindingRefused):bind_candidate_evidence(path,pin0,reg)

def test_B250_positive(tmp_path):
 rt,p=make_runtime(tmp_path);v=bind_candidate_evidence(p,pin(rt),registry())
 assert v['scope']=='CANDIDATE_EVIDENCE_ONLY' and v['candidates']['Trade']['qualified']
 assert v['registry_association']=='CALLER_DECLARED_NOT_SEMANTICALLY_VERIFIED'
 rt.store.close()
def test_B250_inadequate_not_qualified(tmp_path):
 rt,p=make_runtime(tmp_path);v=bind_candidate_evidence(p,pin(rt),registry('S-cont'))
 assert not v['candidates']['Trade']['qualified'] and v['candidates']['Trade']['adequacy_class']=='INADEQUATE'
 rt.store.close()
@pytest.mark.parametrize('field',['unit_id','run_id','snapshot_id','cycle_sha256','pre_state_sha256','post_state_sha256','profile_sha256'])
def test_B250_wrong_pin(tmp_path,field):
 rt,p=make_runtime(tmp_path);q=pin(rt);q[field]='Wrong' if not field.endswith('sha256') else '0'*64;refused(p,q,registry());rt.store.close()
@pytest.mark.parametrize('change',['cycle_bool','cycle_missing','extra_pin','missing_pin','extra_registry','bad_profile','bad_revision','unknown_candidate','duplicate_class','self_counterparty','selector_injection'])
def test_B250_invalid_request(tmp_path,change):
 rt,p=make_runtime(tmp_path);q=pin(rt);r=registry()
 if change=='cycle_bool':q['cycle']=True
 elif change=='cycle_missing':q['cycle']=9
 elif change=='extra_pin':q['align']=1
 elif change=='missing_pin':q.pop('run_id')
 elif change=='extra_registry':r['threshold']=1
 elif change=='bad_profile':r['identifier_profile']='UnicodeGuess'
 elif change=='bad_revision':r['revision']=True
 elif change=='unknown_candidate':r['registrations'][0]['candidate_id']='Fake'
 elif change=='duplicate_class':r['registrations'].append(deepcopy(r['registrations'][0]))
 elif change=='self_counterparty':r['registrations'][0]['counterparty_id']='a'
 elif change=='selector_injection':r['registrations'][0]['score']=100
 refused(p,q,r);rt.store.close()
BAD=['x\x00','x\x07','x\x1b','x\x7f','x\u0085','x\ud800','x\ue000','x\uffff','x\u034f','x\ufe0f','x\u180b','x\U000e0100','x\u115f','x\u3164','x\uffa0','x\u2800','x\u00a0','x\u3000','x\u2028','x\t','x\n','x y','é','e\u0301','x\u200b']
@pytest.mark.parametrize('bad',BAD,ids=lambda s:ascii(s))
def test_B250_positive_profile_rejects_residuals(tmp_path,bad):
 rt,p=make_runtime(tmp_path);r=registry();r['registrations'][0]['class_id']=bad;refused(p,pin(rt),r);rt.store.close()
@pytest.mark.parametrize('place',['registry_id','counterparty_id','candidate_id','unit_id'])
def test_B250_profile_all_external_paths(tmp_path,place):
 rt,p=make_runtime(tmp_path);r=registry();q=pin(rt)
 if place=='registry_id':r[place]='x\x00'
 elif place=='unit_id':q[place]='a\x00'
 else:r['registrations'][0][place]='x\x00'
 refused(p,q,r);rt.store.close()
def test_B250_missing_file_no_creation(tmp_path):
 p=tmp_path/'absent.sqlite';refused(p,{},registry());assert not p.exists()
def test_B250_stale_cycle(tmp_path):
 rt,p=make_runtime(tmp_path);q=pin(rt);rt.run_cycle();refused(p,q,registry());rt.store.close()
def test_B250_checkpoint_blocks(tmp_path):
 rt,p=make_runtime(tmp_path);q=pin(rt);rt.store.put_checkpoint({'pending':True});refused(p,q,registry());rt.store.close()
@pytest.mark.parametrize('target',['blob','cycle','prestate','poststate','profile','cycle_run'])
def test_B250_tampering(tmp_path,target):
 rt,p=make_runtime(tmp_path);q=pin(rt);db=rt.store.db
 if target=='blob':
  ref=rt.store.cycle(0)['invocations'][1]['output'];db.execute('update blobs set body=? where sha=?',(dumps({'fake':True}),ref))
 elif target=='cycle':
  c=rt.store.cycle(0);c['classes']['S-buy']='FAKE';db.execute('update cycles set result=? where idx=0',(dumps(c),))
 elif target in ['prestate','poststate']:
  i=-1 if target=='prestate' else 0;x=rt.store.state(i);x['S']['food']=999;db.execute('update state set body=? where idx=?',(dumps(x),i))
 elif target=='profile':db.execute("update run set value=? where key='profile'",(dumps({}),))
 elif target=='cycle_run':db.execute("update cycle_runs set run_id='foreign' where idx=0")
 db.commit();refused(p,q,registry());rt.store.close()
def test_B250_reopen_no_mutation_or_effects(tmp_path):
 rt,p=make_runtime(tmp_path);q=pin(rt);r=registry();before=db_dump(p);saved=deepcopy(r)
 # A binder must not use original custom callbacks or any host provider.
 rt.learn=lambda *a: (_ for _ in ()).throw(AssertionError('callback invoked'))
 v=bind_candidate_evidence(p,q,r);assert db_dump(p)==before and r==saved
 v['candidates']['Trade']['qualified']=False
 again=bind_candidate_evidence(p,q,r);assert again['candidates']['Trade']['qualified']
 check=Runtime.open(str(p));assert all(x['match'] for x in check.replay(0).values());check.store.close()
 rt.store.close();opened=Runtime.open(str(p));assert bind_candidate_evidence(p,q,r)==again;opened.store.close()
def test_B250_two_unit_exports_are_distinct(tmp_path):
 a,pa=make_runtime(tmp_path,'a');b,pb=make_runtime(tmp_path,'b');rb=registry();rb['registrations'][0]['counterparty_id']='a'
 av=bind_candidate_evidence(pa,pin(a),registry());bv=bind_candidate_evidence(pb,pin(b),rb)
 assert av['source_pin']['unit_id']=='a' and bv['source_pin']['unit_id']=='b'
 refused(pb,pin(a),rb)
 assert not {'align','live_ij','live_ji','regime','selected','threshold'}&av.keys()
 a.store.close();b.store.close()
@pytest.mark.parametrize('mode',['governed','rebuild','recovery','validation','version','no_selection','admissions','pending_sync'])
def test_B250_unsupported_scope_even_with_updated_pin(tmp_path,mode):
 rt,p=make_runtime(tmp_path);c=rt.store.cycle(0)
 if mode=='governed':c['profile']='GOVERNED'
 elif mode=='rebuild':c['rebuild']={'used':1}
 elif mode=='recovery':c['recovery']={}
 elif mode=='validation':c['validation']=['BAD']
 elif mode=='version':c['version']='2.3.249'
 elif mode=='no_selection':c['outcome']='NO_SELECTION_INVALID_INPUT'
 elif mode=='admissions':
  rt.store.db.execute('insert into admissions (admission_id,unit,snapshot_id,episode,policy,point,t,record_id,grant_json,phase) values (?,?,?,?,?,?,?,?,?,?)',('ad','a','a-t0','e','S-buy','entry','0','r','{}','RESERVED'))
 elif mode=='pending_sync':
  cols=rt.store.db.execute('pragma table_info(state_syncs)').fetchall()
  vals=[('PENDING' if x[1]=='status' else (None if x[1]=='applied_cycle' else (0 if x[2]=='INTEGER' else '{}'))) for x in cols]
  rt.store.db.execute('insert into state_syncs values ('+','.join('?' for _ in vals)+')',vals)
 rt.store.db.execute('update cycles set result=? where idx=0',(dumps(c),));rt.store.db.commit()
 refused(p,pin(rt),registry());rt.store.close()
def test_B250_removed_candidate_is_not_qualified(tmp_path):
 c=cycle()
 from scenarios import evidence
 c['evidence']=evidence(cont_fails=False)
 c['evidence']['CONSTRAINTS']['records']['S-buy']['hard_violations']=['BLOCK']
 rt,p=make_runtime(tmp_path,evidence=c['evidence'])
 v=bind_candidate_evidence(p,pin(rt),registry())
 assert not v['candidates']['Trade']['qualified']
 assert 'CONSTRAINTS_NOT_VALID' in v['candidates']['Trade']['qualification_reasons']
 rt.store.close()
def test_B250_rehashed_operator_forgery_is_refused(tmp_path):
 rt,p=make_runtime(tmp_path);c=rt.store.cycle(0)
 e=next(x for x in c['invocations'] if x['phase']=='DECIDE' and x['stage']=='H')
 forged=rt.store.blob(e['output']);forged['h_revision']=999
 newref=sha(forged);rt.store.put_blobs({newref:dumps(forged)});e['output']=newref
 c['decision_hash']=sha([x['output'] for x in c['invocations'] if x['phase']=='DECIDE']+[c['outcome']])
 rt.store.db.execute('update cycles set result=? where idx=0',(dumps(c),));rt.store.db.commit()
 refused(p,pin(rt),registry());rt.store.close()
def test_B250_request_snapshot_survives_caller_mutation(tmp_path,monkeypatch):
 rt,p=make_runtime(tmp_path);q=pin(rt);r=registry();expected_pin=deepcopy(q)
 original=Runtime.replay
 def racing_replay(self,index):
  r['registrations'][0]['class_id']='x\n'
  q['cycle']=999
  return original(self,index)
 monkeypatch.setattr(Runtime,'replay',racing_replay)
 v=bind_candidate_evidence(p,q,r)
 assert v['source_pin']==expected_pin
 assert v['candidates']['Trade']['qualified']
 rt.store.close()
