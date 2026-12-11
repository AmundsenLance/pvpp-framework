"""Durable first/later-cycle recovery witnesses; invoked by reproduction driver."""
import argparse,copy,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'e2e'))
from test_recovery_235 import crashed,openr,control
from reference_host import scenario,Authority
from pvpp_runtime import Runtime,__version__
ap=argparse.ArgumentParser();ap.add_argument('--out',type=Path,required=True);a=ap.parse_args();a.out.mkdir(parents=True,exist_ok=False)
summary={'version':__version__,'experiments':[]}
for idx in (0,1):
    path=a.out/('cycle_'+str(idx));saved,provider=crashed(path,idx)
    recovery=openr(path,saved,provider)
    before={'ledger_count':provider.count(),'committed_cycle':recovery.store.last_index(),'checkpoint_present':recovery.store.checkpoint() is not None}
    result=recovery.recover_cycle(now=2)
    state=recovery.store.state(idx);expected=control(a.out/('control_'+str(idx)),idx+1)
    assert state==expected and provider.count()==idx+1 and provider.calls==0
    audit=Runtime.open(str(path/'runtime.sqlite')).replay(idx)
    cfg=copy.deepcopy(saved['cfg']);cfg['provider']['trusted_keys']['ledger']=provider.signer.public_b64
    rt=Runtime.from_scenario(scenario(3),store=str(path/'runtime.sqlite'),resume=True,governance=saved['cfg'],authority=Authority(saved['grants']),provider=provider)
    rt.configure(cfg);next_result=rt.run_cycle()
    assert provider.calls==1 and provider.count()==idx+2
    assert rt.state==control(a.out/('next_control_'+str(idx)),idx+2)
    summary['experiments'].append({'crashed_cycle':idx,'before':before,'recovered_state':state,'control_state_equal':True,'recovery_provider_executions':0,'recovery_audit':audit,'fresh_cycle_after_recovery':next_result['cycle'],'final_ledger_count':provider.count(),'fresh_cycle_provider_executions':provider.calls,'configuration_note':'The test rotates the provider signing key explicitly through Runtime.configure for the next snapshot; no private keys are persisted.'})
(a.out/'summary.json').write_text(json.dumps(summary,indent=2,default=str)+'\n');print(json.dumps(summary,indent=2,default=str))
