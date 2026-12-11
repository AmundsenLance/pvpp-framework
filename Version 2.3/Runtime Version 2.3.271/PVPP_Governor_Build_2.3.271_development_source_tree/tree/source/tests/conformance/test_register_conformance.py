"""Conformance evidence (Runtime and Execution Specification v0.5 §10): the packaged decision engine reproduces the Phase 3
reference results on the frozen A2 register, with the recorded test-case fixes. Owners are normative; this is supporting
evidence for the stages the reference model implements."""
import copy, json, os, sys
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
sys.path.insert(0, ROOT)
from conformance import runner
from conformance.register_fixes import FIXES

KNOWN_RESIDUE = {"T1-R-02", "T1-R-04", "T1-R-05", "T1-R-11",   # incomplete G.ub member coverage in the test cases
                 "T5-F-04",                                    # reporting format of a schema-detected missing framing field
                 "T5-A2-GG-04",                                # expectation superseded by owner batch 2 (G §8)
                 "T5-A2-RA1-14"}                               # expectation (SPEC_GAP) superseded by owner batch 2: Restoration
                                                               # Adequacy §7.2 QA-03, implemented in V2.3.222 (test below)


def test_register_results_match_the_reference_run():
    R = json.load(open(os.path.join(ROOT, "conformance", "test_register.json")))
    tests = [copy.deepcopy(t) for t in R["tests"]]
    for t in tests:
        if t["id"] in FIXES: FIXES[t["id"]][1](t)
    res = runner.run(tests)
    fails = {t["id"] for t, r in zip(tests, res) if r["result"] == "FAIL"}
    counts = {}
    for r in res: counts[r["result"]] = counts.get(r["result"], 0) + 1
    assert fails == KNOWN_RESIDUE, sorted(fails ^ KNOWN_RESIDUE)
    assert counts == {"PASS": 446, "FAIL": 7, "NOT_RUN": 16}, counts


def test_QA03_unresolved_baseline_is_matched_against_every_possible_class():
    """Restoration Adequacy §7.2 draft 4 (QA-03): the T5-A2-RA1-14 event has UNRESOLVED baseline reversibility and the profile
    declares only a REVERSIBLE entry. The event needs cover for REVERSIBLE, IRREVERSIBLE and TERMINAL; the missing entries fail
    item 1 (and item 4, possibly irreversible or terminal), so the candidate is not risk-tolerantly adequate: INADEQUATE."""
    R = json.load(open(os.path.join(ROOT, "conformance", "test_register.json")))
    (t,) = [copy.deepcopy(x) for x in R["tests"] if x["id"] == "T5-A2-RA1-14"]
    out = runner.STAGES[t["stage"]](t["input"])
    assert "__spec_gap__" not in out
    assert out["P"]["class"] == "INADEQUATE" and 1 in out["P"]["rt_failed_items"] and 4 in out["P"]["rt_failed_items"]
