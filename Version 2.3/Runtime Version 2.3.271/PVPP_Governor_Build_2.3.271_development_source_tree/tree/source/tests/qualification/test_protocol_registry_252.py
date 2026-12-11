"""Declared semantic associations under an externally pinned local authority."""
from copy import deepcopy
import hashlib
import pytest
from pvpp_runtime.trace import sha
from pvpp_runtime.alignment_registry import bind_protocol_registry,RegistryRefused
from test_alignment_binding_250 import make_runtime,pin,registry,BAD

def bundle(rt,candidate='S-buy'):
 q=pin(rt);r=registry(candidate)
 event=next(e for e in rt.store.cycle(0)['invocations'] if e['stage']=='PI' and e['phase']=='DECIDE')
 c=next(c for c in rt.store.blob(event['output'])['candidates'] if c['id']==candidate)
 definition={'class_id':'Trade','terms_id':'FoodForCash','security_id':'Unsecured','conditions_id':'Immediate'}
 d={'authority_id':'Owner1','protocol_id':'TradeProtocol','protocol_revision':1,'rule':'SAME_TERMS_SECURITY_CONDITIONS','unit_id':rt.unit,'registry_sha256':sha(r),'classes':[definition],
    'bindings':[{'class_id':'Trade','candidate_id':candidate,'counterparty_id':'b','pi_candidate_sha256':sha(c),'definition_sha256':sha(definition)}]}
 a={'authority_id':'Owner1','protocol_id':'TradeProtocol','protocol_revision':1,'registry_id':'Registry1','registry_revision':1,'declaration_sha256':sha(d)}
 return [q,r,d,a]

def call(path,values):return bind_protocol_registry(path,*values)
def reseal(values):values[3]['declaration_sha256']=sha(values[2])

@pytest.fixture
def case(tmp_path):
 rt,path=make_runtime(tmp_path)
 yield rt,path,bundle(rt)
 rt.store.close()

def test_R252_positive(case):
 rt,path,v=case;out=call(path,v)
 assert out['scope']=='PINNED_PROTOCOL_REGISTRY_ONLY'
 assert out['source_evidence']['source_pin']==v[0]
 assert out['protocol']=={'authority_id':'Owner1','protocol_id':'TradeProtocol','protocol_revision':1,'rule':'SAME_TERMS_SECURITY_CONDITIONS'}
 assert out['class_bindings']['Trade']['definition']==v[2]['classes'][0]
 assert out['class_bindings']['Trade']['binding']==v[2]['bindings'][0]
 assert out['declaration_sha256']==sha(v[2]) and out['trusted_anchor_sha256']==sha(v[3])
 assert 'NOT_GOVERNED' in out['authority_basis']
 assert not any(k in out for k in ['alignment','live_ij','live_ji','threshold','selection'])

@pytest.mark.parametrize('field',['authority_id','protocol_id','protocol_revision','registry_id','registry_revision','declaration_sha256'])
def test_R252_wrong_anchor(case,field):
 _,path,v=case;v[3][field]='0'*64 if field.endswith('sha256') else 2 if field.endswith('revision') else 'Other'
 kind='DECLARATION_NOT_PINNED' if field=='declaration_sha256' else 'REGISTRY_SCOPE_MISMATCH' if field.startswith('registry_') else 'AUTHORITY_SCOPE_MISMATCH'
 with pytest.raises(RegistryRefused,match="^"+kind+"$"):call(path,v)

@pytest.mark.parametrize('field',['authority_id','protocol_id','protocol_revision','rule','unit_id','source_pin_sha256','registry_sha256'])
def test_R252_changed_declaration_without_anchor(case,field):
 _,path,v=case;v[2][field]='1'*64 if field.endswith('sha256') else 2 if field.endswith('revision') else 'Other'
 kind='DECLARATION_SHAPE' if field=='source_pin_sha256' else 'DECLARATION_NOT_PINNED'
 with pytest.raises(RegistryRefused,match="^"+kind+"$"):call(path,v)

