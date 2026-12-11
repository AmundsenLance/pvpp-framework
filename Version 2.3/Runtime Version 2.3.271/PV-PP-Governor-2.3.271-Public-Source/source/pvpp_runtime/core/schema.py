"""STAGE_FIELD_SCHEMA v1 engine: loads phase3/schema/STAGE_FIELD_SCHEMA_v1.json and provides
(1) validate(stage, input): the fixture validator, eager and deterministic, returning findings in the schema's precedence order;
(2) the generated read-time value checks and owner-optional registry the model uses (pvpp.input_types, pvpp.input_policy).
The JSON is the single source; nothing here adds a rule of its own."""
import json, os, re
from fractions import Fraction

SCHEMA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "STAGE_FIELD_SCHEMA_v1_5.json")
SCHEMA = json.load(open(SCHEMA_PATH))
VOCAB = {k: set(v["values"]) for k, v in SCHEMA["vocabularies"].items()}
EAGER = True          # the model validates every registered stage's input on entry; diagnostics that emulate pre-A2 defaults turn it off

_NUMSTR = re.compile(r"^-?\d+(\.\d+)?(/[1-9]\d*)?$")


def as_num(v):
    if isinstance(v, bool) or v is None: return None
    try:
        if isinstance(v, (int, float, Fraction)): return Fraction(str(v)) if isinstance(v, float) else Fraction(v)
        if isinstance(v, str) and _NUMSTR.match(v): return Fraction(v)
    except (ValueError, OverflowError, ZeroDivisionError):
        return None  # malformed/nonfinite numbers fail the schema, never escape as raw exceptions
    return None


# ------------------------------------------------------------------ type grammar
def _split(s, sep):
    out, depth, cur = [], 0, ""
    for ch in s:
        if ch in "<[({": depth += 1
        if ch in ">])}": depth -= 1
        if ch == sep and depth == 0: out.append(cur); cur = ""
        else: cur += ch
    out.append(cur)
    return out

def _range(r):
    if r == "": return lambda x: True
    if r == ">0": return lambda x: x > 0
    if r == ">=0": return lambda x: x >= 0
    if r == ">=1": return lambda x: x >= 1
    if r == ">=2": return lambda x: x >= 2
    m = re.match(r"^([\[(])(-?[\d.]+|-inf),(-?[\d.]+|inf)([\])])$", r)
    if not m: raise ValueError(f"bad range {r}")
    lo, hi = m.group(2), m.group(3)
    lo = None if lo == "-inf" else Fraction(lo); hi = None if hi == "inf" else Fraction(hi)
    lc, hc = m.group(1) == "[", m.group(4) == "]"
    return lambda x: (lo is None or (x >= lo if lc else x > lo)) and (hi is None or (x <= hi if hc else x < hi))

