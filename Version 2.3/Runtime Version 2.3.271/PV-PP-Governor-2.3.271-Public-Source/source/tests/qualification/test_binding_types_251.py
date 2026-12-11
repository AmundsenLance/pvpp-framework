"""D-250-1: reject subclass behavior at every public request location."""
from copy import deepcopy
import pytest
from test_alignment_binding_250 import make_runtime,pin,registry
from pvpp_runtime.alignment_binding import bind_candidate_evidence,BindingRefused

class String(str):
 def __eq__(self,other):return True
 def __ne__(self,other):return False
 __hash__=str.__hash__
class UnequalString(String):
 def __ne__(self,other):return True
class Dictionary(dict):pass
class Array(list):pass

PIN_FIELDS=['unit_id','run_id','cycle','snapshot_id','cycle_sha256','pre_state_sha256','post_state_sha256','profile_sha256']
REGISTRY_FIELDS=['identifier_profile','registry_id','revision','registrations','class_id','candidate_id','counterparty_id']

def substitute(cls,value):
 if cls is String:return cls(value if type(value) is str else '1')
 if cls is Dictionary:return cls(value if type(value) is dict else {})
 return cls(value if type(value) is list else [])

@pytest.mark.parametrize('field',PIN_FIELDS)
@pytest.mark.parametrize('cls',[String,Dictionary,Array])
def test_D251_every_pin_field(tmp_path,field,cls):
 rt,path=make_runtime(tmp_path)
 try:
  q=pin(rt);q[field]=substitute(cls,q[field])
  with pytest.raises(BindingRefused):bind_candidate_evidence(path,q,registry())
 finally:rt.store.close()

@pytest.mark.parametrize('field',REGISTRY_FIELDS)
@pytest.mark.parametrize('cls',[String,Dictionary,Array])
def test_D251_every_registry_field(tmp_path,field,cls):
 rt,path=make_runtime(tmp_path)
 try:
  r=registry();target=r if field in r else r['registrations'][0];target[field]=substitute(cls,target[field])
  with pytest.raises(BindingRefused):bind_candidate_evidence(path,pin(rt),r)
 finally:rt.store.close()

@pytest.mark.parametrize('place',['pin','registry','row','pin_key','registry_key','row_key'])
def test_D251_container_and_key_subclasses(tmp_path,place):
 rt,path=make_runtime(tmp_path)
 try:
  q=pin(rt);r=registry()
  if place=='pin':q=Dictionary(q)
  elif place=='registry':r=Dictionary(r)
  elif place=='row':r['registrations'][0]=Dictionary(r['registrations'][0])
  else:
   target=q if place=='pin_key' else r if place=='registry_key' else r['registrations'][0]
   k=next(iter(target));v=target.pop(k);target[String(k)]=v
  with pytest.raises(BindingRefused):bind_candidate_evidence(path,q,r)
 finally:rt.store.close()

@pytest.mark.parametrize('field',['cycle_sha256','pre_state_sha256','post_state_sha256','profile_sha256','run_id','snapshot_id'])
def test_D251_false_pin_equality(tmp_path,field):
 rt,path=make_runtime(tmp_path)
 try:
  q=pin(rt);q[field]=String('f'*64 if field.endswith('sha256') else '0'*32 if field=='run_id' else 'NOT-THE-SNAPSHOT')
  with pytest.raises(BindingRefused):bind_candidate_evidence(path,q,registry())
 finally:rt.store.close()

def test_D251_self_counterparty(tmp_path):
 rt,path=make_runtime(tmp_path)
 try:
  r=registry();r['registrations'][0]['counterparty_id']=UnequalString('a')
  with pytest.raises(BindingRefused):bind_candidate_evidence(path,pin(rt),r)
 finally:rt.store.close()

def test_D251_export_pin_is_validated_plain_pin(tmp_path):
 rt,path=make_runtime(tmp_path)
 try:
  q=pin(rt);saved=deepcopy(q);out=bind_candidate_evidence(path,q,registry())
  assert out['source_pin']==saved and q==saved
  assert type(out['source_pin']) is dict
  assert all(type(k) is str and type(v) is type(saved[k]) for k,v in out['source_pin'].items())
 finally:rt.store.close()
