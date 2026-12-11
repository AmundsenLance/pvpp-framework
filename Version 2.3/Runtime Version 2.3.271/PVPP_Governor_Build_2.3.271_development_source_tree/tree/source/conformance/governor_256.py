"""Governor qualification successor metadata; never imported by the runtime wheel."""
import copy,hashlib,json,zipfile
from pathlib import Path
from conformance.qualify_234 import registers
ROOT=Path(__file__).resolve().parents[2]
RETIRED=frozenset(['T3-A09','T3-A14','T3-A15','T3-CE-09a','T3-CE-09b'])
EXCLUDED=frozenset(['T8-01','T8-02','T8-03','T8-04','T8-05','T8-06','T8-07a','T8-07b','T8-07c','T8-08','T8-09','T8-10'])
def load(p):return json.loads(Path(p).read_text())
def encoded(x):return (json.dumps(x,indent=2,ensure_ascii=False,sort_keys=True)+'\n').encode()
def digest(body):return hashlib.sha256(body).hexdigest()
def owner_identities():return load(ROOT/'qualification_metadata/MFS12_CURRENT_OWNERS.json')
def freeze_evidence():
    a=load(ROOT/'qualification_metadata/FREEZE_ANCHOR.json');archive=ROOT/'parents'/a['parent_archive']
    if digest(archive.read_bytes())!=a['parent_sha256']:raise ValueError('PARENT_HASH_MISMATCH')
    with zipfile.ZipFile(archive) as z:
        pref=z.namelist()[0].split('/')[0]+'/'
        mb=z.read(pref+'SHA256_MANIFEST.json');m=json.loads(mb);body=z.read(pref+a['frozen_register_path'])
        if digest(mb)!=a['parent_manifest_sha256'] or digest(body)!=m[a['frozen_register_path']] or digest(body)!=a['frozen_register_sha256']:raise ValueError('FREEZE_ANCHOR_MISMATCH')
    if (ROOT/a['frozen_register_path']).read_bytes()!=body:raise ValueError('FROZEN_REGISTER_CHANGED')
    return a

def successor():
    _,_,reg,_=registers();reg=copy.deepcopy(reg)
    reg['historical_owner_manifest']={'status':'SUPERSEDED_REGISTERED_IDENTITY_METADATA','records':reg['owner_manifest']}
    reg['owner_manifest']=owner_identities()
    reg['governor_qualification']={'build':'2.3.256','runtime':'2.3.253','signature':'PENDING','qualification':False}
    for t in reg['tests']:
        if t['id'] in RETIRED:t['governor_disposition']={'class':'OWNER_RETIRED','basis':'Governance Binding v0.1 §9','counted_as_pass':False,'historical_record_preserved':True}
        elif t['id'] in EXCLUDED:t['governor_disposition']={'class':'OWNER_EXCLUDED','basis':'Production Closure Plan v1.2 §3.3','signature':'PENDING','counted_as_pass':False}
        if t['id']=='T5-A2-GG-04':
            t['superseded_metadata']={k:copy.deepcopy(t[k]) for k in ('expected','rationale','owners')}
            t['expected']={'integrity':{'stage':'G','subtype':'CORRUPT','kind':'CONTRADICTORY_RECORDS','domain':'infant_nutrition','dependency':'RD-1'},'rebuild_requested':True}
            t['rationale']='G v0.8 draft 5 §8 and Appendix E Epoch 4 finding: the reversed dependency reference is contradictory structural evidence, requiring integrity failure and the single rebuild; Master Architecture v1.6 §§4, 6. The former no-integrity/food-eligible expectation is superseded.'
            t['owners']=['D51: G v0.8 draft 5 §8 and Appendix E Epoch 4 finding','D72: Master Architecture v1.6 §§4, 6']
        elif t['id']=='T5-A2-RA1-14':
            t['superseded_metadata']={k:copy.deepcopy(t[k]) for k in ('expected','rationale','owners')}
            t['expected']={'P':{'class':'INADEQUATE','rt_failed_items':[1,4]}}
            t['rationale']='Restoration Adequacy v0.10 draft 4 §7.2 QA-03 and Appendix D: UNRESOLVED baseline reversibility must cover REVERSIBLE, IRREVERSIBLE and TERMINAL classes. Missing coverage fails item 1; the established corridor failure is not accepted as risk (item 4). §7.3 gives INADEQUATE. The former spec-gap expectation is superseded.'
            t['owners']=['D59: Adequacy v0.10 draft 4 §7.2 QA-03, §7.3, Appendix D']
        elif t['id']=='T5-F-04':t['disposition_label']='REPRESENTATION_ONLY key change; semantics preserved (SPS v1.3 §10 item 4; Master Architecture §6)'
    return reg

def disposition_rows(rows):
    result=copy.deepcopy(rows)
    for row in result:
        if row['id'] in RETIRED:
            row['historical_result']=row['result'];row['result']='OWNER_RETIRED';row['counted_as_pass']=False
        elif row['id'] in EXCLUDED:
            row['historical_result']=row['result'];row['result']='OWNER_EXCLUDED';row['counted_as_pass']=False
    return result
