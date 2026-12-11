"""Build 2.3.269 controls, unit U2: seeded fuzz smoke (reduced in the suite; the full 10,000 per target is run by run_fuzz_269.py and recorded as evidence).
C-F-SEED: the same (seed, target, i) gives the same case on any run; a recorded case replays to an acceptable answer on a fresh service.
C-F-ORACLE: the oracle can fail (it rejects a body that is not JSON, an unknown code, a code not allowed on the route). Author-run, non-independent."""
import hashlib, json, os, pathlib, sys
import pytest
sys.path.insert(0, os.path.dirname(__file__))
import rig_268 as R                                                            # noqa: E402
import fuzz_269 as F                                                           # noqa: E402

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the Gate's socket needs Linux peer credentials")
SMOKE_N = 300
PINNED_DIGEST = {"propose": "ae9083e9a29c7c0fba235ba625194f3ae73d51007ac76c4b692dab3711100e50"}   # run_fuzz_269.py seed 269, first 2000 cases of the propose target (evidence JSON)


def test_c_f_seed_same_seed_same_cases():
    for t in F.TARGETS:
        assert F.case_digest(269, t, 200) == F.case_digest(269, t, 200)
        assert F.case_digest(269, t, 200) != F.case_digest(270, t, 200)
    assert F.make_case(269, "decide", 17) == F.make_case(269, "decide", 17)
    assert F.case_digest(269, "propose", 2000) == PINNED_DIGEST["propose"]           # not drift in the generator since the recorded run


@pytest.mark.parametrize("target", F.TARGETS)
def test_c_f_smoke_each_target(tmp_path, target):
    r = F.run_target(tmp_path, target, SMOKE_N, 269)
    assert r["failures"] == [], r["failures"][:3]
    assert r["service_alive"] and r["live_probe"][0] == 200
    assert isinstance(r["journals"], dict) and all(isinstance(v, int) for v in r["journals"].values()), r["journals"]
    assert r["normal_transaction_afterwards"] == "WORKS", r["normal_transaction_afterwards"]
    assert r["same_unit_decide_afterwards"] == "WORKS", r["same_unit_decide_afterwards"]


def test_c_f_seed_recorded_case_replays_on_fresh_service(tmp_path):
    a = F.run_target(tmp_path / "a", "redeem", 120, 269)
    b = F.run_target(tmp_path / "b", "redeem", 120, 269)
    assert a["tally"] == b["tally"] and a["failures"] == b["failures"] == []        # same cases, same classes of answer on a fresh service


def test_c_f_oracle_can_fail():
    case = F.make_case(269, "propose", 0)
    case = dict(case, method="POST", path="/v1/units/com/propose")
    ok = {"request_id": "0" * 32, "api_version": "1", "profile": "x", "outcome": "DENIED", "code": "INVALID_INPUT"}
    assert F.judge(case, (400, ok, 10)) is None
    assert "not JSON" in F.judge(case, (500, None, 10))
    assert "closed vocabulary" in F.judge(case, (400, dict(ok, code="BOOM"), 10))
    assert "missing" in F.judge(case, (400, {"code": "INVALID_INPUT"}, 10))
    assert "unknown outcome" in F.judge(case, (400, dict(ok, outcome="MAYBE"), 10))
    assert "bad request_id" in F.judge(case, (400, dict(ok, request_id="zz"), 10))
