"""Build 2.3.266/267: the unit factory that hosts the reference pack (service `--factory pvpp_domain_pack.service_factory:factory`).

Build 267: the authority is now the reference issuer (`pvpp_authority_ref`, evaluation only, file key). The provider is still the
fixture (its receipt key is public and deterministic), so the factory is still announced as a FIXTURE; the real effect gateway is
Build 268. Files beside the unit's store: `<store>.state.json` (optional initial state), `<store>.issuer.key` (the issuer's key,
created by `python -m pvpp_authority_ref keygen`; a missing or loose key parks the unit), `<store>.issuer.ledger` (what the
issuer signed), `<store>.pack.json` (the pack's pre-call state for the completion check).

The adapter hash the Gate pins covers the pack's source files, the issuer's source files and the Frame digest; the configuration
hash covers the issuer's public key, so a changed key is drift and the unit parks (Gate rule R-44/R-45)."""
import hashlib
import json
import os

from pvpp_runtime import Runtime
from pvpp_runtime.governed import FixtureProvider
from pvpp_governor_service import _fixture as F, reference as R
from pvpp_authority_ref import ReferenceIssuer
import pvpp_authority_ref

from .pack import ReferencePack, PackEnvironment
from .beta_provider import LedgerProvider
from . import frame as FR

_HERE = os.path.dirname(os.path.abspath(__file__))
_AUTH = os.path.dirname(os.path.abspath(pvpp_authority_ref.__file__))
_CODE = (("pack", _HERE, ("__init__.py", "args.py", "expr.py", "frame.py", "pack.py")),
         ("issuer", _AUTH, ("__init__.py", "keys.py", "issuer.py")))


def pack_adapter_sha256(frame_digest):
    h = hashlib.sha256()
    for tag, root, names in _CODE:
        for name in names:
            with open(os.path.join(root, name), "rb") as f:
                h.update(f"{tag}/{name}".encode() + b"\0" + hashlib.sha256(f.read()).digest())
    h.update(b"frame\0" + frame_digest.encode())
    return h.hexdigest()


def _fixture_window(store_path):
    """Fixture only (factory.is_fixture): `<store>.issuer.window` = {"seconds": n} may SHORTEN the issuer window below its default of 300 s, so the
    timed controls need not wait five minutes. It cannot lengthen it, and anything unreadable or out of range leaves the default."""
    try:
        with open(store_path + ".issuer.window") as f: n = json.load(f)["seconds"]
    except (OSError, ValueError, KeyError, TypeError):
        return 300
    return n if isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= 300 else 300


class _Parts:
    def __init__(self, unit_cfg):
        self.unit, self.store_path = unit_cfg["unit_id"], unit_cfg["store_path"]
        self.pack = ReferencePack(self.unit, persist_path=self.store_path + ".pack.json")     # raises FrameError on drift
        self.issuer = ReferenceIssuer(self.unit, self.store_path + ".issuer.key", self.store_path + ".issuer.ledger",
                                      self.pack.governs_subject, window=_fixture_window(self.store_path))   # raises IssuerError on a bad key
        self.governance = {**F.governance(), "trusted_issuers": self.issuer.trusted()}
        self.adapter_sha256 = pack_adapter_sha256(self.pack.frame_sha256)
        self.config_sha256 = F.sha(self.governance)

    def build(self, store_path):
        seed = {}
        try:
            with open(store_path + ".state.json") as f:
                seed = json.load(f)
        except FileNotFoundError:
            pass
        if not isinstance(seed, dict): raise ValueError("initial state file must hold a JSON object")
        pack = self.pack
        prof = F.profile(relaxable_classes_by_regime=pack.frame["profile"]["relaxable_classes_by_regime"])
        return Runtime(self.unit, prof, pack, PackEnvironment(pack), {"S": seed}, store=store_path, resume=True,
                       governance=self.governance, authority=self.issuer, provider=LedgerProvider(F.PROV, "prov-1", store_path))


def factory(unit_cfg):
    return _Parts(unit_cfg)


factory.is_fixture = True


def pins(unit_id, store_path):
    """The adapter and configuration hashes a unit config must carry for this unit and this issuer key."""
    parts = _Parts({"unit_id": unit_id, "store_path": store_path})
    return {"adapter_sha256": parts.adapter_sha256, "config_sha256": parts.config_sha256}