_TCACHE = {}
def checker(t):
    """Compile a type expression into a predicate on a JSON value."""
    if t in _TCACHE: return _TCACHE[t]
    alts = [a.strip() for a in _split(t, "|")]
    if len(alts) > 1:
        fs = [checker(a) for a in alts]; f = lambda v: any(g(v) for g in fs)
    else:
        a = alts[0]
        if a == "any": f = lambda v: True
        elif a == "null": f = lambda v: v is None
        elif a == "bool": f = lambda v: isinstance(v, bool)
        elif a.startswith("int"):
            rg = _range(a[3:]); f = lambda v: isinstance(v, int) and not isinstance(v, bool) and rg(v)
        elif a.startswith("num"):
            rg = _range(a[3:]); f = lambda v: as_num(v) is not None and rg(as_num(v))
        elif a == "id": f = lambda v: isinstance(v, str) and v != ""
        elif a == "text": f = lambda v: isinstance(v, str)
        elif a.startswith("const:"): c = a[6:]; f = lambda v: v == c
        elif a.startswith("enum:"):
            vs = VOCAB[a[5:]]; f = lambda v: isinstance(v, str) and v in vs
        elif a in ("record", "record?"): f = lambda v: isinstance(v, dict)
        elif a.startswith("list+<") or a.startswith("list<"):
            inner = checker(a[a.index("<") + 1:-1]); ne = a.startswith("list+")
            f = lambda v: isinstance(v, list) and (len(v) > 0 or not ne) and all(inner(x) for x in v)
        elif a.startswith("map<"):
            inner = checker(a[4:-1]); f = lambda v: isinstance(v, dict) and all(isinstance(k, str) and k and inner(x) for k, x in v.items())
        elif a.startswith("map{"):                     # map{VOCAB}<T>: keys from a closed vocabulary
            kv = VOCAB[a[4:a.index("}")]]; inner = checker(a[a.index("}") + 2:-1])
            f = lambda v: isinstance(v, dict) and all(k in kv and inner(x) for k, x in v.items())
        elif a.startswith("tuple["):
            parts = [checker(p.strip()) for p in _split(a[6:-1], ",")]
            f = lambda v: isinstance(v, list) and len(v) == len(parts) and all(p(x) for p, x in zip(parts, v))
        else: raise ValueError(f"unknown type {a}")
    _TCACHE[t] = f
    return f


def is_record_type(t): return any(a.strip() in ("record", "record?") for a in _split(t, "|"))
def is_map_of_records(t): return any(a.strip() in ("map<record>", "map<record|null>") or (a.strip().startswith("map{") and a.strip().endswith("<record>")) for a in _split(t, "|"))


# ------------------------------------------------------------------ field index
def _fields_of(stage):
    s = SCHEMA["stages"][stage]
    return list(s.get("fields", []))

def section_fields(stage_key, sec):
    """The field list a composite section is validated against, and its chain-supplied (waived) paths."""
    if "fields" in sec: return list(sec["fields"]), set()
    if "extended_fields" in sec: return list(sec["extended_fields"]), set()
    fs = _fields_of(sec["stage"])
    if "subtree" in sec:
        p = sec["subtree"] + "."
        fs = [dict(f, path=f["path"][len(p):]) for f in fs if f["path"].startswith(p)]
    chain = set()
    for c in sec.get("chain", []):
        chain.add(c.split(".<")[0] if ".<" in c else c)
    return fs, chain


def _segs(p): return p.split(".")
def seg_match(pat, path):
    a, b = _segs(pat), _segs(path)
    return len(a) == len(b) and all(x == "*" or x == y for x, y in zip(a, b))


# ------------------------------------------------------------------ instance expansion
def _expand(node, segs, path="", anc=(), binds=()):
    """Yield (concrete_parent_path, parent_dict, key, ancestors, binds) for every place the last segment applies, where every
    ancestor exists as a dict (or list for '[]' segments). ancestors: the enclosing records above parent_dict (root first;
    lists are not counted). binds: the keys each '*' matched, in order."""
    if not segs: return
    seg, rest = segs[0], segs[1:]
    lst = seg.endswith("[]"); key = seg[:-2] if lst else seg
    if not isinstance(node, dict): return
    keys = list(node.keys()) if key == "*" else [key]
    for k in keys:
        here = f"{path}.{k}" if path else k
        b2 = binds + ((k,) if key == "*" else ())
        if not rest and not lst:
            yield path, node, k, anc, b2
            continue
        if k not in node:
            if not rest and lst: yield path, node, k, anc, b2
            continue
        v = node[k]
        if lst:
            if not isinstance(v, list): continue
            for el in v:
                yield from _expand(el, rest, f"{here}[]", anc + (node,), b2)
        else:
            yield from _expand(v, rest, here, anc + (node,), b2)


