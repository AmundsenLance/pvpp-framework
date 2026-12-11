"""RR-244-U1: a bounded assumption claim is not a certificate beyond its coverage."""
from copy import deepcopy
from fractions import Fraction
from pathlib import Path
import sys
import pytest
from pvpp_runtime.decision import OPERATORS
from pvpp_runtime.core.stages import STAGES
from pvpp_runtime.core.h import envelope
from pvpp_runtime.core.types import HStatus as HS

def hin(exact=5,cover=3):
 b={'id':'exact','model':'LINEAR','evidence':'OK','reserve':10,'rate':str(-Fraction(10,exact)),'outside_region_at_snapshot':False,'solver_crossing':None,'solver_valid':True,'window_supports_crossing':True,'unbounded_justified_until':None}
 d={'id':'food','owner':'i','route':'OWN','threshold':0,'rev':1,'snapshot_rev':1,'threshold_rev':1,'snapshot_threshold_rev':1,'units_consistent':True,'source':'PERCEIVED','branches':[b,{**b,'id':'conditional','rate':0,'unbounded_justified_until':cover}]}
 return {'snapshot_id':'s1','window':7,'revision':1,'domains':[d]}

def chain(h,prior='Stabilization'):
 g={'window':7,'domains':[{'id':'food','owner':'i','route':'OWN'}],'h':{},'severity':{'food':'NOT_DECLARED'},'interruptions':[],'dependencies':[],'gb_excluded_care_relations':[],'eligible_universe':None,'unit_id':'i'}
 scope={'domains':['food'],'thresholds':'profile','model':'baseline'}
 r={'chi':0,'breach_reversibility':{},'thresholds':{'tau_H_X':1,'tau_H_S':2,'tau_H_Stab':4,'tau_m_S':3,'tau_m_Stab':2,'tau_Hmult_S':2,'tau_Hmult_Stab':4,'delta_esc':0,'delta_deesc':0,'revision':1},'rpers':{'prior_regime':prior,'prior_h_G_ub':3,'prior_h_G_cert':3,'holding':['Stab_a'],'scope':scope},'profile_rev_ok':True,'g_snapshot_ok':True,'scope':scope}
 return STAGES['H_G_R']({'H':h,'G':g,'R':r})

@pytest.mark.parametrize('cover',[0,1,2,3,4,5,6,7,8])
def test_U245_short_equal_late_coverage(cover):
 x=chain(hin(5,cover));assert 'integrity' not in x,x
 short=cover<5
 assert x['H']['domains']['food']['envelope']['unresolved_branch_could_cross_earlier'] is short
 assert x['G']['lb']['food']==(0 if short else 5)
 assert x['R']['h_G_cert']==(None if short else 5)
 assert x['R']['regime']==('Stabilization' if short else 'Mission')

@pytest.mark.parametrize('branches,early',[
 ([(HS.EXACT_FINITE,3),(HS.EXACT_FINITE,5),(HS.UNBOUNDED_UNDER_STATED_ASSUMPTIONS,4)],False),
 ([(HS.EXACT_FINITE,3),(HS.EXACT_FINITE,5),(HS.UNBOUNDED_UNDER_STATED_ASSUMPTIONS,2)],True),
 ([(HS.EXACT_FINITE,5),(HS.RIGHT_CENSORED,7),(HS.UNBOUNDED_UNDER_STATED_ASSUMPTIONS,3)],True),
 ([(HS.EXACT_FINITE,5),(HS.UNRESOLVED,None),(HS.UNBOUNDED_UNDER_STATED_ASSUMPTIONS,7)],True)])
def test_U245_all_retained_peers_participate(branches,early):
 assert envelope(branches)['unresolved_branch_could_cross_earlier'] is early

def test_U245_no_exact_and_breach_semantics_unchanged():
 assert envelope([(HS.UNBOUNDED_UNDER_STATED_ASSUMPTIONS,3)])['covers_until']==3
 assert envelope([(HS.BREACHED_AT_SNAPSHOT,None),(HS.EXACT_FINITE,5),(HS.UNBOUNDED_UNDER_STATED_ASSUMPTIONS,3)])['status']=='BREACHED_AT_SNAPSHOT'

@pytest.mark.parametrize('cover,regime,certificate',[(3,'Stabilization',None),(5,'Mission',5)])
def test_U245_real_cycle_hold_replay_and_reopen(tmp_path,cover,regime,certificate):
 from pvpp_runtime import Runtime
 sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'e2e'))
 from scenarios import scenario,cycle
 cs=[]
 for h in [hin(3,7),hin(5,cover)]:
  c=cycle();c['evidence']['H']=h;c['evidence']['G']['window']=7
  # profile is identical in both cycles, derived from the chain fixture.
  c['evidence']['R']['thresholds']={'tau_H_X':1,'tau_H_S':2,'tau_H_Stab':4,'tau_m_S':3,'tau_m_Stab':2,'tau_Hmult_S':2,'tau_Hmult_Stab':4,'delta_esc':0,'delta_deesc':0,'revision':1};cs.append(c)
 path=tmp_path/'r.sqlite';rt=Runtime.from_scenario(scenario(cs),store=str(path));rt.run_cycle();out=rt.run_cycle()
 event=[e for e in out['invocations'] if e['phase']=='DECIDE' and e['stage']=='R'][-1];r=rt.store.blob(event['output'])
 assert r['regime']==regime and r['h_G_cert']==certificate
 assert all(v['match'] for v in rt.replay(1).values());rt.store.close()
 rt=Runtime.open(str(path));assert all(v['match'] for v in rt.replay(1).values());rt.store.close()
