"""Layer4A sections3/4, asserted-live-set descriptive component only."""
import json,itertools
from pathlib import Path
from copy import deepcopy
from fractions import Fraction
import pytest

CASES=json.loads((Path(__file__).parent/'fixtures247/l4a_frozen_cases.json').read_text())
def evaluate(x):
    try:from pvpp_runtime.scaling import evaluate_alignment
    except ImportError:pytest.fail('Layer4A descriptive API is absent in parent246')
    return evaluate_alignment(x)
def req():
    return {'protocol':{'declared':True,'tau_c':'1/2','rule':'DECLARED_VALUES'},'relationships':[{'pair':'a-b','live_ij':['x'],'live_ji':['x'],'compat':{'x':'TRUE'},'representations':{}}]}
def get(d,p):
    for k in p.split('.'):
        if not isinstance(d,dict) or k not in d:return None
        d=d[k]
    return d
@pytest.mark.parametrize('case',CASES,ids=lambda t:t['id'])
def test_L4A247_unchanged_frozen_vector(case):
    out=evaluate(deepcopy(case['input']))
    for assertion in case['assertions']:
        op,path,*want=assertion
        assert op in ['eq','absent']
        assert (get(out,path)==want[0]) if op=='eq' else get(out,path) is None

@pytest.mark.parametrize('values',list(itertools.product(['TRUE','FALSE','UNRESOLVED'],repeat=3)))
def test_L4A247_truth_table(values):
    x=req();b=x['relationships'][0];b['live_ij']=b['live_ji']=['x','y','z'];b['compat']=dict(zip(['x','y','z'],values))
    out=evaluate(x);assert out['align']['a-b']==('ALIGNED' if 'TRUE' in values else ('UNRESOLVED' if 'UNRESOLVED' in values else 'NOT_ALIGNED'))

@pytest.mark.parametrize('mutation,kind',[
 ('missing_protocol','MISSING_REQUIRED_INPUT'),('missing_tau','MISSING_REQUIRED_INPUT'),
 ('tau_bool','INVALID_FIELD_TYPE'),('tau_nan','INVALID_FIELD_TYPE'),('tau_inf','INVALID_FIELD_TYPE'),
 ('tau_negative','TAU_OUT_OF_RANGE'),('tau_high','TAU_OUT_OF_RANGE'),('tau_badfraction','INVALID_FIELD_TYPE'),
 ('unknown_rule','UNKNOWN_PROTOCOL_RULE'),('extra_top','EXTRA_FIELD'),('extra_protocol','EXTRA_FIELD'),
 ('duplicate_pair','DUPLICATE_RELATIONSHIP'),('reverse_pair','DUPLICATE_RELATIONSHIP'),('self_pair','INVALID_RELATIONSHIP_ID'),
 ('bad_pair','INVALID_RELATIONSHIP_ID'),('duplicate_class','DUPLICATE_LIVE_CLASS'),('live_string','INVALID_FIELD_TYPE'),
 ('compat_bool','INVALID_COMPATIBILITY'),('missing_compat','MISSING_REQUIRED_INPUT'),('declared_string','INVALID_FIELD_TYPE'),
 ('extra_relation','EXTRA_FIELD'),('missing_relationships','MISSING_REQUIRED_INPUT')])
def test_L4A247_malformed_refuses_without_metrics(mutation,kind):
    x=req();p=x['protocol'];b=x['relationships'][0]
    if mutation=='missing_protocol':x.pop('protocol')
    elif mutation=='missing_tau':p.pop('tau_c')
    elif mutation.startswith('tau_'):p['tau_c']={'tau_bool':True,'tau_nan':float('nan'),'tau_inf':float('inf'),'tau_negative':-1,'tau_high':2,'tau_badfraction':'1/0'}[mutation]
    elif mutation=='unknown_rule':p['rule']='TRUST_SCORE'
    elif mutation=='extra_top':x['selector']=True
    elif mutation=='extra_protocol':p['selector']=True
    elif mutation=='extra_relation':b['selector']=True
    elif mutation=='duplicate_pair':x['relationships'].append(deepcopy(b))
    elif mutation=='reverse_pair':q=deepcopy(b);q['pair']='b-a';x['relationships'].append(q)
    elif mutation=='self_pair':b['pair']='a-a'
    elif mutation=='bad_pair':b['pair']='a-b-c'
    elif mutation=='duplicate_class':b['live_ij'].append('x')
    elif mutation=='live_string':b['live_ij']='x'
    elif mutation=='compat_bool':b['compat']['x']=True
    elif mutation=='missing_compat':b.pop('compat')
    elif mutation=='declared_string':p['declared']='true'
    elif mutation=='missing_relationships':x.pop('relationships')
    out=evaluate(x);assert out['integrity']['kind']==kind
    assert set(out)=={'integrity'}