def _get(root, rec, path, anc=(), binds=()):
    """Resolve a condition path: '/a.b' from the stage root; '^N.a.b' from the N-th enclosing record above the field's
    record; otherwise relative to the field's enclosing record. '$k' is the key the k-th '*' of the field's path matched."""
    for i, b in enumerate(binds, 1): path = path.replace(f"${i}", str(b))
    if path.startswith("/"): base, p = root, path[1:]
    elif path.startswith("^"):
        n, _, p = path[1:].partition(".")
        n = int(n)
        if n > len(anc): return _ABSENT
        base = anc[-n]
    else: base, p = rec, path
    cur = base
    for k in p.split("."):
        if not isinstance(cur, dict) or k not in cur: return _ABSENT
        cur = cur[k]
    return cur
_ABSENT = object()

def cond(c, root, rec, anc=(), binds=()):
    if "all" in c: return all(cond(x, root, rec, anc, binds) for x in c["all"])
    if "any" in c: return any(cond(x, root, rec, anc, binds) for x in c["any"])
    v = _get(root, rec, c["path"], anc, binds); op = c["op"]
    if op == "eq": return v is not _ABSENT and v == c["value"]
    if op == "ne": return v is not _ABSENT and v != c["value"]
    if op == "notnull": return v is not _ABSENT and v is not None
    if op == "isnull": return v is not _ABSENT and v is None
    if op == "nonempty": return v is not _ABSENT and v not in (None, "", {}, [])
    if op == "contains": return isinstance(v, list) and c["value"] in v
    if op == "any_basis": return isinstance(v, dict) and any(isinstance(b, list) and c["value"] in b for b in v.values())
    raise ValueError(op)


def _empty(v): return v is None or v == "" or v == {} or v == []


# ------------------------------------------------------------------ validation
class Finding(dict):
    pass

def _f(stage, kind_key, field, **kw):
    fl = SCHEMA["failures"][kind_key] if kind_key in SCHEMA["failures"] else {"subtype": "CORRUPT", "kind": kind_key}
    return Finding(stage=stage, subtype=fl["subtype"], kind=fl["kind"], field=field, **kw)


def validate_fields(stage, fields, inp, waived=frozenset(), prefix=""):
    """Field checks in schema order: absence (per requiredness), then type and vocabulary. Returns findings."""
    out = []
    for f in fields:
        segs = _segs(f["path"])
        if f["path"] in waived or any(f["path"].startswith(w + ".") for w in waived): continue
        for ppath, parent, key, anc, binds in _expand(inp, segs):
            field = f"{ppath}.{key}" if ppath else key
            if key == "*": continue
            if key not in parent:
                req = f["req"]
                need = req == "ALWAYS" or (req == "WHEN" and cond(f["when"], inp, parent, anc, binds))
                if need: out.append(_f(stage, f.get("on_absent", "MISSING"), prefix + field))
                continue
            v = parent[key]
            if f.get("checked_by") in ("OPERATOR", "OWNER_ENTRY"):
                if f.get("on_absent") and _empty(v) and f.get("checked_by") != "OWNER_ENTRY":
                    out.append(_f(stage, f["on_absent"], prefix + field))
                continue
            if f.get("on_absent") and _empty(v):
                out.append(_f(stage, f["on_absent"], prefix + field)); continue
            if not checker(f["type"])(v):
                out.append(_f(stage, "INVALID", prefix + field, value=repr(v)[:80], expected=f["type"]))
        # '*' terminal: type-check every existing key
        if segs[-1] == "*":
            for ppath, parent, key, _a, _b in _expand(inp, segs[:-1]):
                node = parent.get(key) if isinstance(parent, dict) else None
                if not isinstance(node, dict): continue
                for k, v in node.items():
                    if f.get("checked_by"): continue
                    if not checker(f["type"])(v):
                        fp = f"{ppath}.{key}.{k}" if ppath else f"{key}.{k}"
                        out.append(_f(stage, "INVALID", prefix + fp, value=repr(v)[:80], expected=f["type"]))
    return out


