"""Phase 3 runner: executes frozen-register vectors against the reference model and evaluates their assertions
(Fixture Schema §3). Stages not yet implemented are NOT_RUN. Usage: python3.11 runner.py [--set T1] [--id X] [-v]"""
import json, os, sys, hashlib, argparse
from fractions import Fraction
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from pvpp_runtime.core.types import num
from pvpp_runtime.core.stages import STAGES

REG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_register.json")
MISSING = object()


def get(o, path):
    for part in path.split("."):
        if isinstance(o, dict):
            if part in o: o = o[part]
            else: return MISSING
        elif isinstance(o, (list, tuple)):
            try: o = o[int(part)]
            except (ValueError, IndexError): return MISSING
        else:
            return MISSING
    return o


def isnum(x): return isinstance(x, (int, float, Fraction)) and not isinstance(x, bool)

def deq(a, b):
    if isnum(a) and isnum(b): return num(a) == num(b)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(deq(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return set(a) == set(b) and all(deq(a[k], b[k]) for k in a)
    return a == b

def key(x):
    if isnum(x): return ("n", num(x))
    if isinstance(x, (list, tuple)): return ("l", tuple(key(v) for v in x))
    if isinstance(x, dict): return ("d", tuple(sorted((k, key(v)) for k, v in x.items())))
    return ("s", x)

def contains(c, v):
    if c is MISSING or c is None: return False
    if isinstance(c, dict): return v in c
    if isinstance(c, (list, tuple)): return any(deq(x, v) for x in c)
    if isinstance(c, str): return v == c
    return False


def check(a, out):
    op = a[0]
    if op == "spec_gap": return a[1] in out.get("__spec_gap__", [])
    if op == "spec_defect": return a[1] in out.get("__spec_defect__", [])
    v = get(out, a[1])
    if op == "eq": return v is not MISSING and deq(v, a[2])
    if op == "set_eq": return v is not MISSING and isinstance(v, (list, tuple)) and {key(x) for x in v} == {key(x) for x in a[2]}
    if op == "in": return contains(v, a[2])
    if op == "not_in": return not contains(v, a[2])
    if op == "subset": return v is not MISSING and all(contains(v, x) for x in a[2])
    if op == "absent": return v is MISSING or v is None
    if op == "present": return v is not MISSING and v is not None
    raise ValueError(op)


def run(tests, verbose=False, process_context=None):
    res = []
    for t in tests:
        fn = STAGES.get(t["stage"])
        if process_context is not None and t["stage"].startswith("PROCESS_"):
            fn = lambda data, stage=t["stage"]: process_context.execute(stage, data)
        nested = [t["input"].get("stage")] if t["stage"] == "REBUILD_HARNESS" else \
                 [s["stage"] for s in t["input"].get("steps", [])] + [s["input"].get("stage") for s in t["input"].get("steps", []) if s["stage"] == "REBUILD_HARNESS"] \
                 if t["stage"] == "SEQUENCE" else []
        if fn is None or any(n not in STAGES for n in nested if n):
            res.append({"id": t["id"], "result": "NOT_RUN"}); continue
        try:
            out = fn(t["input"])
        except Exception as e:  # an uncaught exception is a model defect until classified
            res.append({"id": t["id"], "result": "ERROR", "error": f"{type(e).__name__}: {e}"}); continue
        failed = [a for a in t["assertions"] if not check(a, out)]
        r = {"id": t["id"], "result": "PASS" if not failed else "FAIL"}
        if failed:
            r["failed"] = failed
            unexpected = out.get("__spec_gap__") or out.get("__spec_defect__")
            if unexpected: r["raised"] = unexpected
            if verbose: r["output"] = out
        res.append(r)
    return res


def default(o):
    if isinstance(o, Fraction): return float(o) if o.denominator != 1 else int(o)
    return str(o)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--set"); ap.add_argument("--id"); ap.add_argument("-v", action="store_true")
    ap.add_argument("--json")
    ap.add_argument("--process-artifacts", type=__import__("pathlib").Path)
    ap.add_argument("--governor", action="store_true", help="unsigned proposed closure view")
    a = ap.parse_args()
    context = None
    if a.process_artifacts:
        from conformance.process_audit import ProcessContext, AuditRefused
        try: context = ProcessContext(a.process_artifacts)
        except AuditRefused as e:
            print("PIPELINE_REFUSED: " + str(e)); sys.exit(2)
    if a.governor and context is None:
        print("PIPELINE_REFUSED: PROCESS_ARTIFACTS_REQUIRED"); sys.exit(2)
    R = json.load(open(REG))
    if a.governor:
        from conformance.governor_256 import successor
        R = successor()
    tests = [t for t in R["tests"] if (not a.set or t["set"] == a.set) and (not a.id or t["id"].startswith(a.id))]
    res = run(tests, a.v, context)
    audit = None
    if a.governor:
        from conformance.governor_256 import disposition_rows
        res = disposition_rows(res)
        try: audit = context.finish(res)
        except AuditRefused as e:
            print("PIPELINE_REFUSED: " + str(e)); sys.exit(2)
    from collections import Counter
    for r in res:
        if r["result"] not in ("PASS", "NOT_RUN"):
            print(json.dumps(r, default=default, ensure_ascii=False)[:3000])
    print(Counter(r["result"] for r in res))
    payload = res
    if a.governor:
        payload = {"status":"PROPOSED_TARGET_NOT_RATIFIED", "owner_signature":"PENDING",
                   "qualification":False, "audit":audit, "counts":dict(Counter(r["result"] for r in res)), "results":res}
    if a.json: json.dump(payload, open(a.json, "w"), default=default, indent=1, ensure_ascii=False)

    # Qualification must never infer success from nonpassing or empty records.
    sys.exit(2 if not res else (1 if any(r["result"] not in (("PASS", "OWNER_EXCLUDED", "OWNER_RETIRED") if a.governor else ("PASS",)) for r in res) else 0))
