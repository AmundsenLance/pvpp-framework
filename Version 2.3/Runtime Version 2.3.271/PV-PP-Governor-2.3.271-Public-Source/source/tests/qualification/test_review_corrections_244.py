"""Reproduce independent review F1-F4 before applying corrections."""
from copy import deepcopy
from pathlib import Path
import sys
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_h_qualified_path_243 import hin,branch,qual
from pvpp_runtime.decision import OPERATORS
from pvpp_runtime.core.stages import STAGES
from pvpp_runtime.core import schema

def mixed(tail=4):
 x=hin(tail);b=deepcopy(branch(hin(None,5)));b['id']='exact';b.pop('qualified_path');b['evidence']='OK';x['domains'][0]['branches'].append(b)
 return x

def test_F1_exact_with_short_censor_cannot_certify():
 out=OPERATORS['H'](mixed());r=out['domains']['food']
 assert r['envelope']['ub']==5 and r['envelope']['unresolved_branch_could_cross_earlier'] is True

@pytest.mark.parametrize('tail',[1,4,5])
def test_F1_zero_or_short_prefix_never_certifies_exact(tail):
 out=OPERATORS['H'](mixed(tail));assert out['domains']['food']['envelope']['unresolved_branch_could_cross_earlier'] is True

@pytest.mark.parametrize('tail',[6,7,None])
def test_F1_censor_at_or_after_exact_does_not_invent_uncertainty(tail):
 out=OPERATORS['H'](mixed(tail));assert out['domains']['food']['envelope']['unresolved_branch_could_cross_earlier'] is False

def test_F2_lost_path_refuses_instead_of_full_window():
 x=hin();branch(x).pop('qualified_path');assert 'integrity' in OPERATORS['H'](x)

def test_F2_legacy_OK_must_not_carry_path():
 x=hin();branch(x)['evidence']='OK';assert 'integrity' in OPERATORS['H'](x)

def test_F2_distinct_prefix_evidence_with_path_is_valid():
 x=hin();branch(x)['evidence']='PREFIX_QUALIFIED';assert OPERATORS['H'](x)['domains']['food']['bound']==6

def test_F2_adapter_example_lost_low_path_refuses():
 from m15_path_fixture_243 import inputs
 x=inputs()
 for d in x['H']['domains']:
  for b in d['branches']:
   if b['id'].startswith('LOW'):b.pop('qualified_path')
 assert 'integrity' in STAGES['H_G_R'](x)

def test_F3_snapshot_only_prefix_is_unresolved():
 out=OPERATORS['H'](hin(1));assert out['domains']['food']['status']=='UNRESOLVED'

def test_F4_path_schema_is_runtime_extension():
 entries=[f for f in schema.SCHEMA['stages']['H']['fields'] if 'qualified_path' in f['path']]
 assert entries and all(f['source']=='RUNTIME_EXTENSION' for f in entries)

def test_F1_real_cycle_horizon_hold_not_cleared_by_short_sibling(tmp_path):
 from pvpp_runtime import Runtime
 sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'e2e'))
 from scenarios import scenario,cycle
 thresholds={'tau_H_X':1,'tau_H_S':2,'tau_H_Stab':4,'tau_m_S':3,'tau_m_Stab':2,'tau_Hmult_S':2,'tau_Hmult_Stab':4,'delta_esc':0,'delta_deesc':0,'revision':1}
 first=hin(None,3);branch(first).pop('qualified_path');branch(first)['evidence']='OK'
 cs=[]
 for h in [first,mixed()]:
  h['snapshot_id']='$SNAPSHOT'
  for b in h['domains'][0]['branches']:
   if 'qualified_path' in b:b['qualified_path']['snapshot_id']='$SNAPSHOT'
  c=cycle();c['evidence']['H']=h;c['evidence']['G']['window']=7;c['evidence']['R']['thresholds']=thresholds;cs.append(c)
 rt=Runtime.from_scenario(scenario(cs),store=str(tmp_path/'rt.sqlite'))
 a=rt.run_cycle();b=rt.run_cycle()
 def record(stage):
  e=[v for v in b['invocations'] if v['phase']=='DECIDE' and v['stage']==stage][-1]
  return rt.store.blob(e['output'])
 g,r=record('G'),record('R')
 assert a['decision']['R']['regime']=='Stabilization'
 assert g['lb']['food']==0
 assert r['h_G_cert'] is None and r['regime']=='Stabilization' and 'HYSTERESIS_HOLD' in r['basis']
 assert all(v['match'] for v in rt.replay(1).values());rt.store.close()