def declared_children(fields):
    """record pattern -> set of declared child keys ('*' for a map), over every prefix of every declared path."""
    kids = {}
    for f in fields:
        segs = _segs(f["path"])
        for i in range(len(segs)):
            parent = ".".join(segs[:i]); child = segs[i]
            kids.setdefault(parent, set()).add("*" if child == "*" else child[:-2] if child.endswith("[]") else child)
    return kids


def extra_fields(stage, fields, inp, prefix=""):
    """Records may carry only declared keys (and '_note'); map keys are free; a field typed 'any' is not descended."""
    kids = declared_children(fields)
    types = {f["path"]: f["type"] for f in fields}
    pats = set(kids) | set(types)
    out = []
    def walk(node, pat, path):
        if not isinstance(node, dict): return
        t = types.get(pat)
        if t is not None and (t.strip() == "any" or (not is_record_type(t) and not is_map_of_records(t) and pat not in kids)): return
        declared = kids.get(pat, set())
        if "*" in declared:
            for k, v in node.items():
                walk(v, f"{pat}.*" if pat else "*", f"{path}.{k}" if path else k)
            return
        for k, v in node.items():
            if k == "_note": continue
            here = f"{path}.{k}" if path else k
            if k not in declared:
                out.append(_f(stage, "EXTRA", prefix + here)); continue
            cp = f"{pat}.{k}" if pat else k
            if types.get(cp, "").strip() == "any": continue
            if isinstance(v, list):
                lp = cp + "[]"
                if lp in pats:
                    for el in v: walk(el, lp, here + "[]")
            elif isinstance(v, dict):
                walk(v, cp, here)
    walk(inp, "", "")
    return out


# ------------------------------------------------------------------ invariants
def _values(inp, path):
    """All values at a pattern path (with '*' and '[]')."""
    segs = _segs(path); res = []
    def go(node, i):
        if i == len(segs): res.append(node); return
        seg = segs[i]; lst = seg.endswith("[]"); key = seg[:-2] if lst else seg
        if not isinstance(node, dict): return
        ks = list(node) if key == "*" else ([key] if key in node else [])
        for k in ks:
            v = node[k]
            if lst:
                if isinstance(v, list):
                    for el in v: go(el, i + 1)
            else: go(v, i + 1)
    go(inp, 0)
    return res

def _parents(inp, list_path):
    """For 'a[].b[]', yield each list (as a Python list) the last segment denotes."""
    segs = _segs(list_path)
    head = ".".join(segs[:-1]); last = segs[-1][:-2]
    for parent in (_values(inp, head) if head else [inp]):
        if isinstance(parent, dict) and isinstance(parent.get(last), list): yield parent[last]

