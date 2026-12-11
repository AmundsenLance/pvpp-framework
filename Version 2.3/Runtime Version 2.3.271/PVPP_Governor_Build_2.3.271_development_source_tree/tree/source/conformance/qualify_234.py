"""Reproduce frozen, inherited and owner-aligned protocols without rewriting frozen A2.
Exit 0 means the declared experiment reproduced, NOT a production-release decision.
"""
from pathlib import Path
import copy, json, hashlib, collections, argparse
from conformance import runner
from conformance.register_fixes import FIXES
ROOT=Path(__file__).resolve().parent
AMENDMENTS={
'T5-F-04':('Projection Service v1.3 section 10: required framing fields route to integrity failure and rebuild; wire key not prescribed', [['eq','integrity.kind','FRAMING_REQUEST_FIELDS_MISSING'],['not_in','replies.FR-2','FRAMING_EVIDENCE_UNRESOLVED'],['eq','integrity.field','framing_requests[].feasible_set_id'],['eq','rebuild_requested',True]]),
'T5-A2-GG-04':('G v0.8 section 8: contradictory dependency reference is CORRUPT', [['eq','integrity.stage','G'],['eq','integrity.subtype','CORRUPT'],['eq','integrity.kind','CONTRADICTORY_RECORDS'],['eq','integrity.domain','infant_nutrition'],['eq','integrity.dependency','RD-1'],['eq','rebuild_requested',True]]),
'T5-A2-RA1-14':('Adequacy v0.10 section 7.2 QA-03: unresolved baseline matches reversible, irreversible and terminal classes', [['eq','P.class','INADEQUATE'],['subset','P.rt_failed_items',[1,4]],['absent','__spec_gap__']])}

def registers():
    frozen=json.loads((ROOT/'test_register.json').read_text()); inherited=copy.deepcopy(frozen);changes=[]
    for t in inherited['tests']:
        if t['id'] in FIXES:
            before=copy.deepcopy(t);why,fn=FIXES[t['id']];fn(t)
            changes.append({'id':t['id'],'kind':'INHERITED','reason':why,'before':before,'after':copy.deepcopy(t)})
    aligned=copy.deepcopy(inherited)
    for t in aligned['tests']:
        before=copy.deepcopy(t)
        if t['id'] in ('T1-R-02','T1-R-04','T1-R-05','T1-R-11'):
            G=t['input']['G']
            for d in set(G['members'])-set(G['ub']):
                assert G['domain_bounds'][d][0] in ('UNRESOLVED','RIGHT_CENSORED')
                G['ub'][d]=None
            reason='G v0.8 sections 4-6 and R v0.7 sections 2,4; complete missing upper-bound fields from existing typed domain_bounds; assertions unchanged'
        elif t['id'] in AMENDMENTS:reason,t['assertions']=copy.deepcopy(AMENDMENTS[t['id']])
        else:continue
        changes.append({'id':t['id'],'kind':'OWNER_ALIGNED_SUCCESSOR','reason':reason,'before':before,'after':copy.deepcopy(t)})
    return frozen,inherited,aligned,changes

def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--out',type=Path,required=True);a=ap.parse_args();a.out.mkdir(parents=True,exist_ok=True)
    frozen,inherited,aligned,changes=registers();summary={}
    expected=[{'PASS':429,'FAIL':15,'ERROR':9,'NOT_RUN':16},{'PASS':446,'FAIL':7,'NOT_RUN':16},{'PASS':453,'NOT_RUN':16}]
    for name,reg,want in zip(('frozen','inherited','owner_aligned'),(frozen,inherited,aligned),expected):
        results=runner.run(reg['tests'],True);counts=dict(collections.Counter(x['result'] for x in results))
        summary[name]={'counts':counts,'expected':want,'experiment_reproduced':counts==want}
        (a.out/(name+'_results.json')).write_text(json.dumps({'counts':counts,'results':results},default=runner.default,indent=2)+'\n')
    (a.out/'owner_aligned_register.json').write_text(json.dumps(aligned,indent=2)+'\n')
    (a.out/'amendment_ledger.json').write_text(json.dumps({'frozen_sha256':hashlib.sha256((ROOT/'test_register.json').read_bytes()).hexdigest(),'changes':changes},indent=2)+'\n')
    summary['full_conformance']='NOT_QUALIFIED: 16 NOT_RUN; frozen nonpassing cases retained'
    summary['production_release']='NO_GO: additional release gates remain'
    (a.out/'summary.json').write_text(json.dumps(summary,indent=2)+'\n');print(json.dumps(summary,indent=2))
    return 0 if all(summary[k]['experiment_reproduced'] for k in ('frozen','inherited','owner_aligned')) else 1
if __name__=='__main__':raise SystemExit(main())
