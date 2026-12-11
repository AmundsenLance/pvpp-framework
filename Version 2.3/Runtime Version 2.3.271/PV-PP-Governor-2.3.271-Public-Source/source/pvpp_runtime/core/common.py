"""Shared helpers for stage wrappers: output conversion, integrity records, pair comparison."""
from fractions import Fraction
from .types import IntegrityFailure, SpecGap, SpecDefect, S, num


def jsonable(o):
    """Convert model values to the JSON-like output form the assertions read (Fractions kept exact)."""
    if isinstance(o, S): return o.value
    if isinstance(o, dict): return {str(k.value if isinstance(k, S) else k): jsonable(v) for k, v in dict.items(o)}
    if isinstance(o, (list, tuple)): return [jsonable(v) for v in o]
    if isinstance(o, (set, frozenset)): return sorted(jsonable(v) for v in o)
    return o


def integrity_record(e: IntegrityFailure) -> dict:
    d = {"stage": e.stage, "subtype": e.subtype.value if e.subtype else None, "kind": e.kind}
    for k, v in e.data.items():
        d[k] = v
    return d


def req(rec, field, stage):
    """A required evidence or qualification field, checked by the operator that consumes it (P3E2-11): absent is
    MISSING_REQUIRED_INPUT attributed to that operator, never a favourable default."""
    if not isinstance(rec, dict) or field not in rec or dict.__getitem__(rec, field) is None:
        from .types import InvalidSubtype
        p = getattr(rec, "_path", "")
        raise IntegrityFailure(stage, InvalidSubtype.MISSING_REQUIRED_INPUT, "MISSING_REQUIRED_INPUT", field=f"{p}.{field}" if p else field)
    v = dict.__getitem__(rec, field)
    if isinstance(rec, StrictRecord): rec._typed(field, v)
    return v


# ------------------------------------------------------------------ strict input records (P3E3-04 to -10)
_MISSING = object()


def seg_match(pat, path):
    """Segment-wise pattern match: '*' is exactly one key; '[]' list markers are literal (P3E5: fnmatch '*' spanned
    segments, so a pattern such as raw.*.*.breach_reversibility.* also matched deeper paths)."""
    a, b = pat.split("."), path.split(".")
    return len(a) == len(b) and all(x == "*" or x == y for x, y in zip(a, b))
OWNER_OPTIONAL = {}          # stage -> {path pattern: owner basis}; filled by pvpp.input_policy
AUDIT = None                 # diagnostic only: a list collects every absent read instead of raising


class StrictRecord(dict):
    """An operator's input record. Reading an absent field is MISSING_REQUIRED_INPUT attributed to the consuming
    operator, unless the field is OWNER_OPTIONAL for that operator (an owner states what absence means), in which case
    the caller's default is returned. No operator input ever receives a silent default."""
    __slots__ = ("_stage", "_path")

    def _absent(self, key, default):
        path = f"{self._path}.{key}" if self._path else str(key)
        for pat in OWNER_OPTIONAL.get(self._stage, {}):
            if seg_match(pat, path):
                return default if default is not _MISSING else None
        if AUDIT is not None:
            AUDIT.append((self._stage, path, repr(default) if default is not _MISSING else "<[]>"))
            return default if default is not _MISSING else None
        from .types import InvalidSubtype
        raise IntegrityFailure(self._stage, InvalidSubtype.MISSING_REQUIRED_INPUT, "MISSING_REQUIRED_INPUT", field=path)

    def _typed(self, key, v):
        """Owner vocabulary check of a present value at the moment it is read (pvpp.input_types)."""
        from .input_types import check
        check(self._stage, f"{self._path}.{key}" if self._path else str(key), _plain(v))

    def __getitem__(self, key):
        if dict.__contains__(self, key):
            v = dict.__getitem__(self, key); self._typed(key, v); return v
        return self._absent(key, _MISSING)

    def get(self, key, default=_MISSING):
        if dict.__contains__(self, key):
            v = dict.__getitem__(self, key); self._typed(key, v); return v
        return self._absent(key, default)

    def items(self):
        for k, v in dict.items(self): self._typed(k, v)
        return dict.items(self)

    def values(self):
        for k, v in dict.items(self): self._typed(k, v)
        return dict.values(self)


