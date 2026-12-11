"""D1/D2 correction matrix; evaluator stub is injected by external test runner."""
from copy import deepcopy
from fractions import Fraction
import pytest
import pvpp_runtime.scaling as scaling

def request(representation='equal',attestation=None):
    reps={'a':{'x':'SECURED'},'b':{'x':'SECURED'}}
    if representation=='different':reps['b']['x']='UNSECURED'
    if representation=='missing_left':reps.pop('a')
    if representation=='missing_right':reps.pop('b')
    if representation=='missing_both':reps={}
    return {'protocol':{'declared':True,'tau_c':'1/2','rule':'SAME_TERMS_SECURITY_CONDITIONS'},'relationships':[{'pair':'a-b','live_ij':['x'],'live_ji':['x'],'compat':{} if attestation is None else {'x':attestation},'representations':reps}]}

def expected_compat(rep,att):
    if rep=='different':return 'REFUSED' if att=='TRUE' else 'FALSE'
    if att=='FALSE':return 'FALSE'
    if rep=='equal' and att=='TRUE':return 'TRUE'
    return 'UNRESOLVED'

@pytest.mark.parametrize('rep',['equal','different','missing_left','missing_right','missing_both'])
@pytest.mark.parametrize('att',[None,'TRUE','FALSE','UNRESOLVED'])
def test_D1_complete_matrix(rep,att):
    x=request(rep,att);before=deepcopy(x);out=scaling.evaluate_alignment(x);assert x==before
    expected=expected_compat(rep,att)
    if expected=='REFUSED':
        assert set(out)=={'integrity'} and out['integrity']['kind']=='CONTRADICTORY_COMPATIBILITY'
    else:
        assert 'integrity' not in out,out
        assert out['compat_used']['a-b']['x']==expected
        assert out['align']['a-b']=={'TRUE':'ALIGNED','FALSE':'NOT_ALIGNED','UNRESOLVED':'UNRESOLVED'}[expected]
        assert out['A_lo']==(1 if expected=='TRUE' else 0)
        assert out['A_hi']==(0 if expected=='FALSE' else 1)
        assert out['threshold']=={'TRUE':'MET','FALSE':'NOT_MET','UNRESOLVED':'UNRESOLVED'}[expected]

@pytest.mark.parametrize('identifier',[' x','x ','\tx','x\n','\u00a0x'])
@pytest.mark.parametrize('target',['live_ij','live_ji','representation_a','representation_b'])
def test_D2_padding_refuses(target,identifier):
    x=request('equal',None);b=x['relationships'][0]
    if target.startswith('representation'):b['representations']['a' if target.endswith('_a') else 'b']['x']=identifier
    else:b[target]=[identifier]
    out=scaling.evaluate_alignment(x)
    assert set(out)=={'integrity'} and out['integrity']['kind']=='INVALID_FIELD_TYPE'

@pytest.mark.parametrize('target',['live','representation'])
def test_D2_case_remains_exact(target):
    x=request('equal',None);b=x['relationships'][0]
    if target=='live':b['live_ji']=['X']
    else:b['representations']['b']['x']='secured'
    out=scaling.evaluate_alignment(x)
    assert 'integrity' not in out
    assert out['align']['a-b']=='NOT_ALIGNED'
