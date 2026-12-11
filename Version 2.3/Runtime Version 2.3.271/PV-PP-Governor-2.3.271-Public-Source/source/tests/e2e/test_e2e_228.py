"""V2.3.228 regressions for RD-227-01 (performance, found in ChatGPT's 227 review and measured by the developer): Σ compares
every pair of candidates, and each comparison read the same candidate records again through the strict input record, which
converts and type-checks the whole sub-tree read. With 500 tied adequate candidates Σ took 22 s (227, developer's
environment), about 93% of it in those reads. The fix reads each record field once per comparison context, at the point 227
first read it, so every value, error kind and error precedence is unchanged. Written before the 228 code.

The golden hashes and error results below were produced by V2.3.227 (source 162c4631…5210); the fix must reproduce them.
Basis: Σ v1.16 §§4–8. Nothing in the comparison rules changes; the number of comparisons is the owner's algorithm."""
import copy, hashlib, os, sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "core"))
from test_p3e1_fixes import sin, scand                     # the Σ fixtures used throughout the core tests
from pvpp_runtime.core import sigma as S
from pvpp_runtime.core.common import StrictRecord, run_guarded
from pvpp_runtime.trace import dumps


def _h(o):
    return hashlib.sha256(dumps(o).encode()).hexdigest()


def _tied(n):
    return sin([scand(f"P{i:03d}", {"food": ["CENSORED"]}, i, cls="ROBUSTLY_ADEQUATE") for i in range(n)], ["food"])


def _cases():
    yield "tied_30", _tied(30)
    yield "graded_30", sin([scand(f"P{i:03d}", {"food": ["EXACT", 5 + i % 7], "water": ["CENSORED"] if i % 2 else ["EXACT", 9]}, i,
                                  cls="ROBUSTLY_ADEQUATE") for i in range(30)], ["food", "water"])
    yield "multibranch_20", sin([scand(f"P{i:03d}", {"food": ["EXACT", 3 + i % 5]}, i, cls="ROBUSTLY_ADEQUATE", nbranch=2)
                                 for i in range(20)], ["food"])
    c = [scand(f"P{i:03d}", {"food": ["CENSORED"]}, i, cls="ROBUSTLY_ADEQUATE", reach=("base",) + (("x",) if i % 3 == 0 else ()))
         for i in range(24)]
    for i, k in enumerate(c):
        for b in k["branches"].values(): b["cap"] = {"m": i % 4}
        k["CS"] = ["o1"] if i % 2 else []; k["US"] = ["o1"]                  # CS ⊆ US (invariant SG-8)
    yield "d1_24", sin(c, ["food"])
    yield "fallback_24", sin([scand(f"P{i:03d}", {"food": ["EXACT", 2 + i % 6]}, i, cls="INADEQUATE") for i in range(24)], ["food"])


GOLDEN_227 = {                                             # canonical-output SHA-256 under V2.3.227; outcome, deciding, selected
    "tied_30": ("f8197bf9b222004fe85c691c1c46dbde7a5c8592d27d5309265e6507b47cd103", "SELECTED", "RESIDUAL", "P000"),
    "graded_30": ("83b8de3231c17e607d2b9ba6266b74284c011fe435b3462980a1000ef20db042", "SELECTED", "RESIDUAL", "P013"),
    "multibranch_20": ("cec00fe6931694c1a862df7a3ec58620315a9aceb082f34f5226d27d89bdc4a3", "SELECTED", "RESIDUAL", "P004"),
    "d1_24": ("48a96d007c726b4f010e0cefca034aacf19cafdb46da8ee49d21bd21eceaae0c", "SELECTED", "RESIDUAL", "P003"),
    "fallback_24": ("1da96b79fbfb03a5968784c725222fcc721dc25db087b581bcff462f96ef7687", "SELECTED", "FB_STEP_7", "P005"),
}


# ------------------------------------------------------------------ value: Σ's output is unchanged
@pytest.mark.parametrize("name", sorted(GOLDEN_227))
def test_sigma_output_equals_227(name):
    x = dict(_cases())[name]
    out = run_guarded(S.sigma, copy.deepcopy(x))
    h, outcome, deciding, selected = GOLDEN_227[name]
    assert (out.get("outcome"), out.get("deciding"), out.get("selected")) == (outcome, deciding, selected)
    assert _h(out) == h


# ------------------------------------------------------------------ behaviour on malformed input is unchanged
def _err(out):
    return out["integrity"]["kind"], out["integrity"].get("field")


def test_first_read_error_is_reported_first():
    """Two faults: P3's branch T and P7's branch cap. 227 reports the one read first (T, in Stage 1); so does 228."""
    x = _tied(10)
    x["candidates"][3]["branches"]["b0"]["T"]["food"] = {"bad": 1}; x["candidates"][7]["branches"]["b0"]["cap"] = 5
    assert _err(run_guarded(S.sigma, x)) == ("INVALID_FIELD_VALUE", "candidates[].branches.b0.T")


def test_later_read_errors_unchanged():
    x = _tied(10); x["candidates"][7]["branches"]["b0"]["cap"] = 5
    assert _err(run_guarded(S.sigma, x)) == ("INVALID_FIELD_VALUE", "candidates[].branches.b0.cap")
    y = _tied(10); y["candidates"][5]["CS"] = 3
    assert _err(run_guarded(S.sigma, y)) == ("INVALID_FIELD_VALUE", "candidates[].CS")


# ------------------------------------------------------------------ cost: each record read once per context, not per pair
def _checks(n):
    real, calls = StrictRecord._typed, [0]

    def typed(self, k, v):
        calls[0] += 1; return real(self, k, v)

    StrictRecord._typed = typed
    try:
        S.sigma(_tied(n))
    finally:
        StrictRecord._typed = real
    return calls[0]


def test_read_time_checks_grow_linearly_with_the_candidates():
    """Counts work, not time. Doubling the candidates at most doubles Σ's read-time checks (plus a constant).
    V2.3.227: 12,369 / 48,729 / 193,449 at n = 20 / 40 / 80 (about ×4 per doubling)."""
    a, b = _checks(40), _checks(80)
    assert b <= 2.1 * a, (a, b)


def test_the_number_of_comparisons_is_unchanged():
    """The comparisons are the owner's algorithm (Σ §§4–5): 2n(n−1) dominance checks for Stages 1–2 with tied candidates."""
    real, calls = S.Ctx.dom_T, [0]

    def dom(self, *a, **k):
        calls[0] += 1; return real(self, *a, **k)

    S.Ctx.dom_T = dom
    try:
        S.sigma(_tied(30))
    finally:
        S.Ctx.dom_T = real
    assert calls[0] == 2 * 30 * 29
