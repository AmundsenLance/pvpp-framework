"""Read-time value checks, generated from STAGE_FIELD_SCHEMA v1 (pvpp.schema). Nothing here is hand-written: every pattern,
type and failure rule comes from the schema JSON. The model also validates each registered stage's input against the whole
schema on entry (pvpp.stages); these read-time checks are the second line, for values read on routes the entry check cannot
see (records built inside a composite) and for diagnostics that run with the entry check off."""
from .schema import SCHEMA, model_field_table, checker, VOCAB

PIPELINE = tuple(SCHEMA["vocabularies"]["PipelineStage"]["values"])
HARNESSABLE = tuple(SCHEMA["vocabularies"]["HarnessableStage"]["values"])


class Spec:
    def __init__(self, name, check): self.name, self.check = name, check
    def __repr__(self): return self.name

AT_USE = Spec("checked at use by the owner's own integrity kind", lambda v: True)

def _spec(entry):
    if entry.get("checked_by") in ("OPERATOR", "OWNER_ENTRY"): return AT_USE
    c = checker(entry["type"])
    if entry.get("on_absent"):                  # owner absence kind: null and empty are that kind, checked at use
        return Spec(entry["type"] + " (null/empty: " + entry["on_absent"] + ")", lambda v: v is None or v in ("", {}, []) or c(v))
    return Spec(entry["type"], c)

FIELD_SPECS = {}
for _st, _fs in model_field_table().items():
    d = FIELD_SPECS.setdefault(_st, {})
    for _p, _e in _fs:
        d.setdefault(_p, (_spec(_e), _e.get("cite", "")))

_COMPILED = {s: [(p.split("."), spec, cite) for p, (spec, cite) in d.items()] for s, d in FIELD_SPECS.items()}
_CACHE = {}

def match(stage, path):
    """(spec, cite, pattern) of the schema field matching path segment by segment, or None."""
    k = (stage, path)
    if k in _CACHE: return _CACHE[k]
    ps = path.split("."); res = None
    for pat, spec, cite in _COMPILED[stage] if stage in _COMPILED else ():
        if len(pat) == len(ps) and all(a == "*" or a == b for a, b in zip(pat, ps)):
            res = (spec, cite, ".".join(pat)); break
    _CACHE[k] = res
    return res


def check(stage, path, value):
    """Raise CORRUPT INVALID_FIELD_VALUE if a present value violates its schema type."""
    m = match(stage, path)
    if m is None: return
    if not m[0].check(value):
        from .types import IntegrityFailure, InvalidSubtype
        raise IntegrityFailure(stage, InvalidSubtype.CORRUPT, "INVALID_FIELD_VALUE", field=path, value=repr(value)[:80],
                               expected=m[0].name)
