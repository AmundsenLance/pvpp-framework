"""Write durable before/after witnesses and a known first-cycle recovery limitation."""
import argparse,json,sys,subprocess,sqlite3
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'e2e'))
from reference_host import setup,scenario,Authority,LedgerProvider,key
from pvpp_runtime import Runtime,__version__
import pvpp_runtime

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--out',type=Path,required=True);a=ap.parse_args();a.out.mkdir(parents=True,exist_ok=True);results={'version':__version__}
    for name,kwargs in [('nan_validity',{'over':{'valid_until':float('nan')}}),('nan_revocation',{'revoked':float('nan')})]:
        rt,p,*_=setup(a.out/name,**kwargs);r=rt.run_cycle()
        results[name]={'entry':r['entry']['result'],'effect_records':r['governance']['effects'],'provider_calls':p.calls,'ledger_count':p.count()}
        assert p.calls==p.count()==0
    rt,p,*_=setup(a.out/'nan_clock',mode='before_commit_error');rt.run_cycle();adm=rt.store.admissions()[0]
    try:rt.reconcile(adm['admission_id'],now=float('nan'))
    except ValueError as e:results['nan_clock']={'error':str(e),'phase':rt.store.admission(adm['admission_id'])['phase']}
    else:raise AssertionError('invalid reconciliation time accepted')
    crash=a.out/'first_cycle_crash';crash.mkdir();paths=[str(Path(pvpp_runtime.__file__).resolve().parent.parent),str(Path(__file__).resolve().parents[1]/'e2e'),str(Path(__file__).resolve().parent)]
    code="""import sys,json
from pathlib import Path
sys.path[:0]=sys.argv[2:]
from reference_host import setup
p=Path(sys.argv[1]);rt,provider,iss,prov,cfg,auth=setup(p,mode='crash_after_commit')
(p/'restart.json').write_text(json.dumps({'cfg':cfg,'grants':auth.grants}))
rt.run_cycle()
"""
    proc=subprocess.run([sys.executable,'-c',code,str(crash),*paths],capture_output=True,text=True,timeout=10);assert proc.returncode==71,proc.stderr
    saved=json.loads((crash/'restart.json').read_text());p=LedgerProvider(crash/'effects.sqlite',key(),saved['cfg']['trusted_issuers']['issuer'])
    try:Runtime.from_scenario(scenario(),store=str(crash/'runtime.sqlite'),resume=True,governance=saved['cfg'],authority=Authority(saved['grants']),provider=p)
    except ValueError as e:message=str(e)
    else:raise AssertionError('known startup limitation unexpectedly changed')
    with sqlite3.connect(crash/'runtime.sqlite') as db:
        cycles=db.execute('SELECT COUNT(*) FROM cycles').fetchone()[0];phases=db.execute('SELECT phase FROM admissions').fetchall()
    assert p.count()==1 and cycles==0 and phases==[('ENTERING',)]
    results['first_cycle_crash']={'process_exit':proc.returncode,'committed_effects':p.count(),'committed_cycles':cycles,'journal_phases':phases,'resume_error':message,'classification':'OPEN_RECOVERY_LIMITATION; refusal preserves evidence, public Runtime resume/reconcile unavailable; do not reset journal or retry effect'}
    (a.out/'summary.json').write_text(json.dumps(results,indent=2)+'\n');print(json.dumps(results,indent=2))
if __name__=='__main__':main()