@pytest.mark.parametrize('change',['wrong_unit','source_pin','registry_hash','bad_rule','protocol_bool','protocol_zero','registry_revision_bool','authority_mismatch','protocol_mismatch','revision_mismatch','registry_identity'])
def test_R252_coherent_digest_not_enough(case,change):
 _,path,v=case;q,r,d,a=v
 if change=='wrong_unit':d['unit_id']='Other'
 elif change=='source_pin':q['cycle_sha256']='0'*64
 elif change=='registry_hash':d['registry_sha256']='0'*64
 elif change=='bad_rule':d['rule']='DECLARED_VALUES'
 elif change=='protocol_bool':d['protocol_revision']=a['protocol_revision']=True
 elif change=='protocol_zero':d['protocol_revision']=a['protocol_revision']=0
 elif change=='registry_revision_bool':r['revision']=a['registry_revision']=True;d['registry_sha256']=sha(r)
 elif change=='authority_mismatch':d['authority_id']='Other'
 elif change=='protocol_mismatch':d['protocol_id']='Other'
 elif change=='revision_mismatch':d['protocol_revision']=2
 elif change=='registry_identity':r['registry_id']='Other';d['registry_sha256']=sha(r)
 reseal(v)
 kind={'wrong_unit':'DECLARATION_SOURCE_MISMATCH','source_pin':'SOURCE_PIN_MISMATCH','registry_hash':'DECLARATION_REGISTRY_MISMATCH','bad_rule':'PROTOCOL_RULE_UNSUPPORTED','protocol_bool':'PROTOCOL_REVISION_INVALID','protocol_zero':'PROTOCOL_REVISION_INVALID','registry_revision_bool':'PROTOCOL_REVISION_INVALID','authority_mismatch':'AUTHORITY_SCOPE_MISMATCH','protocol_mismatch':'AUTHORITY_SCOPE_MISMATCH','revision_mismatch':'AUTHORITY_SCOPE_MISMATCH','registry_identity':'REGISTRY_SCOPE_MISMATCH'}[change]
 with pytest.raises(RegistryRefused,match="^"+kind+"$"):call(path,v)

@pytest.mark.parametrize('change',['missing_class','duplicate_class','extra_class','missing_binding','duplicate_binding','extra_binding','wrong_definition','wrong_candidate_digest','wrong_candidate','wrong_counterparty','wrong_class','extra_definition_key','extra_binding_key','unknown_terms','self_counterparty'])
def test_R252_registry_correspondence(case,change):
 _,path,v=case;q,r,d,a=v
 if change=='missing_class':d['classes']=[]
 elif change=='duplicate_class':d['classes']*=2
 elif change=='extra_class':x=deepcopy(d['classes'][0]);x['class_id']='Extra';d['classes'].append(x)
 elif change=='missing_binding':d['bindings']=[]
 elif change=='duplicate_binding':d['bindings']*=2
 elif change=='extra_binding':x=deepcopy(d['bindings'][0]);x['class_id']='Extra';d['bindings'].append(x)
 elif change=='wrong_definition':d['bindings'][0]['definition_sha256']='0'*64
 elif change=='wrong_candidate_digest':d['bindings'][0]['pi_candidate_sha256']='0'*64
 elif change=='wrong_candidate':d['bindings'][0]['candidate_id']='S-cont'
 elif change=='wrong_counterparty':d['bindings'][0]['counterparty_id']='Other'
 elif change=='wrong_class':d['bindings'][0]['class_id']='Other'
 elif change=='extra_definition_key':d['classes'][0]['score']=1
 elif change=='extra_binding_key':d['bindings'][0]['selection']='S-buy'
 elif change=='unknown_terms':d['classes'][0]['terms_id']=None;d['bindings'][0]['definition_sha256']=sha(d['classes'][0])
 elif change=='self_counterparty':r['registrations'][0]['counterparty_id']=d['bindings'][0]['counterparty_id']='a';d['registry_sha256']=sha(r)
 reseal(v)
 kind={'missing_class':'CATALOGUE_INVENTORY_MISMATCH','duplicate_class':'DUPLICATE_CLASS_DEFINITION','extra_class':'CATALOGUE_INVENTORY_MISMATCH','missing_binding':'CATALOGUE_INVENTORY_MISMATCH','duplicate_binding':'DUPLICATE_CLASS_BINDING','extra_binding':'CATALOGUE_INVENTORY_MISMATCH','wrong_definition':'CLASS_DEFINITION_MISMATCH','wrong_candidate_digest':'PI_CANDIDATE_MISMATCH','wrong_candidate':'REGISTRATION_BINDING_MISMATCH','wrong_counterparty':'REGISTRATION_BINDING_MISMATCH','wrong_class':'CATALOGUE_INVENTORY_MISMATCH','extra_definition_key':'CLASS_DEFINITION_SHAPE','extra_binding_key':'CLASS_BINDING_SHAPE','unknown_terms':'IDENTIFIER_PROFILE_REFUSED','self_counterparty':'SELF_COUNTERPARTY'}[change]
 with pytest.raises(RegistryRefused,match="^"+kind+"$"):call(path,v)

