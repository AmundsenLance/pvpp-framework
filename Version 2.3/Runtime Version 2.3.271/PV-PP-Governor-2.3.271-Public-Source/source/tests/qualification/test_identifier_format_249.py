from copy import deepcopy
from pathlib import Path
import sys
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parent))
from identifier_cases_249 import CF_CHARS,cf_case,control,CONTROLS
from pvpp_runtime.scaling import evaluate_alignment
@pytest.mark.parametrize('c',CF_CHARS,ids=lambda c:f'U+{ord(c):04X}')
@pytest.mark.parametrize('target',['live_ij','live_ji','representation_a','representation_b'])
@pytest.mark.parametrize('position',['leading','middle','trailing'])
def test_RR249_format_identifiers_refuse(c,target,position):
 x=cf_case(c,target,position);before=deepcopy(x);out=evaluate_alignment(x)
 assert x==before
 assert set(out)=={'integrity'} and out['integrity']['kind']=='INVALID_FIELD_TYPE'
@pytest.mark.parametrize('c',CF_CHARS,ids=lambda c:f'U+{ord(c):04X}')
@pytest.mark.parametrize('target',['pair_a','pair_b','compat_key','representation_class_key','representation_unit_key'])
def test_RR249_identity_key_paths_refuse(c,target):
 out=evaluate_alignment(cf_case(c,target))
 assert set(out)=={'integrity'} and out['integrity']['kind']=='INVALID_FIELD_TYPE'
@pytest.mark.parametrize('name',CONTROLS)
def test_RR249_unchanged_controls(name):
 x,expected=control(name);out=evaluate_alignment(x)
 assert 'integrity' not in out and out['align']['a-b']==expected