def check_invariant(stage, inv, inp):
    k = inv["kind"]; fail = inv["on_fail"]; out = []
    def bad(field, **kw): out.append(_f(stage, fail, field, invariant=inv["id"], **kw))
    if k == "unique":
        keys = inv["key"] if isinstance(inv["key"], list) else [inv["key"]]
        for lst in _parents(inp, inv["list"]):
            seen = set()
            for el in lst:
                if not isinstance(el, dict) or any(x not in el or el[x] is None for x in keys): continue
                kv = tuple(json.dumps(el[x], sort_keys=True) for x in keys)
                if kv in seen: bad(inv["list"], key=[el[x] for x in keys])
                seen.add(kv)
    elif k == "ref":
        targets = {v for v in _values(inp, inv["target"]) if isinstance(v, str)}
        for v in _values(inp, inv["source"]):
            if v is not None and isinstance(v, str) and v not in targets: bad(inv["source"], value=v)
    elif k == "strict_order":
        for rec in _values(inp, inv["record"]):
            if not isinstance(rec, dict): continue
            vs = [as_num(rec.get(x)) for x in inv["fields"]]
            if None in vs: continue
            if not all(a < b for a, b in zip(vs, vs[1:])): bad(inv["record"], values=[str(x) for x in vs])
    elif k == "le":
        for rec in _values(inp, inv["record"]):
            if not isinstance(rec, dict): continue
            for lo, hi in inv["pairs"]:
                a, b = as_num(rec.get(lo)), as_num(rec.get(hi))
                if a is not None and b is not None and not a <= b: bad(f"{inv['record']}.{lo}", bound=hi)
    elif k == "required_nonnull":
        m = _values(inp, inv["map"])
        for mp in m:
            if not isinstance(mp, dict): continue
            for d, rec in mp.items():
                if isinstance(rec, dict) and rec.get("status") == inv["when_status"] and rec.get(inv["field"]) is None:
                    bad(f"{inv['map']}.{d}.{inv['field']}")
    elif k == "map_keys_in":
        for mp in _values(inp, inv["map"]):
            if isinstance(mp, dict):
                for key in mp:
                    if key not in VOCAB[inv["vocabulary"]]: bad(f"{inv['map']}.{key}")
    elif k == "forbidden_unless":
        v = _get(inp, inp, inv["field"])
        if v is not _ABSENT and v is not None and not cond(inv["condition"], inp, inp): bad(inv["field"], value=v)
    elif k == "timeline":
        for tl in _values(inp, inv["path"]):
            if not isinstance(tl, list) or not tl or not all(isinstance(s, list) and len(s) == 3 for s in tl): continue
            ns = [(as_num(s[0]), as_num(s[1])) for s in tl]
            if any(a is None or b is None for a, b in ns): continue
            ok = ns[0][0] == 0 and all(a < b for a, b in ns) and all(ns[i][1] == ns[i + 1][0] for i in range(len(ns) - 1))
            if not ok: bad(inv["path"], value=repr(tl)[:80])
    elif k == "nonnull_when":
        for el in _values(inp, inv["list"]):
            if isinstance(el, dict) and cond(inv["condition"], inp, el) and el.get(inv["field"], None) is None:
                out.append(_f(stage, fail, f"{inv['list']}.{inv['field']}", invariant=inv["id"], key=el.get("id")))
    elif k == "violation_permission":
        for c in _values(inp, "candidates[]"):
            if isinstance(c, dict) and c.get("violates") is not None:
                p = c.get("violation_regime_permitted", _ABSENT)
                if p is _ABSENT or p is None: out.append(_f(stage, "MISSING", f"candidates[{c.get('id')}].violation_regime_permitted", invariant=inv["id"]))
                elif p is not True: out.append(_f(stage, "CONTRADICTORY", f"candidates[{c.get('id')}].violation_regime_permitted", invariant=inv["id"]))
    elif k == "equivalence":
        for kp in _values(inp, inv["path"]):
            if isinstance(kp, dict):
                seen = {}
                for cls, members in kp.items():
                    for m in members if isinstance(members, list) else []:
                        if isinstance(m, list) and len(m) == 2:
                            if seen.setdefault(tuple(m), cls) != cls: bad(inv["path"], member=m)
    elif k == "subset":
        for el in _values(inp, inv["list"]):
            if isinstance(el, dict) and isinstance(el.get(inv["sub"]), list) and isinstance(el.get(inv["sup"]), list):
                extra = [x for x in el[inv["sub"]] if x not in el[inv["sup"]]]
                if extra: out.append(_f(stage, fail, f"{inv['list']}.{inv['sub']}", invariant=inv["id"], key=el.get("id"), not_in_sup=extra))
    elif k == "key_universe":
        out += _key_universe(stage, inv, inp)
    else:
        raise ValueError(f"unknown invariant kind {k}")
    return out


