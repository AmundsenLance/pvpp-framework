"""Lean test-case fixes (Lance's lean route, 27 Oct 2026). The frozen A2 register is not edited; each fix completes or
corrects one vector before a lean run, with a one-line reason. No new expectation is written here."""
FIXES = {}
def fix(tid, why):
    def deco(fn): FIXES[tid] = (why, fn); return fn
    return deco

@fix("T5-E-09", "Σ section never completed under A2 (composite unimplemented then): snapshot_id on Σ and candidates, tested = T(π) = G, domains_meta entry for food.")
def _(t):
    s = t["input"]["sigma"]; s["snapshot_id"] = "s1"
    for c in s["candidates"]: c["snapshot_id"] = "s1"; c["tested"] = ["food"]
    s["domains_meta"] = {"food": {}}

# A2-UNIT-ID: the fixture unit is "i". The Governance Binding vectors were never completed under A2 (stages unimplemented),
# so the deciding unit that an authority record must match is supplied here.
import json as _json, os as _os
_R = _json.load(open(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "test_register.json")))
for _t in _R["tests"]:
    if _t["stage"] in ("GB_B2_EPSILON", "GB_B2_ACTION"):
        FIXES[_t["id"]] = ("A2-UNIT-ID not applied to GB vectors: deciding unit 'i' supplied.", lambda t: t["input"].__setitem__("unit_id", "i"))
    if _t["stage"] == "GB_B2_EPSILON_PAIR":
        FIXES[_t["id"]] = ("A2-UNIT-ID not applied to GB vectors: deciding unit 'i' supplied.",
                           lambda t: [t["input"][s].__setitem__("unit_id", "i") for s in ("with", "without")])
    if _t["stage"] == "SEQUENCE":
        FIXES[_t["id"]] = ("A2-UNIT-ID not applied to GB vectors: deciding unit 'i' supplied.",
                           lambda t: [st["input"].__setitem__("unit_id", "i") for st in t["input"]["steps"] if st["stage"].startswith("GB_B2")])

# A2 completions never applied to the composite Governance Binding vectors (their stages did not exist at A2). Each uses an
# existing A2 completion rule: A2-VIA-SUBSTITUTE-NULL, A2-RISK-EVENT-NONE, A2-BREACH-STATE-ENTAILED (every timeline begins IN at 0), A2-SNAPSHOT,
# A2-TESTED-DOMAINS (T = G here: no policy-induced threats), A2-DOMAIN-RECORD, A2-UNIT-ID, A2-REVISION, A2-CANDIDATE-FACTS.
def _adequacy(a):
    for c in a.get("candidates", []):
        for b in c["branches"].values():
            for d in b["dtraj"].values(): d.setdefault("via_substitute", None); d.setdefault("risk_event_class", "NONE")
    a["domains_meta"] = {d: {"breached_at_snapshot": False} for d in a["eligible"]}

def _sigma(s):
    s["snapshot_id"] = "s1"
    for c in s["candidates"]: c["snapshot_id"] = "s1"; c["tested"] = list(s["G_members"])
    s["domains_meta"] = {d: {} for d in s["eligible"]}

_W = "A2 completions not applied to this composite (stage unimplemented at A2): "
FIXES["T3-GB-03a"] = (_W + "via_substitute null, domains_meta.", lambda t: _adequacy(t["input"]["adequacy"]))
FIXES["T3-GB-03b"] = FIXES["T3-GB-03a"]
FIXES["T3-CE-09a"] = (_W + "via_substitute null, domains_meta.", lambda t: [_adequacy(a) for a in t["input"]["adequacy_by_cycle"]])
FIXES["T3-GB-05"] = (_W + "unit_id 'i', h_revision 1.", lambda t: t["input"]["G"].update({"unit_id": "i", "h_revision": 1}))
FIXES["T3-A14"] = (_W + "Σ snapshot, tested, domains_meta.", lambda t: _sigma(t["input"]["sigma"]))
FIXES["T3-A15"] = FIXES["T3-A14"]
def _gb04(t):
    a = t["input"]["adequacy"]
    a["candidate_facts"] = {c: {"violates": None} for c in t["input"]["projection"]["raw"]}
    a["domains_meta"] = {d: {"breached_at_snapshot": False} for d in a["eligible"]}
FIXES["T3-GB-04"] = (_W + "candidate_facts (no violation), domains_meta.", _gb04)
