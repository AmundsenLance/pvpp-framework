"""Build 242: a receipt verified by recovery is valid host-sync provenance."""
import sys
from pathlib import Path
import pytest
from pvpp_runtime import Runtime
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_recovery_235 import crashed,openr
from reference_host import scenario,Authority
from test_recovery_state_sync_239 import durable_snapshot

def recovered(tmp_path):
 saved,provider=crashed(tmp_path)
 session=openr(tmp_path,saved,provider);session.recover_cycle(now=2);session.close()
 rt=Runtime.from_scenario(scenario(3),store=str(tmp_path/'runtime.sqlite'),resume=True,governance=saved['cfg'],authority=Authority(saved['grants']),provider=provider)
 return rt,provider,rt.store.admissions()[0]['admission_id']

def test_HS242_01_recovery_verified_receipt_can_authorize_host_sync_provenance(tmp_path):
 rt,provider,aid=recovered(tmp_path)
 assert rt.store.reconciliations()[-1]['basis']=='RECOVERY_SIGNED_RECEIPT_VERIFIED'
 calls=provider.calls
 staged=rt.synchronize_state(rt.state['S'],'recovered-sync','verified-host',1,2,[aid])
 assert staged['status']=='PENDING'
 assert rt.store.pending_state_sync()['admission_ids']==[aid]
 assert provider.calls==calls==0
 rt.store.close()

def test_HS242_02_unverified_reconciliation_basis_is_still_refused(tmp_path):
 rt,provider,aid=recovered(tmp_path)
 rt.store.db.execute("UPDATE reconciliations SET basis='UNVERIFIED_HOST_ASSERTION'");rt.store.db.commit()
 before=durable_snapshot(rt)
 with pytest.raises(ValueError,match='verified signed-effect reconciliation'):
  rt.synchronize_state(rt.state['S'],'unverified-sync','host',1,2,[aid])
 assert durable_snapshot(rt)==before and rt.store.pending_state_sync() is None
 assert provider.calls==0
 rt.store.close()