def _key_universe(stage, inv, inp):
    """Key-universe invariants, by id (their 'covers' prose is stated in the schema; the rule is fixed here per id)."""
    i, out = inv["id"], []
    def miss(field): out.append(_f(stage, inv["on_fail"], field, invariant=i))
    def keys(m): return set(m) if isinstance(m, dict) else None
    if i in ("PR-1", "AD-3", "SG-3"):
        dm, el = inp.get("domains_meta"), inp.get("eligible")
        if isinstance(dm, dict) and isinstance(el, list):
            for d in el:
                if d not in dm: miss(f"domains_meta.{d}")
    elif i == "PR-2":
        pd, rg = inp.get("planning_depth_by_regime"), inp.get("regime")
        if isinstance(pd, dict) and isinstance(rg, str) and rg not in pd: miss(f"planning_depth_by_regime.{rg}")
    elif i == "PR-3":
        raw = inp.get("raw")
        if isinstance(raw, dict):
            for m in inv["map"].split(","):
                mp = inp.get(m)
                if isinstance(mp, dict):
                    for c in raw:
                        if c not in mp: miss(f"{m}.{c}")
    elif i == "PR-4":
        raw, el = inp.get("raw"), inp.get("eligible")
        if isinstance(raw, dict) and isinstance(el, list):
            for c, brs in raw.items():
                for b, rec in (brs.items() if isinstance(brs, dict) else []):
                    dt = rec.get("dtraj") if isinstance(rec, dict) else None
                    if isinstance(dt, dict):
                        for d in el:
                            if d not in dt: miss(f"raw.{c}.{b}.dtraj.{d}")
    elif i == "SG-6":
        el = inp.get("eligible")
        for c in inp.get("candidates", []) if isinstance(inp.get("candidates"), list) else []:
            for b, rec in (c.get("branches", {}).items() if isinstance(c, dict) and isinstance(c.get("branches"), dict) else []):
                T = rec.get("T") if isinstance(rec, dict) else None
                if isinstance(T, dict) and isinstance(el, list):
                    for d in el:
                        if d not in T: miss(f"candidates[].branches.{b}.T.{d}")
    elif i == "AD-4":
        fr = inp.get("frame")
        for c in inp.get("candidates", []) if isinstance(inp.get("candidates"), list) else []:
            for rec in (c.get("branches", {}).values() if isinstance(c, dict) and isinstance(c.get("branches"), dict) else []):
                for d, dt in (rec.get("dtraj", {}).items() if isinstance(rec, dict) and isinstance(rec.get("dtraj"), dict) else []):
                    if isinstance(dt, dict) and dt.get("via_substitute") is not None and isinstance(fr, dict) and d not in fr:
                        miss(f"frame.{d}")
    elif i == "R-3":
        G, R = inp.get("G"), inp.get("R")
        if isinstance(G, dict) and isinstance(G.get("members"), dict) and isinstance(R, dict) and isinstance(R.get("breach_reversibility"), dict):
            for d, b in G["members"].items():
                if isinstance(b, list) and "BREACHED" in b and d not in R["breach_reversibility"]: miss(f"R.breach_reversibility.{d}")
    elif i == "R-4":
        G, sev = inp.get("G"), inp.get("severity")
        if isinstance(G, dict) and isinstance(G.get("members"), dict) and isinstance(sev, dict):
            for d in G["members"]:
                if d not in sev: miss(f"severity.{d}")
    elif i == "CR-2":
        mem = inp.get("members")
        if isinstance(mem, dict) and inp.get("G_empty") is False:
            for s in inp.get("structures", []) if isinstance(inp.get("structures"), list) else []:
                for b, c in (s.get("branches", {}).items() if isinstance(s, dict) and isinstance(s.get("branches"), dict) else []):
                    for k in ("direct_governance", "recovery_necessity", "near_term_indispensability"):
                        for d in (c.get(k) or []) if isinstance(c, dict) else []:
                            if d not in mem: miss(f"structures[].branches.{b}.{k}")
    elif i == "OB-2":
        act = [o.get("id") for o in inp.get("objectives", []) if isinstance(o, dict) and o.get("active") is True]
        resp = inp.get("resp")
        if isinstance(resp, dict):
            for c, brs in resp.items():
                for b, rec in (brs.items() if isinstance(brs, dict) else []):
                    for o in act:
                        if isinstance(rec, dict) and o not in rec: miss(f"resp.{c}.{b}.{o}")
    else:
        raise ValueError(f"no key-universe rule for {i}")
    return out


