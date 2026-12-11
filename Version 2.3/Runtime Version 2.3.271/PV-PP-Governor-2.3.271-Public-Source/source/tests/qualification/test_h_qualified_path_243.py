"""D28 general path evidence, not an Asterion benchmark decision."""
from copy import deepcopy
from pathlib import Path
import json,sys
import pytest
from pvpp_runtime.decision import OPERATORS
from pvpp_runtime.core.stages import STAGES


def hin(tail=7, crossing=None):
 samples=[{'id':'snapshot','time':0,'phase':'SNAPSHOT','status':'IN','evidence_refs':['pre']}]
 for k in range(1,8):
  samples.append({'id':f'b{k}','time':k,'phase':'BOUNDARY','status':'OUT' if crossing is not None and k>=crossing else ('UNRESOLVED' if tail is not None and k>=tail else 'IN'),'evidence_refs':[f'ev{k}']})
 q={'domain_id':'food','branch_id':'low','snapshot_id':'s1','domain_revision':1,'threshold_revision':1,'h_revision':1,'source':'PERCEIVED','model_id':'baseline','model_revision':1,'continuation_id':'routine','window':7,'sample_step':1,'complete':True,'samples':samples}
 b={'id':'low','model':'SOLVER','evidence':'PREFIX_QUALIFIED','reserve':10,'rate':None,'outside_region_at_snapshot':False,'solver_crossing':crossing if crossing is not None else 'NO_CROSSING','solver_valid':True,'window_supports_crossing':crossing is not None,'unbounded_justified_until':None,'qualified_path':q}
 d={'id':'food','owner':'i','route':'OWN','threshold':None,'rev':1,'snapshot_rev':1,'threshold_rev':1,'snapshot_threshold_rev':1,'units_consistent':True,'source':'PERCEIVED','branches':[b]}
 return {'snapshot_id':'s1','window':7,'revision':1,'domains':[d]}

def branch(x):return x['domains'][0]['branches'][0]
def qual(x):return branch(x)['qualified_path']
def rec(x):return OPERATORS['H'](x)['domains']['food']

@pytest.mark.parametrize('tail,bound',[(None,7),(7,6),(6,5)])
def test_H243_qualified_prefix(tail,bound):
 x=hin(tail);before=deepcopy(x);r=rec(x)
 assert r['status']=='RIGHT_CENSORED' and r['bound']==bound
 assert x==before

@pytest.mark.parametrize('crossing',[5,6,7])
def test_H243_supported_exact_crossing(crossing):
 r=rec(hin(None,crossing));assert r['status']=='EXACT_FINITE' and r['time']==crossing

def test_H243_unknown_at_snapshot_stays_unresolved():
 x=hin();qual(x)['samples'][0]['status']='UNRESOLVED'
 assert rec(x)['status']=='UNRESOLVED'

def test_H243_unknown_before_later_crossing_stays_unresolved():
 x=hin(None,6);qual(x)['samples'][3]['status']='UNRESOLVED'
 assert rec(x)['status']=='UNRESOLVED'

def test_H243_sample_out_is_not_solver_crossing():
 x=hin(None);qual(x)['samples'][5]['status']='OUT'
 assert 'integrity' in OPERATORS['H'](x)

def test_H243_same_time_atomic_cannot_overrule_unknown_boundary():
 x=hin();q=qual(x);q['samples'].insert(-1,{'id':'atomic7','time':7,'phase':'ATOMIC','status':'IN','evidence_refs':['atomic']})
 assert rec(x)['bound']==6

def test_H243_mixed_branch_endpoints():
 x=hin();b=deepcopy(branch(hin(None)));b['id']='high';b['qualified_path']['branch_id']='high';x['domains'][0]['branches'].append(b)
 r=rec(x);assert r['branches']=={'low':['CENSORED',6],'high':['CENSORED',7]} and r['bound']==6

@pytest.mark.parametrize('field,value',[('domain_id','wrong'),('branch_id','wrong'),('snapshot_id','wrong'),('domain_revision',2),('threshold_revision',2),('h_revision',2),('source','ACTUAL'),('window',6),('complete',False),('sample_step',0),('sample_step',True),('window',float('inf')),('model_id',''),('model_revision',-1)])
def test_H243_invalid_qualification_identity(field,value):
 x=hin();qual(x)[field]=value;assert 'integrity' in OPERATORS['H'](x)

@pytest.mark.parametrize('mutation',['missing_time','missing_boundary','duplicate_id','reverse_order','extra','empty_refs','bad_status','nonfinite','bool_time','missing_snapshot','missing_model','non_grid'])
def test_H243_malformed_samples(mutation):
 x=hin();q=qual(x);ss=q['samples']
 if mutation=='missing_time':ss.pop(3)
 if mutation=='missing_boundary':ss[3]['phase']='ATOMIC'
 if mutation=='duplicate_id':ss[3]['id']=ss[2]['id']
 if mutation=='reverse_order':ss.reverse()
 if mutation=='extra':ss[2]['extra']=1
 if mutation=='empty_refs':ss[2]['evidence_refs']=[]
 if mutation=='bad_status':ss[2]['status']='SAFE'
 if mutation=='nonfinite':ss[2]['time']=float('nan')
 if mutation=='bool_time':ss[2]['time']=True
 if mutation=='missing_snapshot':x.pop('snapshot_id')
 if mutation=='missing_model':q.pop('model_id')
 if mutation=='non_grid':ss[2]['time']=2.5
 assert 'integrity' in OPERATORS['H'](x)