def test_L4A247_missing_compatibility_is_unresolved():
    x=req();x['relationships'][0]['compat']={}
    out=evaluate(x);assert out['align']['a-b']=='UNRESOLVED' and out['coverage']==0

def test_L4A247_undeclared_does_not_consume_supplied_true():
    x=req();x['protocol']['declared']=False
    out=evaluate(x);assert out['compat_used']['a-b']['x']=='UNRESOLVED' and out['align']['a-b']=='UNRESOLVED'

@pytest.mark.parametrize('same,attested,expected',[(True,False,'UNRESOLVED'),(True,True,'ALIGNED'),(False,False,'NOT_ALIGNED')])
def test_L4A247_same_terms_do_not_prove_other_conditions(same,attested,expected):
    x=req();x['protocol']['rule']='SAME_TERMS_SECURITY_CONDITIONS'
    x['relationships'][0]['representations']={'a':{'x':'SECURED'},'b':{'x':'SECURED' if same else 'UNSECURED'}}
    x['relationships'][0]['compat']={'x':'TRUE'} if attested else {}
    assert evaluate(x)['align']['a-b']==expected

def test_L4A247_conflicting_representation_attestation_refuses():
    x=req();x['protocol']['rule']='SAME_TERMS_SECURITY_CONDITIONS'
    x['relationships'][0]['representations']={'a':{'x':'SECURED'},'b':{'x':'UNSECURED'}}
    assert evaluate(x)['integrity']['kind']=='CONTRADICTORY_COMPATIBILITY'

def test_L4A247_missing_representation_cannot_become_true():
    x=req();x['protocol']['rule']='SAME_TERMS_SECURITY_CONDITIONS'
    assert evaluate(x)['align']['a-b']=='UNRESOLVED'

def test_L4A247_exact_fractions_and_order_independence_no_mutation():
    x=req()
    for k,status in [('a-c','FALSE'),('b-c','UNRESOLVED')]:
        q=deepcopy(x['relationships'][0]);q['pair']=k;q['compat']={'x':status};x['relationships'].append(q)
    x['protocol']['tau_c']='1/3';before=deepcopy(x);out=evaluate(x)
    assert x==before and out['A_lo']==Fraction(1,3) and out['A_hi']==Fraction(2,3) and out['threshold']=='MET'
    x['protocol']['tau_c']='2/3';assert evaluate(x)['threshold']=='UNRESOLVED'
    x['protocol']['tau_c']='3/4';assert evaluate(x)['threshold']=='NOT_MET'
    x=before;x['relationships'].reverse();assert evaluate(x)==out
    assert out['scope']=='DESCRIPTIVE_ONLY'
    assert not {'selected','regime','adequacy','execution_licence','utility','score'}&out.keys()

@pytest.mark.parametrize('tau',[0,1,'1/3'])
def test_L4A247_empty_not_applicable(tau):
    x=req();x['protocol']['tau_c']=tau;x['relationships']=[]
    out=evaluate(x);assert all(out[k]=='NOT_APPLICABLE' for k in ['A_lo','A_hi','coverage','threshold'])
    assert out['resolved_fraction']=='NOT_REPORTED'

def test_L4A247_resolved_only_fraction_never_drives_threshold():
    x=req();x['protocol']['tau_c']='3/4'
    q=deepcopy(x['relationships'][0]);q['pair']='a-c';q['compat']={'x':'UNRESOLVED'};x['relationships'].append(q)
    out=evaluate(x);assert out['resolved_fraction']==1 and out['coverage']==Fraction(1,2) and out['threshold']=='UNRESOLVED'
