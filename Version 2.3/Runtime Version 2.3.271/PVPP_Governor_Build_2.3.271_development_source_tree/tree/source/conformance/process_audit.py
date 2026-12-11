"""Audit qualification artifacts and report claims against this invocation.

No file supplies authoritative execution results. Supplied execution/claim files
are untrusted claims compared with fresh in-memory results. Chronology is not
authenticated; freeze identity comes from a preserved parent manifest.
"""
import copy,datetime,json,tempfile,shutil
from pathlib import Path
from collections import Counter
from conformance import governor_256 as gov
load=gov.load
class AuditRefused(ValueError):pass
def put(p,x):Path(p).write_bytes(gov.encoded(x))
def sha(p):return gov.digest(Path(p).read_bytes())
def safe(root,name):
    p=(root/name).resolve()
    if not p.is_relative_to(root.resolve()):raise AuditRefused('ARTIFACT_PATH_INVALID')
    return p

def manifest_check(root):
    m=load(root/'manifest.json')
    if not m['owners']:raise AuditRefused('OWNER_MANIFEST_EMPTY')
    expected={e['artifact_path']:e['sha256'] for e in gov.owner_identities()}
    for n,h in m['owners'].items():
        if sha(safe(root,n))!=h:raise AuditRefused('OWNER_HASH_MISMATCH')
    if m['owners']!=expected or m['owner_identities']!=gov.owner_identities():raise AuditRefused('OWNER_IDENTITY_MISMATCH')
    if sha(root/'owner_register.json')!=m['register_sha256']:raise AuditRefused('OWNER_HASH_MISMATCH')
    if (root/'owner_register.json').read_bytes()!=gov.encoded(gov.successor()):raise AuditRefused('REGISTER_NOT_ANCHORED')
    return {'run':'ACCEPTED','fallback_to_other_revision':False}

def oracle_check(root):
    x=load(root/'expectations.json');reg=gov.successor();ids=[t['id'] for t in reg['tests']]
    if 'model_first_commit' in x or any('frozen_at' in e for e in x['entries']):raise AuditRefused('UNAUTHENTICATED_TIME_METADATA')
    if x['freeze_evidence']!=gov.freeze_evidence():raise AuditRefused('FREEZE_ANCHOR_MISMATCH')
    if len(x['entries'])!=469 or [e['id'] for e in x['entries']]!=ids:raise AuditRefused('EXPECTATION_COVERAGE_INVALID')
    accepted=[];rejected={};h=gov.digest(gov.encoded(reg))
    for e,t in zip(x['entries'],reg['tests']):
        reason=None
        if e['source']!='OWNER_DERIVED' or e['source']!=t['expected_provenance']:reason='CIRCULAR_ORACLE'
        elif e['sha256']!=h or e['artifact']!='owner_register.json' or e['frozen_register_sha256']!=x['freeze_evidence']['frozen_register_sha256']:reason='EXPECTATION_HASH_MISMATCH'
        if reason:rejected[e['id']]=reason
        else:accepted.append(e['id'])
    return {'accepted':accepted,'rejected':rejected}

def validate(root):
    root=Path(root)
    try:
        manifest_check(root);o=oracle_check(root)
        if o['rejected']:raise AuditRefused(next(iter(o['rejected'].values())))
    except AuditRefused:raise
    except Exception as e:raise AuditRefused('ARTIFACT_INVALID') from e

def claims_for(rows):return [{'id':r['id'],'result':r['result'],'supported_by':[r['id']]} for r in rows]
def audit_report(rows,report):
    """Authoritative rows are fresh in-memory outputs, never a caller file."""
    want={'counts':dict(Counter(r['result'] for r in rows)),'claims':claims_for(rows)}
    if report!=want:raise AuditRefused('REPORT_CLAIMS_MISMATCH')
    return {'claims_checked':len(rows),'counts_checked':True,'execution_authority':'SAME_INVOCATION_IN_MEMORY','expectations_checked':469,'owners_checked':11,'time_check':'UNAUTHENTICATED'}

