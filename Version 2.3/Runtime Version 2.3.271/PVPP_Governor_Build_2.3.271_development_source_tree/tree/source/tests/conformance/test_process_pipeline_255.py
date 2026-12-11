"""Tests first: exercise the real runner CLI with on-disk qualification artifacts."""
import hashlib,json,subprocess,sys
from pathlib import Path
import pytest
SRC=Path(__file__).resolve().parents[2]

def write(p,x):p.write_text(json.dumps(x,indent=2)+'\n')
def bundle(tmp):
    sys.path.insert(0,str(SRC))
    from conformance.process_audit import prepare
    p=tmp/'artifacts';prepare(p)
    return p

def run(p,out):return subprocess.run([sys.executable,'-m','conformance.runner','--process-artifacts',str(p),'--governor','--json',str(out)],cwd=SRC,capture_output=True,text=True)

def test_real_pipeline_accepts_four_process_cases(tmp_path):
    p=bundle(tmp_path);out=tmp_path/'result.json';q=run(p,out)
    assert q.returncode==0,q.stdout+q.stderr
    rows={x['id']:x for x in json.loads(out.read_text())['results']}
    for id in ['T2-A27a','T2-A27b','T2-A28','T2-A30']:assert rows[id]['result']=='PASS',rows[id]
    assert json.loads(out.read_text())['counts']=={'PASS':452,'OWNER_RETIRED':5,'OWNER_EXCLUDED':12}
    assert json.loads(out.read_text())['owner_signature']=='PENDING'

@pytest.mark.parametrize('tamper,reason',[('hash','OWNER_HASH_MISMATCH'),('evaluator','CIRCULAR_ORACLE'),('late','UNAUTHENTICATED_TIME_METADATA'),('claim','UNEXECUTED_TEST')])
def test_real_pipeline_refuses_tampered_artifacts(tmp_path,tamper,reason):
    p=bundle(tmp_path)
    if tamper=='hash':
        x=json.loads((p/'manifest.json').read_text());x['owners']['owner_spec.docx']='0'*64;write(p/'manifest.json',x)
    elif tamper in ('evaluator','late'):
        x=json.loads((p/'expectations.json').read_text())
        if tamper=='evaluator':x['entries'][0]['source']='EVALUATOR_OUTPUT'
        else:x['entries'][0]['frozen_at']='2026-10-26T00:00:00Z'
        write(p/'expectations.json',x)
    else:write(p/'claims.json',[{'id':'bad','supported_by':['T8-01']}])
    out=tmp_path/'result.json';q=run(p,out)
    assert q.returncode==2,(q.stdout,q.stderr)
    assert reason in q.stdout+q.stderr,(q.stdout,q.stderr)
    assert not out.exists()
