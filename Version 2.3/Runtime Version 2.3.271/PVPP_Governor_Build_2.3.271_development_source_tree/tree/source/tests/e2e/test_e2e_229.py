"""V2.3.229 regressions. V2.3.228 fixed RD-227-01 (Σ re-reading candidate records in every pairwise comparison), but its
read memo also wrapped the plain envelope records that Σ compares on the ENVELOPE basis. Those reads check nothing, so the
memo only added work: on the real Asterion M15 M1 record (ENVELOPE basis, 242 candidates in the pairwise stages) Σ took
about 25% longer than on 227. 228 was withdrawn before testing. 229 reads plain records directly and memoizes only
strict-record reads. 228's tests covered only the BRANCH_BY_BRANCH basis; these cover the ENVELOPE basis.

The golden hashes below were produced by V2.3.227 (source 162c4631…5210); 229 must reproduce them.
Basis: Σ v1.16 §§4–7 (§5 item 4: the envelope over a candidate's own retained branches; §7.1: the D1-P profile)."""
import copy, hashlib, os, sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "core"))
from test_p3e1_fixes import sin, scand
from pvpp_runtime.core import sigma as S
from pvpp_runtime.core.common import StrictRecord, run_guarded
from pvpp_runtime.trace import dumps

PROFILE = {"order": [["capability"], ["objectives"], ["reach"]]}


def _h(o):
    return hashlib.sha256(dumps(o).encode()).hexdigest()


def _env_cand(cid, T, order, cap, reach="UNRESOLVED"):
    """Four branches with a response and no κ correspondence: Σ compares on the ENVELOPE basis (§5 item 2)."""
    c = scand(cid, T, order, cls="ROBUSTLY_ADEQUATE", nbranch=4)
    for b in c["branches"].values():
        b["r"] = "fixed-local"; b["cap"] = dict(cap); b["reach"] = reach
    return c


def _env_tied(n):
    return sin([_env_cand(f"P{i:03d}", {"food": ["CENSORED"]}, i, {"a": 100}) for i in range(n)], ["food"])


def _cases():
    yield "env_tied_30", _env_tied(30)
    yield "env_graded_30", sin([_env_cand(f"P{i:03d}", {"food": ["EXACT", 3 + i % 4] if i % 3 else ["CENSORED"], "water": ["CENSORED"]}, i,
                                          {"a": 100}) for i in range(30)], ["food", "water"])
    caps = [_env_cand(f"P{i:03d}", {"food": ["CENSORED"]}, i, {"a": 90 + i % 5, "t": 100 - (i % 3)}) for i in range(24)]
    yield "env_cap_profile_24", sin(copy.deepcopy(caps), ["food"], d1p_profile=PROFILE)
    yield "env_cap_noprofile_24", sin(copy.deepcopy(caps), ["food"])


GOLDEN_227 = {                                             # canonical-output SHA-256 under V2.3.227; outcome, deciding, selected, |A3 or A4|
    "env_tied_30": ("d877a11727ec7c87b2faa7bac979ccb9736028c1b95961db4eb457896ee18aef", "SELECTED", "RESIDUAL", "P000"),
    "env_graded_30": ("547d8df11aadc633091bccda3c437cefbf6c6459e51ce77522e1407521008fab", "SELECTED", "RESIDUAL", "P000"),
    "env_cap_profile_24": ("fe98656efad8cda0020f709ddf0f685a8182b7a83ce18db8edecb3a627c09e79", "SELECTED", "PROFILE", "P009"),
    "env_cap_noprofile_24": ("c5d0972b60cafc25aaf195550a4c2ca94ef2876d1952beaa148fc19d1c10f782", "SELECTED", "RESIDUAL", "P000"),
}


@pytest.mark.parametrize("name", sorted(GOLDEN_227))
def test_envelope_basis_output_equals_227(name):
    x = dict(_cases())[name]
    out = run_guarded(S.sigma, copy.deepcopy(x))
    assert set(out["basis_per_stage"].values()) == {"ENVELOPE"}
    h, outcome, deciding, selected = GOLDEN_227[name]
    assert (out.get("outcome"), out.get("deciding"), out.get("selected")) == (outcome, deciding, selected)
    assert _h(out) == h


def test_profile_resolves_reach_incomparability_by_capability():
    """With reach UNRESOLVED on both sides and no objectives, the declared profile capability > objectives > reach lets a
    strict componentwise capability gain decide (Σ §7.1); without a profile the same candidates go to residual."""
    x = dict(_cases())
    with_p = run_guarded(S.sigma, copy.deepcopy(x["env_cap_profile_24"]))
    without = run_guarded(S.sigma, copy.deepcopy(x["env_cap_noprofile_24"]))
    assert with_p["sets"]["A3"] == without["sets"]["A3"] and len(with_p["sets"]["A3"]) == 24
    assert with_p["sets"]["A4"] == ["P009"] and with_p["no_substantive_reason"] is False
    assert without["no_substantive_reason"] is True


# ------------------------------------------------------------------ the 229 change: plain records bypass the memo
def _contexts(x):
    seen, real = [], S.Ctx.__init__

    def init(self, *a, **k):
        real(self, *a, **k); seen.append(self)

    S.Ctx.__init__ = init
    try:
        out = S.sigma(copy.deepcopy(x))
    finally:
        S.Ctx.__init__ = real
    return out, seen


def test_plain_envelope_records_are_not_memoized():
    out, ctxs = _contexts(_env_tied(12))
    assert ctxs and all(c.kind == "ENVELOPE" for c in ctxs)
    entries = [v for c in ctxs for v in c._memo.values()]
    assert entries, "the strict per-candidate reads (CS, US) are still memoized"
    assert not any(type(rec) is dict for rec, _ in entries)
    assert all(isinstance(rec, StrictRecord) for rec, _ in entries)


def test_read_returns_the_direct_value_for_plain_and_strict_records():
    ctx = S.Ctx([], None, [], {}, {})
    plain = {"T": {"food": ["CENSORED"]}, "none": None}
    assert ctx.read(plain, "T") is plain["T"] and ctx.read(plain, "none") is None and not ctx._memo
    with pytest.raises(KeyError):
        ctx.read(plain, "absent")


def _checks(n):
    real, calls = StrictRecord._typed, [0]

    def typed(self, k, v):
        calls[0] += 1; return real(self, k, v)

    StrictRecord._typed = typed
    try:
        S.sigma(_env_tied(n))
    finally:
        StrictRecord._typed = real
    return calls[0]


def test_envelope_read_time_checks_grow_linearly():
    """On the ENVELOPE basis the per-pair strict reads are the candidates' CS and US in D1; they are read once per context.
    Doubling the candidates at most doubles the read-time checks (plus a constant)."""
    a, b = _checks(40), _checks(80)
    assert b <= 2.1 * a, (a, b)
