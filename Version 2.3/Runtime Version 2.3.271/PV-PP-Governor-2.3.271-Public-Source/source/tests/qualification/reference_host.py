"""Reference integration host: synthetic scenario decisions, real durable ledger effects.
Trusted in-process runtime and host, one runtime owner per runtime SQLite store.
Provider serializes duplicate admissions atomically; no sandbox/tenant isolation claim.
"""
import copy, json, os, sqlite3, threading, time
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pvpp_runtime.governed import IssuerKey, effect_digest, signature_ok
from pvpp_runtime import Runtime
import scenarios as S

class Authority:
    def __init__(self, records, revoked=None, available=True):
        self.grants=records;self.revoked=revoked;self.available=available
    def records(self,*args):return copy.deepcopy(self.grants)
    def evidence(self,record,t):
        return {'issuer_standing':'ESTABLISHED','delegation':'ESTABLISHED','revocation':{'status':'CURRENT' if self.available else 'UNAVAILABLE','revoked_at':self.revoked}}

def key():return IssuerKey(Ed25519PrivateKey.generate())
def grant(issuer,snapshot='i-t0',**over):
    body={'record_id':'permit:'+snapshot,'revision':1,'issuer_id':'issuer','issuer_authority_ref':'local-registry','delegation_chain_ref':'local-chain','unit_id':'i','role_id':'operator','decision_snapshot_id':snapshot,'subject_ref':'S-buy','purpose':'EXECUTE','valid_from':0,'valid_until':10,'revocation_ref':'local-revocations','verifier_requirements':['signature','standing','delegation','revocation']}
    body.update(over);return issuer.sign(body)
def config(issuer,provider):
    return {'configuration_id':'reference-1','trusted_issuers':{'issuer':issuer.public_b64},'restrictions':[],'permission_required':True,'advisories':[],'provider':{'trusted_keys':{'ledger':provider.public_b64},'timeout_seconds':1.,'expiry_margin':1}}

def scenario(n=1,duplicate=False):
    env=copy.deepcopy(S.buy_events())
    for e in env['realized']:
        if e['event']=='purchase':e['policy']='S-buy'
    if duplicate:env['realized'].append(copy.deepcopy(next(e for e in env['realized'] if e['event']=='purchase')))
    cycles=[]
    for i in range(n):
        cycle_env=copy.deepcopy(env)
        if n > 1:
            for e in cycle_env['realized']:
                if e['event']=='purchase':e['episode']='S-buy@'+str(i)
        cycles.append(S.cycle(environment=cycle_env))
    return S.scenario(cycles)

class LedgerProvider:
    def __init__(self,path,signer,issuer_public,mode='normal'):
        self.path=str(path);self.signer=signer;self.issuer_public=issuer_public;self.mode=mode
        self.calls=0;self.lock=threading.Lock();self.finished=threading.Event()
        with sqlite3.connect(self.path) as db:
            db.executescript('CREATE TABLE IF NOT EXISTS effects (admission TEXT PRIMARY KEY, digest TEXT NOT NULL, effect TEXT NOT NULL, receipt TEXT NOT NULL); CREATE TABLE IF NOT EXISTS totals (id INTEGER PRIMARY KEY, purchases INTEGER NOT NULL); INSERT OR IGNORE INTO totals VALUES(1,0);')
    def execute(self,admission,effect):
        with self.lock:self.calls+=1
        # Authority validity is the runtime's responsibility; this endpoint verifies
        # the issuer signature and grant identity and atomically commits one ledger effect.
        if not signature_ok(admission['grant'],self.issuer_public):raise ValueError('grant signature')
        if admission['grant']['record_id']!=admission['record_id']:raise ValueError('grant identity')
        digest=effect_digest(effect)
        if self.mode=='before_commit_error':raise OSError('injected provider failure before commit')
        db=sqlite3.connect(self.path,timeout=10);db.execute('PRAGMA synchronous=FULL');db.execute('BEGIN IMMEDIATE')
        try:
            prev=db.execute('SELECT digest,receipt FROM effects WHERE admission=?',(admission['admission_id'],)).fetchone()
            if prev:
                if prev[0]!=digest:raise ValueError('admission effect mismatch')
                receipt=json.loads(prev[1])
            else:
                receipt=self.signer.sign({'provider_id':'ledger','admission_id':admission['admission_id'],'record_id':admission['record_id'],'effect_sha256':digest,'status':'EFFECT'})
                db.execute('INSERT INTO effects VALUES(?,?,?,?)',(admission['admission_id'],digest,json.dumps(effect),json.dumps(receipt)))
                db.execute('UPDATE totals SET purchases=purchases+1 WHERE id=1')
            db.commit()
        except BaseException:db.rollback();raise
        finally:db.close()
        if self.mode=='crash_after_commit':os._exit(71)
        if self.mode=='timeout_after_commit':time.sleep(.12)
        self.finished.set()
        if self.mode=='tampered_receipt':receipt={**receipt,'effect_sha256':'wrong'}
        return receipt
    def lookup(self,admission):
        with sqlite3.connect(self.path) as db:r=db.execute('SELECT receipt FROM effects WHERE admission=?',(admission['admission_id'],)).fetchone()
        return json.loads(r[0]) if r else None
    def count(self):
        with sqlite3.connect(self.path) as db:return db.execute('SELECT purchases FROM totals WHERE id=1').fetchone()[0]
    def read_layer1_state(self,runtime_state):
        """Reference host readback: project its durable effect ledger over host-held base state."""
        state=copy.deepcopy(runtime_state)
        with sqlite3.connect(self.path) as db:
            effects=[json.loads(r[0]) for r in db.execute('SELECT effect FROM effects ORDER BY rowid')]
        for effect in effects:
            for key,delta in effect.get('delta',{}).items():state[key]=state.get(key,0)+delta
        return state

def setup(path,over=None,mode='normal',n=1,duplicate=False,revoked=None,available=True):
    path=Path(path);path.mkdir(parents=True,exist_ok=True);iss,prov=key(),key()
    provider=LedgerProvider(path/'effects.sqlite',prov,iss.public_b64,mode)
    cfg=config(iss,prov)
    if mode=='timeout_after_commit':cfg['provider']['timeout_seconds']=.02
    auth=Authority([grant(iss,'i-t'+str(i),**(over or {})) for i in range(n)],revoked,available)
    rt=Runtime.from_scenario(scenario(n,duplicate),store=str(path/'runtime.sqlite'),governance=cfg,authority=auth,provider=provider)
    return rt,provider,iss,prov,cfg,auth
