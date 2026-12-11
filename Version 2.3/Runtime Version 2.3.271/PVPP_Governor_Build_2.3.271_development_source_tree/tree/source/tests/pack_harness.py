"""Build 2.3.266: drives a pack through the real Runtime (propose_deferred, prepare_deferred) for the controls and the golden suite.
Test-only. The authority is the fixture authority, made to issue a permission for whichever EXEC id the decision selects (V7)."""
import hashlib, os, sys, tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
for sub in ("source", "service_source", "gate_source", "pack_source", "authority_source"):
    p = os.path.join(ROOT, sub)
    if os.path.isdir(p) and p not in sys.path: sys.path.insert(0, p)

from pvpp_governor_service import reference as R, _fixture as F          # noqa: E402
from pvpp_runtime import Runtime                                          # noqa: E402
from pvpp_runtime.governed import FixtureAuthority                        # noqa: E402
from pvpp_domain_pack.pack import ReferencePack, PackEnvironment          # noqa: E402
from pvpp_domain_pack import frame as FR                                   # noqa: E402


def ref(op, key, body, unit="x"):
    return {"unit_id": unit, "principal": "p1", "operation": op, "idempotency_key": key,
            "body_sha256": hashlib.sha256(body.encode()).hexdigest(), "admitted_utc": 1000.0}


class PermitAnyExec(FixtureAuthority):
    """Offers a valid permission for the subject asked about (the fixture authority; Build 267 builds the real issuer)."""
    def __init__(self, unit, snapshot):
        super().__init__([]); self.unit, self.snapshot, self.revision = unit, snapshot, 1
    def records(self, point, subject, unit, snapshot_id, scope_id, t):
        return [F.permit(R.GRANT_UNTIL, self.unit, snapshot_id or self.snapshot, policy=subject)] if subject and str(subject).endswith(":EXEC") else []
    from contextlib import contextmanager
    @contextmanager
    def fence(self):
        yield
    def evidence_for(self, record, t):
        return {**super().evidence(record, t), "revision": self.revision}


def default_profile(frame):
    p = dict(frame["profile"])
    return p


def make(unit, state, frame=None, expected_sha=None, profile_over=None, store=":memory:", dt=None):
    """A Runtime for `unit` whose pack is the reference pack on `frame` (path, dict or None for the shipped reference Frame)."""
    pack = ReferencePack(unit, frame, expected_sha)
    prof = F.profile(**(profile_over or {}), **{"relaxable_classes_by_regime": pack.frame["profile"]["relaxable_classes_by_regime"]}) \
        if False else F.profile(relaxable_classes_by_regime=pack.frame["profile"]["relaxable_classes_by_regime"], **(profile_over or {}))
    sc = {"unit": unit, "profile": prof, "initial_state": {"S": state}, "cycles": []}
    base = os.path.join(tempfile.mkdtemp(), "p")
    rt = Runtime(unit, prof, pack, PackEnvironment(pack), sc["initial_state"], store=store, governance=F.governance(),
                 authority=PermitAnyExec(unit, f"{unit}-t0"), provider=R._Provider(F.PROV, "prov-1", base))
    return rt, pack


def decide(rt, action, args, k="1"):
    p = rt.propose_deferred(ref("PROPOSE", "p" + k, "a" + k, rt.unit), action, args)
    d = rt.prepare_deferred(ref("DECIDE", "d" + k, "b" + k, rt.unit), p["result"]["proposal_id"], 1000.0)
    return p, d
