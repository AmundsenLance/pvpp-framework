"""Deterministic arithmetic/boolean expressions over typed arguments, E1 constants and E2 state keys (G-2, spec §7).

An expression is JSON: {"const": v} | {"arg": name} | {"state": key} | {"op": name, "a": expr[, "b": expr][, "suffix": str]}.
Evaluation is three-valued over state: a missing or null state key makes the value UNKNOWN (None), which propagates, so a
constraint whose input is unknown can be treated as violated (spec §11 rows 8-9). No randomness, no clock, no I/O, no calls."""
from fractions import Fraction

ARITH = {"add", "sub", "mul", "neg", "min", "max", "len", "count_not_suffix", "b2n"}
CMP = {"le", "ge", "lt", "gt", "eq", "ne"}
BOOL = {"and", "or", "not"}
OPS = ARITH | CMP | BOOL
MAX_DEPTH = 8


class ExprError(ValueError):
    pass


def walk(e, depth=0):
    """Yield every node; raise ExprError for any construct outside the grammar (this is the G-2 structural test)."""
    if depth > MAX_DEPTH: raise ExprError("expression too deep")
    if not isinstance(e, dict): raise ExprError("expression node must be an object")
    keys = set(e)
    if keys == {"const"}:
        if not isinstance(e["const"], (int, float, str, bool)): raise ExprError("bad const")
        yield e; return
    if keys == {"arg"} or keys == {"state"}:
        if not isinstance(next(iter(e.values())), str): raise ExprError("bad reference")
        yield e; return
    if "op" in e:
        op = e["op"]
        if op not in OPS: raise ExprError(f"operator {op!r} is not allowed")
        binary = {"add", "sub", "mul", "min", "max", "and", "or"} | CMP
        allowed = {"op", "a"} | ({"b"} if op in binary else set()) | ({"suffix"} if op == "count_not_suffix" else set())
        if not keys <= allowed or "a" not in keys: raise ExprError(f"malformed {op}")
        if op in binary and "b" not in keys: raise ExprError(f"{op} needs b")
        if op == "count_not_suffix" and not isinstance(e.get("suffix"), str): raise ExprError("count_not_suffix needs a suffix")
        yield e
        for k in ("a", "b"):
            if k in e: yield from walk(e[k], depth + 1)
        return
    raise ExprError("unknown expression node")


def refs(e):
    out = {"arg": set(), "state": set()}
    for n in walk(e):
        for k in ("arg", "state"):
            if k in n: out[k].add(n[k])
    return out


def _num(x):
    return isinstance(x, (int, float, Fraction)) and not isinstance(x, bool)


def evaluate(e, args, state):
    """Value of e, or None when a state input is unknown. A referenced argument that is absent is a pack defect (ExprError)."""
    if "const" in e: return e["const"]
    if "arg" in e:
        if e["arg"] not in args: raise ExprError(f"argument {e['arg']!r} absent")
        return args[e["arg"]]
    if "state" in e:
        v = state.get(e["state"]) if isinstance(state, dict) else None
        return v
    op = e["op"]
    a = evaluate(e["a"], args, state)
    if op == "neg": return None if a is None else -a
    if op == "b2n": return None if a is None else int(bool(a))
    if op == "not": return None if a is None else (not a)
    if op == "len": return None if a is None else len(a)
    if op == "count_not_suffix": return None if a is None else sum(1 for s in a if not str(s).endswith(e["suffix"]))
    b = evaluate(e["b"], args, state)
    if op == "and":                                   # three-valued
        if a is False or b is False: return False
        return None if a is None or b is None else True
    if op == "or":
        if a is True or b is True: return True
        return None if a is None or b is None else False
    if a is None or b is None: return None
    if op in ARITH:
        if not (_num(a) and _num(b)): raise ExprError(f"{op} needs numbers")
        return {"add": a + b, "sub": a - b, "mul": a * b, "min": min(a, b), "max": max(a, b)}[op]
    return {"le": a <= b, "ge": a >= b, "lt": a < b, "gt": a > b, "eq": a == b, "ne": a != b}[op]
