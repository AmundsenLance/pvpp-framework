"""Tests first for PR-02 anchoring and metadata; no frozen assertions changed."""
from pathlib import Path
import copy,json,subprocess,sys
import pytest
SRC=Path(__file__).resolve().parents[2];ROOT=SRC.parent

def invoke(args,cwd=ROOT):return subprocess.run([sys.executable,*map(str,args)],cwd=cwd,capture_output=True,text=True)
@pytest.fixture
def prepared(tmp_path):
    out=tmp_path/'caller';q=invoke([ROOT/'run_process_closure.py','--out',out]);assert q.returncode==0,q.stdout+q.stderr
    art=out/'artifacts'
    if not art.exists():art=out/'builder_artifacts'
    return out,art

def governor(art,out):return invoke(['-m','conformance.runner','--governor','--process-artifacts',art,'--json',out],SRC)

def test_every_expectation_anchored(prepared):
    _,a=prepared;x=json.loads((a/'expectations.json').read_text())
    assert len(x['entries'])==469
    assert len({e['id'] for e in x['entries']})==469
    assert all(e['source']=='OWNER_DERIVED' and len(e['sha256'])==64 for e in x['entries'])
    assert x['freeze_evidence']['time_check']=='UNAUTHENTICATED'

def test_eleven_current_owner_files(prepared):
    _,a=prepared;m=json.loads((a/'manifest.json').read_text())
    assert len(m['owners'])==11
    assert len(m['owner_identities'])==11
    g=next(e for e in m['owner_identities'] if e['key']=='D51')
    assert g['sha256']=='59581c0bb533d2463356476f95d847ae5a781c16981775076229436d20b7173f'
    assert g['draft']=='draft 5 (batch 2)'

def test_retired_and_claims_same_invocation(prepared,tmp_path):
    _,a=prepared;out=tmp_path/'g.json';q=governor(a,out);assert q.returncode==0,q.stdout+q.stderr
    g=json.loads(out.read_text());assert g['counts']=={'PASS':452,'OWNER_RETIRED':5,'OWNER_EXCLUDED':12}
    retired={x['id'] for x in g['results'] if x['result']=='OWNER_RETIRED'}
    assert retired=={'T3-A09','T3-A14','T3-A15','T3-CE-09a','T3-CE-09b'}
    assert g['audit']['claims_checked']==469 and g['audit']['counts_checked']

@pytest.mark.parametrize('which',['execution','time','last_expectation','claim_count'])
def test_real_pipeline_refuses_anchoring_gaps(prepared,tmp_path,which):
    _,a=prepared
    def edit(n,f):
        p=a/n;x=json.loads(p.read_text());f(x);p.write_text(json.dumps(x))
    if which=='execution':
        edit('executed.json',lambda x:x.append({'id':'T8-01','result':'PASS'}));edit('claims.json',lambda x:x[0].update(supported_by=['T8-01']))
    elif which=='time':
        edit('expectations.json',lambda x:(x.update(model_first_commit='2030-01-01T00:00:00Z'),x['entries'][0].update(frozen_at='2029-12-31T00:00:00Z')))
    elif which=='last_expectation':edit('expectations.json',lambda x:x['entries'][-1].update(source='EVALUATOR_OUTPUT'))
    else:edit('report_claims.json',lambda x:x['counts'].update(PASS=999))
    out=tmp_path/'refused.json';q=governor(a,out)
    assert q.returncode==2 and 'PIPELINE_REFUSED' in q.stdout+q.stderr,(q.stdout,q.stderr)
    assert not out.exists()

def test_successor_text_and_representation_label(prepared):
    _,a=prepared;rows={x['id']:x for x in json.loads((a/'owner_register.json').read_text())['tests']}
    assert rows['T5-A2-GG-04']['expected']['integrity']['kind']=='CONTRADICTORY_RECORDS'
    assert 'draft 5' in rows['T5-A2-GG-04']['rationale']
    assert rows['T5-A2-RA1-14']['expected']['P']['class']=='INADEQUATE'
    assert 'Appendix D' in rows['T5-A2-RA1-14']['rationale']
    assert rows['T5-F-04']['disposition_label'].startswith('REPRESENTATION_ONLY')

def test_caller_output_names_and_verifier(prepared,tmp_path):
    out,_=prepared
    assert not any(p.name.startswith('builder_') for p in out.rglob('*'))
    script=ROOT/'verify_build259r1.py'
    dest=tmp_path/'caller_verify.json';q=invoke([script,'--out',dest])
    assert q.returncode==0,q.stdout+q.stderr
    assert dest.exists()
