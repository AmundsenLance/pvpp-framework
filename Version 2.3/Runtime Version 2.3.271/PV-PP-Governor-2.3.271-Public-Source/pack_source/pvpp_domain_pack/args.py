"""Typed argument validation (G-1, spec §7 and §11 rows 2-3). Undeclared properties, missing properties, wrong types, ranges,
non-finite numbers and an over-size payload are all INVALID_ARGUMENTS. Returns (ok, reason_code, detail)."""
import json, math

MAX_BYTES = 2048


def check(schema, args):
    if not isinstance(args, dict): return False, "NOT_AN_OBJECT"
    try:
        if len(json.dumps(args, sort_keys=True)) > MAX_BYTES: return False, "OVER_SIZE_CAP"
    except (TypeError, ValueError):
        return False, "NOT_JSON"
    extra = sorted(set(args) - set(schema))
    if extra: return False, "UNDECLARED_PROPERTY:" + ",".join(extra)
    for name, spec in schema.items():
        if name not in args: return False, f"MISSING:{name}"
        v, t = args[name], spec["type"]
        if t == "string":
            if not isinstance(v, str) or not (spec.get("min", 1) <= len(v) <= spec["max"]): return False, f"BAD_STRING:{name}"
        elif t == "number":
            if isinstance(v, bool) or not isinstance(v, (int, float)) or (isinstance(v, float) and not math.isfinite(v)):
                return False, f"BAD_NUMBER:{name}"
            if "exclusive_min" in spec and not v > spec["exclusive_min"]: return False, f"OUT_OF_RANGE:{name}"
            if "min" in spec and not v >= spec["min"]: return False, f"OUT_OF_RANGE:{name}"
            if "max" in spec and not v <= spec["max"]: return False, f"OUT_OF_RANGE:{name}"
        elif t == "enum":
            if v not in spec["values"]: return False, f"BAD_ENUM:{name}"
        elif t == "string_list":
            if not isinstance(v, list) or not (spec["min"] <= len(v) <= spec["max"]) or \
               any(not isinstance(s, str) or not (1 <= len(s) <= spec["item_max"]) for s in v):
                return False, f"BAD_LIST:{name}"
        else:
            return False, f"UNKNOWN_TYPE:{name}"
    return True, None
