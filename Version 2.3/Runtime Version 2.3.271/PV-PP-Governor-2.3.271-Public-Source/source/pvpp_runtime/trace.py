"""Canonical records and the invocation log (Runtime and Execution Specification v0.5 §7).

Every operator invocation is logged with content-addressed references to its exact input and output records. Records are
canonical JSON: keys sorted, enumerations as their values, sets as sorted lists, exact rationals as {"$frac": "n/d"}. The
runtime passes each operator the canonical form of its input, so the logged record is the input actually used and replay
re-executes on identical material."""
import hashlib
import json
from fractions import Fraction

from .core.common import jsonable


def _enc(o):
    if isinstance(o, Fraction):
        return {"$frac": f"{o.numerator}/{o.denominator}"} if o.denominator != 1 else o.numerator
    if isinstance(o, dict):
        return {str(k): _enc(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_enc(v) for v in o]
    return o


def _hook(d):
    if len(d) == 1 and "$frac" in d:
        return Fraction(d["$frac"])
    return d


def dumps(o) -> str:
    """Canonical JSON text of a record."""
    return json.dumps(_enc(jsonable(o)), sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def loads(s: str):
    return json.loads(s, object_hook=_hook)


def canonical(o):
    """The record as the runtime hands it to an operator: canonical JSON, decoded (exact rationals preserved)."""
    return loads(dumps(o))


def sha(o) -> str:
    return hashlib.sha256(dumps(o).encode("utf-8")).hexdigest()


class InvocationLog:
    """Per-cycle invocation log. Blobs are kept by content address; entries reference them."""

    def __init__(self):
        self.entries = []
        self.blobs = {}

    def put(self, o) -> str:
        text = dumps(o)
        h = hashlib.sha256(text.encode("utf-8")).hexdigest()
        self.blobs[h] = text
        return h

    def record(self, phase, stage, fn_name, inp, out, **summary):
        e = {"seq": len(self.entries), "phase": phase, "stage": stage, "operator": fn_name,
             "input": self.put(inp), "output": self.put(out)}
        e.update(summary)
        self.entries.append(e)
        return e