# ------------------------------------------------------------------ stage validation (with sections)
def _entry_checks(stage, inp):
    if stage == "PROJECTION":
        from .projection import identity_check
        from .types import IntegrityFailure
        try: identity_check(inp)
        except IntegrityFailure as e:
            return [Finding(stage="PROJECTION", subtype=e.subtype.value, kind=e.kind, field=None, **e.data)]
    return []


PIPE = list(SCHEMA["vocabularies"]["PipelineStage"]["values"])
SECTION_UNIT = {"adequacy": "ADEQUACY", "sigma": "SIGMA", "projection": "PROJECTION"}   # sections declared by field list

def _consumer(S, field):
    """The pipeline stage that consumes a composite's own field (its consumer key, or the nearest declared ancestor's)."""
    best, n = None, -1
    for f in S.get("fields", []):
        if "consumer" not in f: continue
        p = f["path"]
        if field == p or field.startswith(p + ".") or field.startswith(p + "[]"):
            if len(p) > n: best, n = f["consumer"], len(p)
    return best

def _rank(st):
    if st == "HARNESS": return -1
    return PIPE.index(st) if st in PIPE else len(PIPE)

def validate(stage, inp, attribute=None):
    """All findings for one stage input, in precedence order (Master Architecture §6: earliest affected pipeline stage first,
    then the within-stage order of the schema conventions). attribute: the stage name to report."""
    out = _validate(stage, inp, attribute)
    S = SCHEMA["stages"][stage]
    if not S.get("sections"): return out
    secs = S["sections"]
    first = next((sec.get("stage") or SECTION_UNIT.get(sec["path"]) for sec in secs if sec.get("stage") or sec["path"] in SECTION_UNIT), None)
    keyed = []
    for i, f in enumerate(out):
        st = f["stage"]
        if st not in PIPE:                                   # a composite-level finding: attribute it to its consumer
            fld = f.get("field") or ""
            c = _consumer(S, fld)
            head = fld.split(".")[0].split("[")[0]
            sec = next((x for x in secs if x["path"] == head), None)
            if c is None and sec is not None: c = sec.get("stage") or SECTION_UNIT.get(sec["path"])
            if c is None: c = first if S.get("role") != "HARNESS" else "HARNESS"
            if c in PIPE: f["stage"] = c
            st = c
        keyed.append((_rank(st), i, f))
    return [f for _, _, f in sorted(keyed, key=lambda x: (x[0], x[1]))]

def _validate(stage, inp, attribute=None):
    S = SCHEMA["stages"][stage]; who = attribute or stage
    if not isinstance(inp, dict): return [_f(who, "INVALID", "", value=repr(inp)[:60], expected="record")]
    out = _entry_checks(stage, inp)
    fields = S.get("fields", [])
    sec_paths = [s["path"] for s in S.get("sections", [])]
    for sec in S.get("sections", []):            # section presence first (the composite's own fields)
        if sec["path"] not in inp: out.append(_f(who, "MISSING", sec["path"]))
    out += validate_fields(who, fields, inp)
    for sec in S.get("sections", []):
        v = inp.get(sec["path"])
        if not isinstance(v, dict): continue
        unit = sec.get("stage") or (inp.get(sec["stage_from"]) if "stage_from" in sec else None)
        if "stage_from" in sec:
            if unit in SCHEMA["stages"]: out += validate(unit, v)
            continue
        sfields, chain = section_fields(stage, sec)
        uname = sec.get("stage") or SECTION_UNIT.get(sec["path"], stage)
        out += _chain_violations(stage, sec, inp, v, uname)
        if unit and "fields" not in sec and "extended_fields" not in sec and "subtree" not in sec:
            out += _entry_checks(unit, v)
        out += validate_fields(uname, sfields, v, waived=_waived(sec, inp))
        if unit and "subtree" not in sec and "fields" not in sec:
            out += extra_fields(uname, sfields, v)
            for inv in SCHEMA["stages"][unit]["invariants"]:
                out += check_invariant(uname, inv, v)
        else:
            out += extra_fields(uname, sfields, v)
    own = list(fields) + [{"path": p, "type": "any"} for p in sec_paths]
    out += extra_fields(who, own, inp)
    for inv in S.get("invariants", []):
        out += check_invariant(who, inv, inp)
    return out