@pytest.mark.parametrize('place',['authority_id','protocol_id','terms_id','security_id','conditions_id'])
@pytest.mark.parametrize('bad',['x\x00','x y','x\u034f','é','x\ud800'])
def test_R252_positive_profiles(case,place,bad):
 _,path,v=case;q,r,d,a=v
 if place in ['authority_id','protocol_id']:d[place]=a[place]=bad
 else:d['classes'][0][place]=bad;d['bindings'][0]['definition_sha256']=sha(d['classes'][0]) if '\ud800' not in bad else '0'*64
 if '\ud800' in bad:
  # Hashing a surrogate is itself invalid, so a bogus pin must still refuse.
  a['declaration_sha256']='0'*64
 else:reseal(v)
 kind='SOURCE_OR_DECLARATION_INVALID' if '\ud800' in bad and place not in ['authority_id','protocol_id'] else 'IDENTIFIER_PROFILE_REFUSED'
 with pytest.raises(RegistryRefused,match="^"+kind+"$"):call(path,v)

class String(str):
 def __eq__(self,x):return True
 __hash__=str.__hash__
class Dictionary(dict):pass
class Array(list):pass
@pytest.mark.parametrize('place',['anchor','declaration','anchor_hash','terms','classes','bindings','binding_row','definition_key'])
def test_R252_subclasses(case,place):
 _,path,v=case;q,r,d,a=v
 if place=='anchor':v[3]=Dictionary(a)
 elif place=='declaration':v[2]=Dictionary(d)
 elif place=='anchor_hash':a['declaration_sha256']=String(a['declaration_sha256'])
 elif place=='terms':d['classes'][0]['terms_id']=String('FoodForCash')
 elif place=='classes':d['classes']=Array(d['classes'])
 elif place=='bindings':d['bindings']=Array(d['bindings'])
 elif place=='binding_row':d['bindings'][0]=Dictionary(d['bindings'][0])
 else:
  x=d['classes'][0];val=x.pop('terms_id');x[String('terms_id')]=val
 kind='REQUEST_TYPE_INVALID'
 with pytest.raises(RegistryRefused,match="^"+kind+"$"):call(path,v)

@pytest.mark.parametrize('index',[2,3])
@pytest.mark.parametrize('kind',['none','extra','missing','list'])
def test_R252_shapes(case,index,kind):
 _,path,v=case
 if kind=='none':v[index]=None
 elif kind=='list':v[index]=[]
 elif kind=='extra':v[index]['score']=1
 else:v[index].pop(next(iter(v[index])))
 kind='DECLARATION_SHAPE' if index==2 else 'ANCHOR_SHAPE'
 with pytest.raises(RegistryRefused,match="^"+kind+"$"):call(path,v)

def test_R252_reissued_definition_requires_new_anchor(case):
 _,path,v=case;old=call(path,v);v[2]['classes'][0]['security_id']='Secured';v[2]['bindings'][0]['definition_sha256']=sha(v[2]['classes'][0])
 kind='DECLARATION_NOT_PINNED'
 with pytest.raises(RegistryRefused,match="^"+kind+"$"):call(path,v)
 reseal(v);new=call(path,v)
 assert old['declaration_sha256']!=new['declaration_sha256']
 assert new['class_bindings']['Trade']['definition']['security_id']=='Secured'

def test_R252_inadequate_stays_unqualified(case):
 rt,path,_=case;v=bundle(rt,'S-cont');out=call(path,v)
 assert not out['source_evidence']['candidates']['Trade']['qualified']

def test_R252_no_mutation_reopen(case):
 rt,path,v=case;saved=deepcopy(v);before=hashlib.sha256(path.read_bytes()).hexdigest();one=call(path,v)
 one['class_bindings']['Trade']['definition']['terms_id']='Changed';two=call(path,v)
 assert two['class_bindings']['Trade']['definition']==v[2]['classes'][0]
 assert v==saved and hashlib.sha256(path.read_bytes()).hexdigest()==before

