"""The reference fixture factory (build 2.3.261, D-S4). FIXTURE ONLY: never the default, never implied.

It builds, for each configured unit, the same scripted fixture unit the G1 to G3 controls use: a Runtime built from a
scenario with `resume=True`, a fixture authority, and a fixture provider that refuses to execute and cannot look anything
up. It is the only place in this package that builds a Runtime. It is NOT the real adapter, authority service or effect
gateway (L-13: Phases 4 and 5). The service names it explicitly on the command line and announces it as a fixture.
"""
from contextlib import contextmanager
from pathlib import Path

from pvpp_runtime import Runtime, governed as G

from . import _fixture as F

GRANT_UNTIL = 2_500_000_000            # the fixture permission's expiry, in epoch seconds


class _Authority(G.FixtureAuthority):
    """The fixture authority with the fence and revision evidence that the deferred lifecycle asks for."""

    def __init__(self, **kw):
        super().__init__([F.permit(**kw)])
        self.revision = 1

    @contextmanager
    def fence(self):
        yield

    def evidence_for(self, record, t):
        return {**super().evidence(record, t), "revision": self.revision}


class _Provider(G.FixtureProvider):
    """Never executes (a marker file records any attempt) and never finds anything (lookups are counted)."""

    def __init__(self, key_, pid, base):
        super().__init__(key_, pid)
        self.base = base

    def execute(self, *args, **kw):
        Path(self.base + ".exec").write_text("x")
        raise AssertionError("the Governor must never call execute")

    def lookup(self, request):
        with open(self.base + ".lookups", "a") as handle:
            handle.write("x\n")
        return None


class _Parts:
    """What the unit host needs: the hashes it will actually use, and a builder that opens the store."""
    adapter_sha256 = F.PINS["adapter_sha256"]
    config_sha256 = F.PINS["config_sha256"]

    def __init__(self, unit_cfg):
        self.unit = unit_cfg["unit_id"]
        self.governance = F.governance()

    def build(self, store_path):
        return Runtime.from_scenario(
            F.scene(self.unit), store=store_path, resume=True, governance=self.governance,
            authority=_Authority(valid_until=GRANT_UNTIL, unit=self.unit, snapshot=f"{self.unit}-t0"),
            provider=_Provider(F.PROV, "prov-1", store_path))


def factory(unit_cfg):
    return _Parts(unit_cfg)


factory.is_fixture = True