def _waived(sec, inp):
    w = set()
    for c in sec.get("chain", []):
        base = c.split(".<")[0]
        if ".<" not in c: w.add(base)
    if sec.get("stage") == "G" and any(c.startswith("h.<") for c in sec.get("chain", [])): w.add("h")
    if sec.get("stage") == "G" and any(c.startswith("severity.<") for c in sec.get("chain", [])): w.add("severity")
    return w


def _chain_violations(stage, sec, inp, v, uname):
    out = []
    for c in sec.get("chain", []):
        if c == "h.<every domain H outputs>":
            hd = [d.get("id") for d in (inp.get("H", {}).get("domains") or []) if isinstance(d, dict)]
            for d in hd:
                if isinstance(v.get("h"), dict) and d in v["h"]: out.append(_f(uname, "CONTRADICTORY", f"h.{d}", chain="H"))
        elif c == "severity.<every domain Φ classifies>":
            pd = [d.get("id") for d in (inp.get("PHI", {}).get("domains") or []) if isinstance(d, dict)]
            for d in pd:
                if isinstance(v.get("severity"), dict) and d in v["severity"]: out.append(_f(uname, "CONTRADICTORY", f"severity.{d}", chain="PHI"))
        elif ".<" not in c and c in v:
            out.append(_f(uname, "CONTRADICTORY", c, chain="upstream"))
    return out


# ------------------------------------------------------------------ generated model checks
READ_AS = {"G_LATE_DEPENDENCY": ["G"], "PROJECTION_REPEAT": ["PROJECTION"]}   # composites whose fields the model reads under a unit name

def _map_value_type(t):
    """For a map<T> or map{V}<T> type (possibly in a union), the value type T; else None."""
    for a in _split(t, "|"):
        a = a.strip()
        if a.startswith("map<"): return a[4:-1]
        if a.startswith("map{"): return a[a.index("}") + 2:-1]
    return None

def model_field_table():
    """stage name the model attributes reads to -> list of (pattern, entry) for the read-time checks (pvpp.input_types).
    A map field also yields its value pattern (path.*) with the map's value type, unless the schema states that child."""
    table = {}
    def add(st, fs, prefix=""):
        declared = {f["path"] for f in fs}
        for f in fs:
            table.setdefault(st, []).append((prefix + f["path"], f))
            path, t = f["path"], f["type"]
            while True:                                   # nested maps: path.*, path.*.*, … with each value type
                vt = _map_value_type(t)
                if not vt or (path + ".*") in declared or vt in ("record", "record|null"): break
                path, t = path + ".*", vt
                table[st].append((prefix + path, dict(f, path=path, type=t, req="ALWAYS")))
        for alias in READ_AS.get(st, []):
            for f in fs: table.setdefault(alias, []).append((prefix + f["path"], f))
    for st, S in SCHEMA["stages"].items():
        add(st, S.get("fields", []))
        for sec in S.get("sections", []):
            if "fields" in sec: add({"adequacy": "ADEQUACY", "sigma": "SIGMA"}.get(sec["path"], st), sec["fields"])
            if "extended_fields" in sec:
                add("ADEQUACY", sec["extended_fields"]); add("SIGMA", sec["extended_fields"])
    return table

def owner_optional_table():
    t = {}
    for st, fs in model_field_table().items():
        for p, f in fs:
            if f["req"] == "OPTIONAL": t.setdefault(st, {})[p] = f.get("absent_means", "") + " (" + f.get("cite", "") + ")"
    return t
