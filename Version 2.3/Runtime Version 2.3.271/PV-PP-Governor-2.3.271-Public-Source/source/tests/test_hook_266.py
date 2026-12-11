"""Build 2.3.266 controls C-HK: the optional adapter hook `bind_proposal` and the read-only earlier-proposal lookup (IR-1, IR-1b).
Tests written BEFORE the hook. They need the service fixture helpers (candidate/service_source); they are skipped if absent."""
import copy, hashlib, json, os, sys, tempfile
import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
for sub in ("source", "service_source", "gate_source"):
    p = os.path.join(ROOT, sub)
    if os.path.isdir(p) and p not in sys.path: sys.path.insert(0, p)
pytest.importorskip("pvpp_governor_service")
from pvpp_governor_service import reference as R, _fixture as F          # noqa: E402
from pvpp_runtime import Runtime                                          # noqa: E402
from pvpp_runtime.adapter import FixtureAdapter                           # noqa: E402
from pvpp_runtime.environment import FixtureEnvironment                   # noqa: E402
from pvpp_runtime.errors import AdapterError                              # noqa: E402

# the invocation-log digest of one deferred decision with the shipped fixture, computed on the untouched Build 265 tree
HK1_DIGEST = "3ddfc587abc4e76cb9a25d9a44efd62e00ab2437266352d3a2b64da71b35f8d9"


def ref(op, key, body):
    return {"unit_id": "i", "principal": "p1", "operation": op, "idempotency_key": key,
            "body_sha256": hashlib.sha256(body.encode()).hexdigest(), "admitted_utc": 1000.0}


def build(adapter_cls, unresolved=False):
    sc = F.scene("i")
    if unresolved: sc["cycles"][0]["evidence"] = F.evidence(all_unresolved=True)
    base = os.path.join(tempfile.mkdtemp(), "p")
    return Runtime(sc["unit"], sc["profile"], adapter_cls(sc), FixtureEnvironment(sc), sc["initial_state"], store=":memory:",
                   governance=F.governance(), authority=R._Authority(valid_until=R.GRANT_UNTIL, unit="i", snapshot="i-t0"),
                   provider=R._Provider(F.PROV, "prov-1", base))


def drive(rt, action="x.buy", args=None, k="k"):
    p = rt.propose_deferred(ref("PROPOSE", "p" + k, "a" + k), action, args if args is not None else {"n": 1})
    d = rt.prepare_deferred(ref("DECIDE", "d" + k, "b" + k), p["result"]["proposal_id"], 1000.0)
    return p, d


def log_key(rt):
    ck = rt.store.checkpoint()
    return [(e["phase"], e["stage"], e["operator"], e["input"], e["output"]) for e in ck["entries"]]


class Hooked(FixtureAdapter):
    calls = None

    def bind_proposal(self, proposal, lookup):
        self.__class__.calls = getattr(self.__class__, "calls", None) or []
        self.__class__.calls.append((copy.deepcopy(proposal), lookup))
        return {"status": "MAPPED", "class_id": "x.buy", "reason_code": None}


class Raising(FixtureAdapter):
    def bind_proposal(self, proposal, lookup):
        raise AdapterError("pack refuses this call")


def test_hk1_default_is_a_noop_and_the_log_is_unchanged():
    rt = build(FixtureAdapter)
    p, d = drive(rt)
    assert d["status"] == "OK" and d["result"]["state"] == "SELECTED"
    assert hashlib.sha256(json.dumps(log_key(rt)).encode()).hexdigest() == HK1_DIGEST
    assert not any(e[1] == "bind_proposal" for e in log_key(rt))


def test_hk2_hook_called_once_before_evidence_and_recorded():
    Hooked.calls = []
    rt = build(Hooked)
    p, d = drive(rt)
    assert d["result"]["state"] == "SELECTED" and len(Hooked.calls) == 1
    proposal, lookup = Hooked.calls[0]
    assert proposal["proposal_id"] == p["result"]["proposal_id"] and proposal["action_type"] == "x.buy"
    assert proposal["arguments"] == {"n": 1} and len(proposal["arguments_sha256"]) == 64
    assert proposal["snapshot_id"] == "i-t0" and proposal["unit_id"] == "i" and "admitted_utc" not in proposal
    ck = rt.store.checkpoint()
    first_ext = [e for e in ck["entries"] if e["phase"] == "EXTERNAL" and e["operator"] == "ADAPTER"]
    assert first_ext[0]["stage"] == "bind_proposal"
    assert [e["stage"] for e in first_ext[1:2]] == ["evidence"]
    from pvpp_runtime.trace import loads
    out = loads(ck["blobs"][first_ext[0]["output"]])
    assert out == {"status": "MAPPED", "class_id": "x.buy", "reason_code": None}


def test_hk3_replay_of_a_hooked_cycle_matches():
    Hooked.calls = []
    rt = build(Hooked, unresolved=True)                    # an all-unresolved cycle is refused and committed at once
    p, d = drive(rt)
    assert d["status"] == "REFUSED" and d["refusal"]["code"] == "UNRESOLVED" and len(Hooked.calls) == 1
    rep = rt.replay(rt.store.last_index())
    # "cycle result differs" is present on the untouched Build 265 tree for every deferred cycle (pre-existing, recorded as a
    # finding); the hook must add no other difference: no log divergence, no unconsumed or missing recorded external input
    diffs = [d for d in rep["reexecution"]["differences"] if d != "cycle result differs"]
    assert diffs == [] and rep["operators"]["match"] and rep["orchestration"]["match"], rep
    ck = rt.store.cycle(rt.store.last_index())
    assert [e["stage"] for e in ck["invocations"] if e["operator"] == "ADAPTER"][0] == "bind_proposal"


def test_hk4_lookup_is_read_only_and_finds_an_earlier_proposal():
    Hooked.calls = []
    rt = build(Hooked)
    p1 = rt.propose_deferred(ref("PROPOSE", "pa", "a"), "x.buy", {"n": 7})
    sha7 = rt.store.get_proposal("i", p1["result"]["proposal_id"])["arguments_sha256"]
    p2, d = drive(rt, k="2")
    _, lookup = Hooked.calls[0]
    before = rt.store.db.execute("SELECT count(*) FROM deferred_proposal").fetchone()[0]
    got = lookup(sha7)
    assert got["proposal_id"] == p1["result"]["proposal_id"] and got["arguments"] == {"n": 7}
    assert lookup(sha7[:16])["proposal_id"] == p1["result"]["proposal_id"]
    assert lookup("0" * 64) is None and lookup("") is None and lookup(None) is None
    assert rt.store.db.execute("SELECT count(*) FROM deferred_proposal").fetchone()[0] == before


def test_hk5_adapter_error_in_the_hook_fails_closed():
    rt = build(Raising)
    p = rt.propose_deferred(ref("PROPOSE", "pr", "a"), "x.buy", {"n": 1})
    with pytest.raises(AdapterError):
        rt.prepare_deferred(ref("DECIDE", "dr", "b"), p["result"]["proposal_id"], 1000.0)
    assert rt.store.get_deferred_cycle(proposal_id=p["result"]["proposal_id"]) is None      # no decision recorded
    assert rt.store.checkpoint() is None                                                      # nothing pending