def test_R252_request_mutation_isolated(case,monkeypatch):
 import pvpp_runtime.alignment_registry as module
 _,path,v=case;old=deepcopy(v);real=module.bind_candidate_evidence
 def mutate(*args):
  result=real(*args);v[2]['classes'][0]['terms_id']='Changed';v[3]['declaration_sha256']='0'*64;return result
 monkeypatch.setattr(module,'bind_candidate_evidence',mutate)
 out=call(path,v);assert out['declaration_sha256']==sha(old[2]) and out['class_bindings']['Trade']['definition']==old[2]['classes'][0]

def test_R252_source_advanced_between_reads_refuses(case,monkeypatch):
 import pvpp_runtime.alignment_registry as module
 rt,path,v=case;real=module.bind_candidate_evidence
 def advance(*args):
  result=real(*args);rt.run_cycle();return result
 monkeypatch.setattr(module,'bind_candidate_evidence',advance)
 kind='SOURCE_ADVANCED_DURING_BIND'
 with pytest.raises(RegistryRefused,match="^"+kind+"$"):call(path,v)

# 253 corrections: tests are in this file so the unchanged mutation runner sees them.
def test_R253_cycle_zero_anchor_reused_on_cycle_one(case):
 rt,path,v=case;first=call(path,v);old=deepcopy(v);rt.run_cycle();v[0]=pin(rt)
 second=call(path,v)
 assert v[2:]==old[2:] and first['declaration_sha256']==second['declaration_sha256']
 assert first['trusted_anchor_sha256']==second['trusted_anchor_sha256']
 assert second['source_evidence']['source_pin']==v[0] and v[0]['cycle']==1

def test_R253_changed_actual_candidate_refuses_old_anchor(tmp_path):
 from pvpp_runtime import Runtime
 from test_alignment_binding_250 import rename,scenario,cycle
 second=cycle();second['evidence']['PI']['seeds'][1]['addresses']=[]
 path=tmp_path/'changed.sqlite';rt=Runtime.from_scenario(rename(scenario([cycle(),second]),'a'),store=str(path))
 try:
  rt.run_cycle();v=bundle(rt);rt.run_cycle();v[0]=pin(rt)
  with pytest.raises(RegistryRefused,match='^PI_CANDIDATE_MISMATCH$'):call(path,v)
 finally:rt.store.close()

def test_R253_changed_definition_old_anchor(case):
 _,path,v=case;v[2]['classes'][0]['terms_id']='Changed'
 with pytest.raises(RegistryRefused,match='^DECLARATION_NOT_PINNED$'):call(path,v)

def test_R253_same_index_rewrite_between_reads(case,monkeypatch):
 import pvpp_runtime.alignment_registry as module
 from pvpp_runtime.trace import dumps
 rt,path,v=case;real=module.bind_candidate_evidence
 def rewrite(*args):
  result=real(*args);c=rt.store.cycle(0);c['rewrite_note']='changed'
  rt.store.db.execute('update cycles set result=? where idx=0',(dumps(c),));rt.store.db.commit();return result
 monkeypatch.setattr(module,'bind_candidate_evidence',rewrite)
 with pytest.raises(RegistryRefused,match='^SOURCE_CHANGED_DURING_BIND$'):call(path,v)

@pytest.mark.parametrize('error',[ValueError,TypeError,RuntimeError,UnicodeError,RegistryRefused])
def test_R253_unexpected_exceptions_normalized(case,monkeypatch,error):
 import pvpp_runtime.alignment_registry as module
 _,path,v=case
 def fail(*args):raise error('PRIVATE_ERROR_TEXT')
 monkeypatch.setattr(module,'_bind',fail)
 with pytest.raises(RegistryRefused,match='^SOURCE_OR_DECLARATION_INVALID$') as caught:call(path,v)
 assert type(caught.value.__cause__) is error

def test_R253_binding_refusal_kind_preserved(case,monkeypatch):
 import pvpp_runtime.alignment_registry as module
 from pvpp_runtime.alignment_binding import BindingRefused
 _,path,v=case
 def fail(*args):raise BindingRefused('SOURCE_PIN_MISMATCH')
 monkeypatch.setattr(module,'_bind',fail)
 with pytest.raises(RegistryRefused,match='^SOURCE_PIN_MISMATCH$'):call(path,v)
