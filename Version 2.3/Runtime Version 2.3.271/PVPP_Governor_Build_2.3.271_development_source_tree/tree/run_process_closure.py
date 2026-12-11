"""Caller-named qualification outputs; every report claim is audited in-memory."""
from pathlib import Path
import argparse,json,subprocess,sys
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'source'))
from conformance.process_audit import prepare,load,put

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--out',type=Path,required=True);a=ap.parse_args();out=a.out.resolve();out.mkdir(parents=True,exist_ok=False)
    artifacts=out/'artifacts';prepare(artifacts)
    def run(label,args,want):
        q=subprocess.run([sys.executable,'-m','conformance.runner',*args],cwd=ROOT/'source',capture_output=True,text=True)
        (out/(label+'.log')).write_text(q.stdout+q.stderr)
        assert q.returncode==want,(label,q.stdout,q.stderr)
        return q
    result=out/'governor_proposed.json'
    run('positive',['--governor','--process-artifacts',str(artifacts),'--json',str(result)],0)
    data=load(result);assert data['counts']=={'PASS':452,'OWNER_RETIRED':5,'OWNER_EXCLUDED':12} and not data['qualification']
    controls=[]
    for label,filename,edit,reason in [
        ('owner_hash','manifest.json',lambda x:x['owners'].update({'owner_spec.docx':'0'*64}),'OWNER_HASH_MISMATCH'),
        ('evaluator','expectations.json',lambda x:x['entries'][-1].update(source='EVALUATOR_OUTPUT'),'CIRCULAR_ORACLE'),
        ('untrusted_clock','expectations.json',lambda x:(x.update(model_first_commit='2030-01-01T00:00:00Z'),x['entries'][0].update(frozen_at='2029-12-31T00:00:00Z')),'UNAUTHENTICATED_TIME_METADATA'),
        ('unexecuted','claims.json',lambda x:x[0].update(supported_by=['T8-01']),'UNEXECUTED_TEST'),
        ('counts','report_claims.json',lambda x:x['counts'].update(PASS=999),'REPORT_CLAIMS_MISMATCH'),
        ('forged_execution','executed.json',lambda x:x.append({'id':'T8-01','result':'PASS'}),'UNEXECUTED_TEST')]:
        path=artifacts/filename;original=path.read_bytes();x=json.loads(original);edit(x);put(path,x)
        (out/('tampered_'+label+'.json')).write_bytes(path.read_bytes())
        noresult=out/('refused_'+label+'.json')
        q=run(label,['--governor','--process-artifacts',str(artifacts),'--json',str(noresult)],2)
        assert reason in q.stdout and not noresult.exists()
        controls.append({'control':label,'reason':reason,'exit':2,'no_result_written':True});path.write_bytes(original)
    put(out/'summary.json',{'qualification_build':'2.3.256','runtime_version':'2.3.253','counts':data['counts'],'status':'TARGET ONLY; OWNER SIGNATURES PENDING','qualified':False,'audit':data['audit'],'controls':controls,'freeze_evidence':load(artifacts/'expectations.json')['freeze_evidence']})
    print(json.dumps({'proposed':data['counts'],'controls':len(controls),'audit':data['audit'],'qualified':False},indent=2))
if __name__=='__main__':main()