def test_H243_snapshot_breach_retains_priority():
 x=hin();branch(x)['outside_region_at_snapshot']=True;qual(x)['samples'][0]['status']='OUT'
 assert rec(x)['status']=='BREACHED_AT_SNAPSHOT'

def test_H243_h_g_r_real_wiring():
 x=hin();h=deepcopy(x);d=deepcopy(h['domains'][0]);d['id']='line';d['branches'][0]['qualified_path']['domain_id']='line';h['domains'].append(d)
 g={'window':7,'domains':[{'id':n,'owner':'i','route':'OWN'} for n in ['food','line']],'h':{},'severity':{'food':'NOT_DECLARED','line':'NOT_DECLARED'},'interruptions':[],'dependencies':[],'gb_excluded_care_relations':[],'eligible_universe':None,'unit_id':'i'}
 scope={'domains':['food','line'],'thresholds':'profile','model':'baseline'}
 r={'chi':0,'breach_reversibility':{},'thresholds':{'tau_H_X':1,'tau_H_S':2,'tau_H_Stab':4,'tau_m_S':2,'tau_m_Stab':2,'tau_Hmult_S':2,'tau_Hmult_Stab':4,'delta_esc':0,'delta_deesc':1,'revision':2},'rpers':{'prior_regime':None,'prior_h_G_ub':None,'prior_h_G_cert':None,'scope':scope},'profile_rev_ok':True,'g_snapshot_ok':True,'scope':scope}
 out=STAGES['H_G_R']({'H':h,'G':g,'R':r});assert 'integrity' not in out,out
 assert out['R']['regime']=='Mission'
 assert out['G']['members']=={'food':['PRECAUTIONARY'],'line':['PRECAUTIONARY']}
 assert out['G']['lb']=={'food':6,'line':6}
 assert out['G']['h_E'] is None and out['R']['h_G_ub'] is None and out['R']['h_G_cert'] is None


def cycle_scenario():
 sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'e2e'))
 from scenarios import scenario,cycle
 c=cycle();c['evidence']['H']=hin();c['evidence']['H']['snapshot_id']='$SNAPSHOT';qual(c['evidence']['H'])['snapshot_id']='$SNAPSHOT';c['evidence']['G']['window']=7
 return scenario([c,c])

def test_H243_model_cycle_commit_replay_and_resume(tmp_path):
 from pvpp_runtime import Runtime
 path=tmp_path/'runtime.sqlite';s=cycle_scenario();rt=Runtime.from_scenario(s,store=str(path))
 rt.run_cycle();report=rt.replay(0);assert all(v['match'] for v in report.values()),report
 events=[v for v in rt.store.cycle(0)['invocations'] if v['stage']=='H' and v['phase']=='DECIDE']
 assert events
 rt.store.close();rt=Runtime.from_scenario(s,store=str(path),resume=True)
 rt.run_cycle();assert all(v['match'] for v in rt.replay(1).values());rt.store.close()
 rt=Runtime.open(str(path));assert all(v['match'] for v in rt.replay(0).values()) and all(v['match'] for v in rt.replay(1).values());rt.store.close()

def test_H243_failed_cycle_preserves_committed_state(tmp_path):
 from pvpp_runtime import Runtime
 rt=Runtime.from_scenario(cycle_scenario(),store=str(tmp_path/'runtime.sqlite'));before=deepcopy(rt.state);idx=rt.store.last_index()
 def fail(*a,**k):raise RuntimeError('injected environment failure')
 rt.env.realize=fail
 with pytest.raises(RuntimeError,match='injected environment failure'):rt.run_cycle()
 assert rt.state==before and rt.store.last_index()==idx and rt.store.checkpoint() is None
 rt.store.close()

@pytest.mark.parametrize('which',['legacy_bare_bound','legacy_bare_window'])
def test_H243_no_unqualified_shortcut(which):
 x=hin();branch(x).pop('qualified_path');branch(x)['censor_bound' if which=='legacy_bare_bound' else 'window']=6
 assert 'integrity' in OPERATORS['H'](x)

@pytest.mark.parametrize('value',[float('inf'),float('-inf'),float('nan'),True,-1,8])
def test_H243_malformed_sample_time(value):
 x=hin();qual(x)['samples'][3]['time']=value;assert 'integrity' in OPERATORS['H'](x)


def test_H243_archived_m15_operator_chain_only():
 sys.path.insert(0,str(Path(__file__).resolve().parent))
 from m15_path_fixture_243 import inputs
 out=STAGES['H_G_R'](inputs());assert 'integrity' not in out,out
 for n in ['M.certified-board-supply','M.line-continuity']:
  r=out['H']['domains'][n]
  assert r['branches']=={'LOW/ACCEPT':['CENSORED',6],'LOW/REJECT':['CENSORED',6],'HIGH/ACCEPT':['CENSORED',7],'HIGH/REJECT':['CENSORED',7]}
  assert r['bound']==6 and out['G']['lb'][n]==6 and out['G']['members'][n]==['PRECAUTIONARY']
 assert out['G']['h_E'] is None and out['R']['h_G_ub'] is None and out['R']['h_G_cert'] is None
 assert out['R']['regime']=='Mission' and 'Stab_d' not in out['R']['basis']

@pytest.mark.parametrize('which',['branch','domain'])
def test_H243_duplicate_identity_refused(which):
 x=hin()
 if which=='branch':x['domains'][0]['branches'].append(deepcopy(branch(x)))
 else:x['domains'].append(deepcopy(x['domains'][0]))
 assert 'integrity' in OPERATORS['H'](x)