def _plain(o):
    if isinstance(o, dict): return {k: _plain(v) for k, v in dict.items(o)}
    if isinstance(o, (list, tuple)): return [_plain(v) for v in o]
    return o


def _wrap(o, stage, path):
    if isinstance(o, dict):
        r = StrictRecord((k, _wrap(v, stage, f"{path}.{k}" if path else str(k))) for k, v in o.items())
        r._stage, r._path = stage, path
        return r
    if isinstance(o, list): return [_wrap(v, stage, f"{path}[]") for v in o]
    return o


def strict(inp, stage):
    """Wrap an operator's input (re-wrapping drops any earlier operator's attribution)."""
    return _wrap(_plain(inp), stage, "")


def req_n(rec, field, stage):
    """A required field whose explicit value may be null (absence is still MISSING_REQUIRED_INPUT)."""
    if not isinstance(rec, dict) or field not in rec:
        from .types import InvalidSubtype
        raise IntegrityFailure(stage, InvalidSubtype.MISSING_REQUIRED_INPUT, "MISSING_REQUIRED_INPUT", field=field)
    v = dict.__getitem__(rec, field)
    if isinstance(rec, StrictRecord): rec._typed(field, v)
    return v


def run_guarded(fn, inp):
    """Run a stage; convert an integrity failure into {'integrity': …, 'rebuild_requested': True} and findings
    into {'__spec_gap__'| '__spec_defect__': [topic]}."""
    try:
        return fn(inp)
    except IntegrityFailure as e:
        extra = e.data.get("extra_output") or {}
        rec = integrity_record(e); rec.pop("extra_output", None)
        return {**extra, "integrity": rec, "rebuild_requested": True}
    except SpecGap as e:
        return {"__spec_gap__": [e.topic], "detail": e.detail}
    except SpecDefect as e:
        return {"__spec_defect__": [e.topic], "detail": e.detail}


ECHO_FIELDS = {"raw_memory_read", "current_cycle_results_read", "downstream_read", "grant_consulted"}

def strip_echo(o):
    if isinstance(o, dict): return {k: strip_echo(v) for k, v in dict.items(o) if k not in ECHO_FIELDS}
    if isinstance(o, list): return [strip_echo(v) for v in o]
    return o


def pair(fn, name, unit=None):
    """X_PAIR: run fn on input.with and input.without; identical_records compares all fields except echoes. The pair's own
    fields are strict; a missing one is an integrity output attributed to the unit (the schema's section consumer), never an exception. Each side
    is validated against the unit's schema on entry, inside its own guard, so a malformed side is that side's output."""
    def side(x):
        if unit is not None:
            from .stages import validated
            validated(unit, x)
        return fn(x)
    def run(inp):
        for k in ("with", "without"):                    # a missing outer field is the unit's missing input (STAGE_FIELD_SCHEMA
            if isinstance(inp, dict) and k not in inp:   # v1.3: composite-level findings go to the section's consumer)
                from .types import InvalidSubtype
                raise IntegrityFailure(unit or name, InvalidSubtype.MISSING_REQUIRED_INPUT, "MISSING_REQUIRED_INPUT", field=k)
        inp = strict(inp, name)
        a, b = run_guarded(side, inp["with"]), run_guarded(side, inp["without"])
        return {"with": a, "without": b, "identical_records": strip_echo(a) == strip_echo(b)}
    return lambda inp: run_guarded(run, inp)


def lt(a, b):
    """a < b on exact rationals."""
    return num(a) < num(b)