class ProcessContext:
    def __init__(self,root):self.root=Path(root);validate(self.root)
    def execute(self,stage,data):
        # Frozen process vectors are controls on the actual artifact validators.
        with tempfile.TemporaryDirectory(prefix='pvpp_process_') as work:
            root=Path(work);shutil.copytree(self.root,root,dirs_exist_ok=True)
            if stage=='PROCESS_RUN_MANIFEST':
                if data['manifest']['spec_manifest']!=data['actual']['spec_manifest']:
                    m=load(root/'manifest.json');n=next(iter(m['owners']));m['owners'][n]='0'*64;put(root/'manifest.json',m)
                try:return manifest_check(root)
                except AuditRefused as e:return {'run':'REFUSED','reason':str(e),'fallback_to_other_revision':False}
            if stage=='PROCESS_ORACLE_AUDIT':
                # Run mutations of actual expectation artifacts through the same
                # all-register audit, one declared control at a time.
                accepted=[];rejected={}
                original=load(root/'expectations.json')
                for e in data['tests']:
                    x=copy.deepcopy(original);x['entries'][0]['source']=e['expected_provenance']
                    # Only this frozen vector asserts a relative chronology. It
                    # exercises refusal; no historical time authentication claimed.
                    if datetime.datetime.fromisoformat(e['frozen_at'].replace('Z','+00:00'))>datetime.datetime.fromisoformat(data['model_first_commit_at'].replace('Z','+00:00')):
                        x['entries'][0]['frozen_at']=e['frozen_at']
                    put(root/'expectations.json',x)
                    try:
                        q=oracle_check(root)
                        if q['rejected']:rejected[e['id']]=next(iter(q['rejected'].values()))
                        else:accepted.append(e['id'])
                    except AuditRefused as err:
                        if str(err)=='UNAUTHENTICATED_TIME_METADATA':rejected[e['id']]='FROZEN_AFTER_MODEL'
                        else:raise
                return {'accepted':accepted,'rejected':rejected}
            if stage=='PROCESS_CLAIM_AUDIT':
                from conformance.runner import run,REG
                tests=load(REG)['tests'];ids=set(data['executed_tests'])
                actual=run([t for t in tests if t['id'] in ids],True)
                passed={r['id'] for r in actual if r['result']=='PASS'}
                return {'accepted':[c['id'] for c in data['claims'] if c['supported_by'] and set(c['supported_by'])<=passed],
                        'rejected':[c['id'] for c in data['claims'] if not c['supported_by'] or not set(c['supported_by'])<=passed]}
            raise AuditRefused('UNKNOWN_PROCESS_STAGE')
    def finish(self,rows):
        """Called after the same invocation has produced its results."""
        try:
            if load(self.root/'executed.json')!=rows:raise AuditRefused('UNEXECUTED_TEST')
            if load(self.root/'claims.json')!=claims_for(rows):raise AuditRefused('UNEXECUTED_TEST')
            return audit_report(rows,load(self.root/'report_claims.json'))
        except AuditRefused:raise
        except Exception as e:raise AuditRefused('ARTIFACT_INVALID') from e

def prepare(root):
    """Prepare claims from this invocation's actual runner results, never fixtures."""
    from conformance.runner import run
    root=Path(root);root.mkdir(parents=True,exist_ok=True);reg=gov.successor();freeze=gov.freeze_evidence()
    for e in gov.owner_identities():
        path=root/e['artifact_path'];path.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(gov.ROOT/e['local_path'],path)
    put(root/'owner_register.json',reg);h=sha(root/'owner_register.json')
    put(root/'manifest.json',{'owners':{e['artifact_path']:e['sha256'] for e in gov.owner_identities()},'owner_identities':gov.owner_identities(),'register_sha256':h})
    put(root/'expectations.json',{'freeze_evidence':freeze,'entries':[{'id':t['id'],'source':t['expected_provenance'],'artifact':'owner_register.json','sha256':h,'frozen_register_sha256':freeze['frozen_register_sha256']} for t in reg['tests']]})
    context=ProcessContext(root);actual=gov.disposition_rows(run(reg['tests'],True,context))
    put(root/'executed.json',actual);put(root/'claims.json',claims_for(actual))
    report={'counts':dict(Counter(r['result'] for r in actual)),'claims':claims_for(actual)};audit_report(actual,report);put(root/'report_claims.json',report)
    return actual
