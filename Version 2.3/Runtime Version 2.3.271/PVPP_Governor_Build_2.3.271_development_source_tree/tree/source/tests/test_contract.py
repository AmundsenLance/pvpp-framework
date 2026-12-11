"""The runtime's reference-contract deltas (pvpp_runtime.contract): the loaded schema differs from the file on disk in
exactly the declared deltas and nothing else."""
import copy
import json
import pvpp_runtime  # noqa: F401  (applies the deltas)
from pvpp_runtime import contract
from pvpp_runtime.core import schema as S
from pvpp_runtime.core.common import OWNER_OPTIONAL


def test_only_declared_deltas_differ():
    disk = json.load(open(S.SCHEMA_PATH))
    live = copy.deepcopy(S.SCHEMA)
    assert [d["id"] for d in contract.DELTAS] == ["RCF-218-01", "RCF-222-01", "RCF-230-01"]
    for st in ("PI", "PI_COMPLETENESS", "CONSTRAINTS"):        # undo RCF-222-01
        f = live["stages"][st]["fields"]
        assert f[-1]["path"] == "relaxable_classes_effective"
        f.pop()
    # undo RCF-230-01: one optional field in ℛ's Rpers, directly after prior_h_G_cert
    rf = live["stages"]["R"]["fields"]
    (i,) = [i for i, f in enumerate(rf) if f["path"] == "R.rpers.holding"]
    assert rf[i - 1]["path"] == "R.rpers.prior_h_G_cert"
    assert rf[i]["req"] == "OPTIONAL" and rf[i]["type"] == "list<enum:RegimeBasis>|null" and "§" in rf[i]["cite"]
    rf.pop(i)
    # undo RCF-218-01 on the live copy; the result must equal the file
    assert live["vocabularies"].pop("AdequacyRecordFlag")["values"] == sorted(set(disk["vocabularies"]["Flag"]["values"]) | {"VIOLATING_CANDIDATE"})
    (f,) = [f for f in live["stages"]["SIGMA"]["fields"] if f["path"] == "candidates[].flags"]
    assert f["type"] == "list<enum:AdequacyRecordFlag>"
    f["type"] = "list<enum:Flag>"
    assert live == disk


def test_rpers_holding_is_owner_optional_with_its_meaning():
    """RCF-230-01: absence has a stated owner meaning (ℛ §7 item 2), so the strict record may read it as absent."""
    basis = OWNER_OPTIONAL["R"]["R.rpers.holding"]
    assert "pre-2.3.230 rule" in basis and "§7" in basis
