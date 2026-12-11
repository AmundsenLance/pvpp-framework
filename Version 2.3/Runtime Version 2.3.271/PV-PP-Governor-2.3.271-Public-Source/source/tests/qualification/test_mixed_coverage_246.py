"""RR-245-U2: shorter conditional coverage survives a censored peer."""
from copy import deepcopy
from fractions import Fraction
from pathlib import Path
import sys
import pytest
from pvpp_runtime.core.h import envelope
from pvpp_runtime.core.types import HStatus as S
from pvpp_runtime.core.stages import STAGES
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_h_qualified_path_243 import hin,branch

def mixed(kind='window',k=7,u=3,extra=False):
    h=hin(k+1 if k<7 else None)
    if kind=='window':
        b=branch(h);b.pop('qualified_path');b['evidence']='OK'
        h['window']=k
    h['domains'][0]['threshold']=0
    b=deepcopy(branch(h));b.pop('qualified_path',None)
    b.update(id='conditional',model='LINEAR',evidence='OK',reserve=10,rate=0,solver_crossing=None,unbounded_justified_until=u)
    h['domains'][0]['branches'].append(b)
    if extra:
        h['domains'][0]['branches'].append({**b,'id':'longer','unbounded_justified_until':9})
    return h

def chain(h,prior=None):
    ids=['food']; scope={'domains':ids,'thresholds':'profile','model':'baseline'}
    g={'window':h['window'],'domains':[{'id':'food','owner':'i','route':'OWN'}],'h':{},'severity':{'food':'NOT_DECLARED'},'interruptions':[],'dependencies':[],'gb_excluded_care_relations':[],'eligible_universe':None,'unit_id':'i'}
    r={'chi':0,'breach_reversibility':{},'thresholds':{'tau_H_X':1,'tau_H_S':2,'tau_H_Stab':4,'tau_m_S':3,'tau_m_Stab':2,'tau_Hmult_S':2,'tau_Hmult_Stab':4,'delta_esc':0,'delta_deesc':0,'revision':1},'rpers':{'prior_regime':prior,'prior_h_G_ub':None,'prior_h_G_cert':None,'holding':[] if prior is None else (['Stab_d'] if prior=='Stabilization' else ['S_a','Stab_a']),'scope':scope},'profile_rev_ok':True,'g_snapshot_ok':True,'scope':scope}
    return STAGES['H_G_R']({'H':h,'G':g,'R':r})

@pytest.mark.parametrize('kind,k',[('window',7),('prefix',4)])
@pytest.mark.parametrize('delta',[-1,0,1])
def test_U246_short_equal_late(kind,k,delta):
    u=k+delta;x=chain(mixed(kind,k,u));assert 'integrity' not in x,x
    env=x['H']['domains']['food']['envelope']
    assert env['status']==('UNBOUNDED_UNDER_STATED_ASSUMPTIONS' if u<k else 'RIGHT_CENSORED')
    assert x['G']['lb']['food']==min(k,u)
    assert x['R']['h_G_cert'] is None
    if u<k:
        assert 'PRECAUTIONARY' in x['G']['members']['food']
        assert ('Stab_d' in x['R']['holding']) is (u<4)

@pytest.mark.parametrize('order',[False,True])
@pytest.mark.parametrize('u',[0,Fraction(3,2),3,4,8])
def test_U246_envelope_order_and_boundary(u,order):
    bs=[(S.RIGHT_CENSORED,4),(S.RIGHT_CENSORED,7),(S.UNBOUNDED_UNDER_STATED_ASSUMPTIONS,u),(S.UNBOUNDED_UNDER_STATED_ASSUMPTIONS,9)]
    if order:bs.reverse()
    e=envelope(bs);assert e['status']==('UNBOUNDED_UNDER_STATED_ASSUMPTIONS' if u<4 else 'RIGHT_CENSORED')
    assert e.get('covers_until',e.get('bound'))==min(u,4)

@pytest.mark.parametrize('guard',[S.UNRESOLVED,S.BREACHED_AT_SNAPSHOT,S.EXACT_FINITE])
def test_U246_priority_guards(guard):
    e=envelope([(S.RIGHT_CENSORED,7),(S.UNBOUNDED_UNDER_STATED_ASSUMPTIONS,3),(guard,5 if guard is S.EXACT_FINITE else None)])
    assert e['status']==guard.value
    if guard is S.EXACT_FINITE:assert e['unresolved_branch_could_cross_earlier']

@pytest.mark.parametrize('kind,k',[('window',7),('prefix',4)])
def test_U246_real_two_cycle_floor_replay_reopen(tmp_path,kind,k):
    from pvpp_runtime import Runtime
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'e2e'))
    from scenarios import cycle,scenario
    second=mixed(kind,k,3); first=deepcopy(second)
    first['domains'][0]['branches']=[deepcopy(first['domains'][0]['branches'][1])]
    cs=[]
    for h in [first,second]:
        h['snapshot_id']='$SNAPSHOT'
        for b in h['domains'][0]['branches']:
            if 'qualified_path' in b:b['qualified_path']['snapshot_id']='$SNAPSHOT'
        c=cycle();c['evidence']['H']=h;c['evidence']['G']['window']=h['window']
        c['evidence']['R']['thresholds']={'tau_H_X':1,'tau_H_S':2,'tau_H_Stab':4,'tau_m_S':3,'tau_m_Stab':2,'tau_Hmult_S':2,'tau_Hmult_Stab':4,'delta_esc':0,'delta_deesc':0,'revision':1}
        cs.append(c)
    p=tmp_path/'rt.sqlite';rt=Runtime.from_scenario(scenario(cs),store=str(p))
    a=rt.run_cycle();b=rt.run_cycle()
    assert a['decision']['R']['regime']=='Stabilization'
    r=rt.store.blob([e for e in b['invocations'] if e['phase']=='DECIDE' and e['stage']=='R'][-1]['output']);assert r['regime']=='Stabilization' and 'Stab_d' in r['holding']
    assert all(v['match'] for v in rt.replay(1).values());rt.store.close()
    rt=Runtime.open(str(p));assert all(v['match'] for v in rt.replay(1).values());rt.store.close()
