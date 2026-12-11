"""Explicit archived-record interface encoding; no forecasting or benchmark execution.

The old whole-window evidence flag is replaced by D28's qualified-path assertion.
This does not authenticate the native model assumptions or complete M15 qualification.
"""
from pathlib import Path
from copy import deepcopy
import json,hashlib
ROOT=Path(__file__).resolve().parent/'fixtures243'
def inputs():
 path=ROOT/'m15_corrected_baseline.json';raw=path.read_bytes();a=json.loads(raw);ctx=json.loads((ROOT/'m15_historical_g_r.json').read_text())
 h=deepcopy(a['H_input']);snapshot='archived-PRE:'+a['detail']['seed_derivation']['packet_sha256'];h['snapshot_id']=snapshot
 for d in h['domains']:
  for b in d['branches']:
   rows=a['detail']['branches'][b['id']]['domains'][d['id']]['samples']
   b.update(evidence='PREFIX_QUALIFIED',model='SOLVER',solver_valid=True,solver_crossing='NO_CROSSING')
   b['qualified_path']={'domain_id':d['id'],'branch_id':b['id'],'snapshot_id':snapshot,'domain_revision':d['rev'],'threshold_revision':d['threshold_rev'],'h_revision':h['revision'],'source':'PERCEIVED','model_id':a['detail']['model_revision'],'model_revision':1,'continuation_id':'D28:NO_ACTION-plus-routine-counterparts','window':h['window'],'sample_step':1,'complete':True,'samples':[{'id':str(i),'time':row[0],'phase':row[1],'status':row[2],'evidence_refs':[f'sha256:{hashlib.sha256(raw).hexdigest()}#detail/branches/{b["id"]}/domains/{d["id"]}/samples/{i}']} for i,row in enumerate(rows)]}
 g=deepcopy(ctx['G']);g['h']={};g.pop('h_revision')  # composite owns this upstream-derived field
 return {'H':h,'G':g,'R':ctx['R']['R']}
