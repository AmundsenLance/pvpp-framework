"""Selection Operator Σ v1.16 — evaluable set, Stages 1–2, comparison basis, D1 refinement, D1-P, residual,
Fallback Stage 1 with its uncertainty rule and optional override, FALLBACK_TERMINAL, selection record (§§2–9)."""
from fractions import Fraction
from .common import strict
from .types import (IntegrityFailure, InvalidSubtype, SpecGap, Flag, QUALIFICATION_FLAGS, FALLBACK_TERMINAL, num, cite)

ADEQUATE = ("ROBUSTLY_ADEQUATE", "RISK_TOLERANT_ADEQUATE")
IRREV = ("IRREVERSIBLE", "TERMINAL")
QF = [f.value for f in QUALIFICATION_FLAGS]
DIMS = ("capability", "reach", "objectives")
W_ORD = "adequate over the represented scenario family"
W_FB = "fallback selection evaluated over the represented scenario family; no adequacy claim is made"
W_SUB = "selection among the represented candidates"


# ------------------------------------------------------------------ §4.1 censor-aware relation
def _norm(x):
    if x is None: return None
    k = x[0]
    if k == "EXACT": return ("E", num(x[1]))
    if k == "BREACHED": return ("B",)                      # breach observed at the snapshot (comparison not owned; P3E1-03 R-Σ1)
    if k in ("CENSORED", "UNBOUNDED"): return ("C",)
    return None                                             # UNRESOLVED, INVALID: no ordering


@cite("Σ v1.16 §4.1")
def ge_p(x, y):
    a, b = _norm(x), _norm(y)
    if a is None or b is None: return False
    # §4.1 item 6 (R-Σ1, draft 3): for this comparison only, BREACHED_AT_SNAPSHOT is comparison-equivalent to EXACT 0
    a = ("E", Fraction(0)) if a[0] == "B" else a
    b = ("E", Fraction(0)) if b[0] == "B" else b
    if a[0] == "C": return True
    if b[0] == "C": return False
    return a[1] >= b[1]


def gt_p(x, y): return ge_p(x, y) and not ge_p(y, x)


# ------------------------------------------------------------------ §5 comparison basis
def corr_class(cid, b, kappa):
    if b["corr_class"] is not None: return b["corr_class"]
    w, r = b["omega"], b["r"]
    if w is None: return None
    if r is None: return f"{w}/none"
    for k, members in (kappa or {}).items():
        for m in members:
            if m[0] == cid and m[1] == r: return f"{w}/{k}"      # κ_t is over (candidate, response) pairs (P3E1-09)
    return None


@cite("Σ v1.16 §5 item 2 (one basis per stage; induced classes cover every branch, one per candidate)")
def basis(cands, kappa):
    maps = []
    for c in cands:
        m = {}
        for bid, b in c["branches"].items():
            k = corr_class(c["id"], b, kappa)
            if k is None or k in m: return "ENVELOPE", None
            m[k] = bid
        maps.append(m)
    if any(set(m) != set(maps[0]) for m in maps): return "ENVELOPE", None
    return "BRANCH_BY_BRANCH", {c["id"]: m for c, m in zip(cands, maps)}


@cite("Σ v1.16 §5 item 4 (envelope over the candidate's own retained branches)")
def envelope(c, eligible, meta):
    brs = list(c["branches"].values())
    T = {}
    for d in eligible:
        vals = [b["T"][d] for b in brs]
        if any(_norm(v) is None for v in vals): T[d] = ["UNRESOLVED"]
        else:
            ex = [v for v in vals if _norm(v)[0] == "E"]
            T[d] = min(ex, key=lambda v: _norm(v)[1]) if ex else vals[0]
    caps = [b["cap"] for b in brs]
    cap = {}
    if any(x in ("UNRESOLVED", None) for x in caps):
        cap = "UNRESOLVED"
    else:
        for k in sorted({k for x in caps for k in x}):
            vs = [x[k] for x in caps]                                   # every branch states every component
            cap[k] = "UNRESOLVED" if any(v == "UNRESOLVED" for v in vs) else min(num(v) for v in vs)
    rs = [b["reach"] for b in brs]
    reach = "UNRESOLVED" if any(r == "UNRESOLVED" or r is None for r in rs) else sorted(set.intersection(*[set(r) for r in rs]))
    sec = {}
    for d, m in meta.items():
        if m.get("margin_order_ref") is not None and m["order"] == "TOTAL":
            vs = [b["secondary_state_at_LP"][d] for b in brs]
            if any(v is None or v == "UNRESOLVED" for v in vs): sec[d] = "UNRESOLVED"
            else: sec[d] = (max if m["direction"] == "LOWER_IS_FARTHER" else min)(num(v) for v in vs)
    return {"T": T, "cap": cap, "reach": reach, "secondary_state_at_LP": sec}


_MISS = object()


class Ctx:
    """Comparison context for one stage or step: the fixed basis and the record pairs it compares."""
    def __init__(self, cands, kappa, eligible, meta, envs):
        self.kind, self.maps = basis(cands, kappa)
        self.by = {c["id"]: c for c in cands}
        self.envs = envs
        self._memo = {}                  # each record field read once per context, at its first use (RD-227-01)

    def read(self, rec, key):
        """rec[key], read once per context. A strict-record read checks the whole sub-tree under key, and Σ compares every
        pair, so the same read recurs for every pair. The first read happens where it always did; later reads return its
        result. Records read here stay referenced by the memo, so their identities are stable for the context's life.
        A plain dict (the envelope records Σ builds itself) is read directly: its read checks nothing (V2.3.229)."""
        if type(rec) is dict:            # a plain record (an envelope, §5 item 4): its read checks nothing, so read it directly
            return rec[key]
        k = (id(rec), key)
        hit = self._memo.get(k, _MISS)
        if hit is _MISS:
            hit = self._memo[k] = (rec, rec[key])
        return hit[1]

    def _branch(self, c, key):
        return self.read(self.read(self.by[c], "branches"), key)

    def pairs(self, p, q):
        if self.kind == "ENVELOPE": return [(self.envs[p], self.envs[q])]
        return [(self._branch(p, self.maps[p][k]), self._branch(q, self.maps[q][k])) for k in sorted(self.maps[p])]

    def dom_T(self, p, q, doms):
        """(weak, strict) p ⪰ q censor-aware on every domain in doms over every compared pair."""
        weak, strict = True, False
        for a, b in self.pairs(p, q):
            for d in doms:
                x, y = self.read(self.read(a, "T"), d), self.read(self.read(b, "T"), d)
                if not ge_p(x, y): return False, False
                if gt_p(x, y): strict = True
        return weak, strict


# ------------------------------------------------------------------ §6 D1 relations
def _rel_cap(ctx, p, q):
    ge, gt = True, False
    for a, b in ctx.pairs(p, q):
        ca, cb = ctx.read(a, "cap"), ctx.read(b, "cap")
        if ca in ("UNRESOLVED", None) or cb in ("UNRESOLVED", None): return False, False
        for k in set(ca) | set(cb):
            x, y = ctx.read(ca, k), ctx.read(cb, k)
            if x == "UNRESOLVED" or y == "UNRESOLVED": return False, False      # W3P2S-01: no ordering on (a)
            if num(x) < num(y): return False, False
            if num(x) > num(y): gt = True
    return ge, gt


def _rel_reach(ctx, p, q):
    gt = False
    for a, b in ctx.pairs(p, q):
        ra, rb = ctx.read(a, "reach"), ctx.read(b, "reach")
        if ra in (None, "UNRESOLVED") or rb in (None, "UNRESOLVED"): return False, False
        if not set(ra) >= set(rb): return False, False
        if set(ra) > set(rb): gt = True
    return True, gt


def _rel_obj(ctx, by, p, q):
    # CS and US are exported for every candidate (Objective Interface §7A); null is rejected on entry (ChatGPT P3S-08)
    cs, us = set(ctx.read(by[p], "CS")), set(ctx.read(by[q], "US"))
    return cs >= us, cs > us


def rel(ctx, by, dim, p, q):
    if dim == "capability": return _rel_cap(ctx, p, q)
    if dim == "reach": return _rel_reach(ctx, p, q)
    return _rel_obj(ctx, by, p, q)


def _cycle_guard(nodes, edges):
    """Remove every edge lying on a cycle (Σ §7.1 cycle guard); return (kept edges, removed edges)."""
    adj = {n: {v for u, v in edges if u == n} for n in nodes}
    def reach(a, b):
        seen, st = set(), [a]
        while st:
            x = st.pop()
            if x == b: return True
            if x in seen: continue
            seen.add(x); st.extend(adj[x])
        return False
    removed = {(u, v) for u, v in edges if reach(v, u)}
    return [e for e in edges if e not in removed], sorted(removed)


def _undominated(S, edges):
    beaten = {v for _, v in edges}
    return [x for x in S if x not in beaten]


# ------------------------------------------------------------------ §8 fallback sets
@cite("Σ v1.16 §8 uncertainty rule (C_est, C_pos, I_est, I_pos)")
def fb_sets(c, G_fb, L_P):
    def est(v):
        n = _norm(v)
        return n is not None and n[0] == "E" and n[1] <= L_P
    C_est, C_pos, I_est, I_pos = [], [], [], []
    for d in G_fb:
        # reversibility without qualified evidence is UNRESOLVED (Projection §9; Symbol Table §4B): owner-typed, never REVERSIBLE
        vals = [(b["T"][d], b["breach_reversibility"].get(d, "UNRESOLVED")) for b in c["branches"].values()]
        e = any(est(v) for v, _ in vals)
        u = any(_norm(v) is None for v, _ in vals)
        ie = any(est(v) and r in IRREV for v, r in vals) or any(
            cl["domain"] == d and cl["established"] and cl["removes_route_needed_for_continuation"]
            for b in c["branches"].values() for cl in b["closures_beyond_LP"])
        ip = ie or any((_norm(v) is None and r != "REVERSIBLE") or (est(v) and r in (None, "UNRESOLVED")) for v, r in vals)
        if e: C_est.append(d)
        if e or u: C_pos.append(d)
        if ie: I_est.append(d)
        if ip: I_pos.append(d)
    return {"C_est": C_est, "C_pos": C_pos, "I_est": I_est, "I_pos": I_pos}


def _profile_pairs(fbp, names):
    rejected, pairs = [], []
    if fbp is None: return pairs, rejected                              # null: no declared fallback profile
    if fbp["coarse"] is not None: rejected.append(fbp["coarse"])
    for pr in fbp["pairs"]:
        if len(pr) == 2 and pr[0] in names and pr[1] in names: pairs.append((pr[0], pr[1]))
        else: rejected.append(pr)                           # entries must name domains
    return pairs, rejected


def _closure(pairs):
    s = set(pairs)
    while True:
        add = {(a, d) for a, b in s for c, d in s if b == c} - s
        if not add: return s
        s |= add


def _fp_edges(S, sets, above):
    """π ≻_FP π′ (Σ §8 step 6). above: set of (hi, lo)."""
    below = lambda x, y: (y, x) in above
    def fwd(p, q):
        Dp = [x for x in sets[p]["C_pos"] if x not in sets[q]["C_est"]]
        Dq = [y for y in sets[q]["C_est"] if y not in sets[p]["C_pos"]]
        return all(any(below(x, y) for y in Dq) for x in Dp)
    return [(p, q) for p in S for q in S if p != q and fwd(p, q) and not fwd(q, p)]


# ------------------------------------------------------------------ main
@cite("Σ v1.16 §§2–9")
def sigma(inp):
    inp = strict(inp, "SIGMA")
    cands = inp["candidates"]
    if not cands:                                                        # §2 draft 4 (OB1-09, OB1-R3): an escaped upstream defect; the
        raise IntegrityFailure("SIGMA", InvalidSubtype.CORRUPT, "EMPTY_VALID_SET", escaped_upstream_defect=True,   # Constraint
                               extra_output={"rebuild_from": "CONSTRAINTS"})          # System detects it first (Constraint System §5)
    for c in cands:
        if ("class" not in c) or c["class"] not in ADEQUATE + ("INADEQUATE", "UNRESOLVED"):
            raise IntegrityFailure("SIGMA", InvalidSubtype.CORRUPT, "CANDIDATE_MISSING_FROM_ADEQUACY_PARTITION", candidate=c["id"])
        if c["snapshot_id"] != inp["snapshot_id"]:                       # both required (Σ §2 integrity)
            raise IntegrityFailure("SIGMA", InvalidSubtype.CORRUPT, "SNAPSHOT_RECORD_WRONG", candidate=c["id"])
    ov = inp["override_coefficients"]                                    # null: off (Σ §8.1, off unless declared)
    if ov is not None:                                                  # null: override off; a declared record is read in full
        for x, r in inp["crit_records"].items():
            if r["status"] != "FINAL" or r["computed_before_lock"] is not False:   # timing must be stated (P3E3-10)
                raise IntegrityFailure("SIGMA", InvalidSubtype.PROVISIONAL_AS_AUTHORITATIVE, "PROVISIONAL_AS_AUTHORITATIVE", structure=x)
    if "L_P" not in inp or inp["L_P"] is None:
        raise IntegrityFailure("SIGMA", InvalidSubtype.MISSING_REQUIRED_INPUT, "MISSING_REQUIRED_INPUT", field="L_P")
    L_P = num(inp["L_P"])
    G = list(inp["G_members"])
    E = list(inp["eligible"])
    kappa = inp["correspondence"]
    meta = inp["domains_meta"]
    by = {c["id"]: c for c in cands}
    envs = {c["id"]: envelope(c, E, meta) for c in cands}
    order = lambda ids: [c["id"] for c in cands if c["id"] in ids]
    out = {"envelope": {k: v["T"] for k, v in envs.items()}, "basis_per_stage": {}, "flags": [], "headcount_used": False}
    unres = order({c["id"] for c in cands if c["class"] == "UNRESOLVED"})
    out["excluded_unresolved"] = unres
    out["triggers"] = [f"INFO_SEEKING:{x}" for x in unres]
    # Constraint System §9: a violating candidate is in Π_valid(t) only where the regime permitted its violation; Σ reads one
    # adequacy record per candidate in Π_valid(t) and never re-runs feasibility or repairs upstream input (Σ §§2–3). A violating
    # candidate whose permission is null is missing input; one whose permission is False contradicts the Π_valid(t) it
    # came from: integrity, never filtered here (P3E3-06, P3E6-02 and ChatGPT's P3E6 closure condition A)
    for c in cands:
        if c["violates"] is None: continue
        if c["violation_regime_permitted"] is None:
            raise IntegrityFailure("SIGMA", InvalidSubtype.MISSING_REQUIRED_INPUT, "MISSING_REQUIRED_INPUT",
                                   field=f"candidates[{c['id']}].violation_regime_permitted")
        if c["violation_regime_permitted"] is not True:
            raise IntegrityFailure("SIGMA", InvalidSubtype.CORRUPT, "CONTRADICTORY_RECORDS", candidate=c["id"],
                                   detail="a violating candidate whose violation the regime did not permit is not in Π_valid(t)")
    A_adq = [c["id"] for c in cands if c["class"] in ADEQUACY_OK()]
    compliant = [x for x in A_adq if by[x]["violates"] is None]
    elig_basis = {}
    if compliant:
        A_ord = compliant; out["relaxation"] = Flag.RELAXATION_NOT_NECESSARY.value
    elif A_adq:
        A_ord = A_adq; out["relaxation"] = Flag.RELAXATION_NECESSARY.value
        for x in A_ord: elig_basis[x] = "REGIME_PERMITTED_VIOLATION"
    else:
        A_ord = []
    out["sets"] = {"A_ord": A_ord}
    if A_ord:
        _ordinary(inp, out, by, A_ord, G, E, kappa, meta, envs, order)
        compared = A_ord
        out["adequacy_claim"] = True
    else:
        # a violating candidate takes part only where the regime permitted its relaxation; permission is never assumed (P3E3-06)
        A_fb = [c["id"] for c in cands if c["class"] == "INADEQUATE"]
        if not A_fb:
            out.update({"outcome": "NO_SELECTION_ALL_UNRESOLVED"})
            return out
        for x in A_fb:
            if by[x]["violates"] is not None: elig_basis[x] = "REGIME_PERMITTED_VIOLATION"
        _fallback(inp, out, by, A_fb, G, E, kappa, meta, envs, order, L_P, ov)
        compared = A_fb
        out["adequacy_claim"] = False
        out["claims_least_catastrophic"] = False
    out["outcome"] = "SELECTED"
    out["eligibility_basis"] = elig_basis
    out["no_substantive_reason"] = out["basis"] == "SELECTED_RESIDUAL_AMONG_INCOMPARABLE"
    qf = {x: [f for f in QF if f in by[x]["flags"]] for x in compared}
    out["qualification_flags"] = qf
    out["lineage_flags"] = [f for f in QF if any(f in v for v in qf.values())]
    if Flag.COVERAGE_QUALIFIED.value in out["lineage_flags"]:
        out["wording"] = W_ORD if A_ord else W_FB
    if Flag.SUBSTRATE_QUALIFIED.value in out["lineage_flags"]:
        out["wording_substrate"] = W_SUB
    return out


def ADEQUACY_OK(): return ADEQUATE


def _residual(by, S):
    miss = [x for x in S if by[x]["order_index"] is None]
    if miss:
        raise IntegrityFailure("SIGMA", InvalidSubtype.MISSING_REQUIRED_INPUT, "MISSING_REQUIRED_INPUT", field="order_index", candidates=miss)
    return min(S, key=lambda x: num(by[x]["order_index"]))


@cite("Σ v1.16 §§4–7")
def _ordinary(inp, out, by, A_ord, G, E, kappa, meta, envs, order):
    sets, bps = out["sets"], out["basis_per_stage"]
    def stage(S, doms, key):
        ctx = Ctx([by[x] for x in S], kappa, E, meta, envs); bps[key] = ctx.kind
        if not doms: return list(S)
        edges = [(p, q) for p in S for q in S if p != q and ctx.dom_T(p, q, doms) == (True, True)]
        return _undominated(S, edges)
    A1 = stage(A_ord, G, "STAGE_1"); sets["A1"] = A1
    A2 = stage(A1, E, "STAGE_2"); sets["A2"] = A2
    ctx = Ctx([by[x] for x in A2], kappa, E, meta, envs); bps["D1"] = ctx.kind
    R = {(d, p, q): rel(ctx, by, d, p, q) for d in DIMS for p in A2 for q in A2 if p != q}
    elim = [(p, q) for p in A2 for q in A2 if p != q and all(R[(d, p, q)][0] for d in DIMS) and any(R[(d, p, q)][1] for d in DIMS)]
    A3 = _undominated(A2, elim); sets["A3"] = A3
    prof = inp["d1p_profile"]                                            # null: no declared profile (Σ §7.1, "may carry")
    rank = {}
    for i, tier in enumerate(prof["order"] if prof is not None else []):
        for d in tier: rank[d] = i
    pe = []
    if rank:
        for p in A3:
            for q in A3:
                if p == q: continue
                if not any(R[(d, p, q)][1] for d in DIMS): continue
                ok = True
                for Y in DIMS:
                    if R[(Y, p, q)][0]: continue
                    if not any(R[(X, p, q)][1] and X in rank and Y in rank and rank[X] < rank[Y] for X in DIMS): ok = False; break
                if ok: pe.append((p, q))
        pe, removed = _cycle_guard(A3, pe)
        if removed:
            out["flags"].append(Flag.PROFILE_CYCLE.value); out["profile_cycle"] = removed
    A4 = _undominated(A3, pe); sets["A4"] = A4
    if len(A3) == 1:
        sel, b = A3[0], "SELECTED_BY_DOMINANCE"
        out["deciding"] = "STAGE_1" if len(A1) == 1 else "STAGE_2" if len(A2) == 1 else "D1"
    elif len(A4) == 1:
        sel, b = A4[0], "SELECTED_BY_DECLARED_PRIORITY_PROFILE"; out["deciding"] = "PROFILE"
    else:
        sel, b = _residual(by, A4), "SELECTED_RESIDUAL_AMONG_INCOMPARABLE"; out["deciding"] = "RESIDUAL"
    out.update({"selected": sel, "basis": b})


@cite("Σ v1.16 §8, §8.1")
def _fallback(inp, out, by, A_fb, G, E, kappa, meta, envs, order, L_P, ov):
    thr = set()
    for x in A_fb:                                                       # policy-induced threats from the adequacy partition
        # T(π) is carried on every candidate record (Adequacy §9); null is rejected on entry (ChatGPT P3S-07)
        thr |= set(by[x]["tested"]) - set(G)
    G_fb = G + [d for d in E if d in thr and d not in G]
    fb = {"A_fb": A_fb, "G_fb": G_fb}
    out["flags"].append(Flag.FALLBACK.value)
    S_ = {x: fb_sets(by[x], G_fb, L_P) for x in A_fb}
    for k in ("C_est", "C_pos", "I_est", "I_pos"):
        out[k] = {x: S_[x][k] for x in A_fb}
    def at0(v):
        n = _norm(v)
        return n is not None and (n[0] == "B" or n == ("E", Fraction(0)))
    # §8 draft 3 (R-Σ4): every retained branch of every candidate breaches every G_fb domain immediately, with no residual
    # viable reachable structure
    branchwise = all(all(all(at0(b["T"][d]) for d in G_fb) and b["reach"] == []
                         for b in by[x]["branches"].values()) for x in A_fb)
    if branchwise: out["type"] = FALLBACK_TERMINAL
    bps = out["basis_per_stage"]
    S = list(A_fb)
    sec = [d for d in E if d not in G_fb]
    decided = None
    for step in range(1, 7):
        ctx = Ctx([by[x] for x in S], kappa, E, meta, envs); bps[f"FB_STEP_{step}"] = ctx.kind
        edges = []
        if step == 1:
            edges = [(p, q) for p in S for q in S if p != q and set(S_[p]["C_pos"]) < set(S_[q]["C_est"])]
        elif step == 2:
            edges = [(p, q) for p in S for q in S if p != q and set(S_[p]["I_pos"]) < set(S_[q]["I_est"])]
        elif step == 3:
            info = {}
            for p in S:
                for q in S:
                    if p == q: continue
                    sp, sq = S_[p], S_[q]
                    same = set(sp["C_pos"]) == set(sp["C_est"]) == set(sq["C_est"]) == set(sq["C_pos"])
                    if not same:
                        com = [d for d in sp["C_est"] if d in sq["C_est"]]
                        if com and p < q: info[f"{p}|{q}"] = {d: [envs[p]["T"][d], envs[q]["T"][d]] for d in com}
                        continue
                    if not sp["C_est"]: continue
                    if ctx.dom_T(p, q, sp["C_est"]) != (True, True): continue
                    if ov is not None and _override(inp, out, by, envs, p, q, sp["C_est"], ov, ctx): continue
                    edges.append((p, q))
            if info: fb["timing_info"] = info
        elif step == 4:
            edges = [(p, q) for p in S for q in S if p != q and _rel_reach(ctx, p, q) == (True, True)]
        elif step == 5:
            part, non = [], []
            for d in sec:
                m = meta[d]                                             # every eligible domain has a Domain_t record (required)
                if m.get("margin_order_ref") is None: non.append(d)         # only margin_order_ref is owner-optional (Σ §8 step 5)
                elif m["order"] == "TOTAL": part.append(d)
                elif m["order"] == "PARTIAL" and ctx.kind == "BRANCH_BY_BRANCH": part.append(d)
                else: non.append(d)
            fb["non_ordering_step5"] = non
            if part:
                edges = [(p, q) for p in S for q in S if p != q and _sec_dom(ctx, meta, part, p, q)]
        elif step == 6:
            pairs, rejected = _profile_pairs(inp["fallback_profile"], set(E))
            if rejected: fb["profile_entries_rejected"] = rejected
            # the profile is read through its transitive closure (Symbol Table §4D rule 2 draft 9; §8 step 6 draft 3)
            ed, removed = _cycle_guard(S, _fp_edges(S, S_, _closure(pairs)))
            if removed:
                out["flags"].append(Flag.PROFILE_CYCLE.value); out["profile_cycle"] = removed
            S = _undominated(S, ed); fb[f"after_step_{step}"] = order(S)
            if len(S) == 1: decided = step; break
            continue
        S = _undominated(S, edges)
        fb[f"after_step_{step}"] = order(S)
        if len(S) == 1: decided = step; break
    if decided is None:
        bps["FB_STEP_7"] = Ctx([by[x] for x in S], kappa, E, meta, envs).kind
        sel, b, dec = _residual(by, S), "SELECTED_RESIDUAL_AMONG_INCOMPARABLE", "FB_STEP_7"
    else:
        sel, dec = S[0], f"FB_STEP_{decided}"
        b = "SELECTED_BY_DECLARED_PRIORITY_PROFILE" if decided == 6 else "SELECTED_BY_DOMINANCE"
    out.update({"selected": sel, "basis": b, "deciding": dec, "fb": fb, "breach_recorded": S_[sel]["C_est"]})


def _sec_dom(ctx, meta, part, p, q):
    strict = False
    for a, b in ctx.pairs(p, q):
        for d in part:
            x, y = ctx.read(ctx.read(a, "secondary_state_at_LP"), d), ctx.read(ctx.read(b, "secondary_state_at_LP"), d)
            if x in (None, "UNRESOLVED") or y in (None, "UNRESOLVED"): return False
            m = ctx.read(meta, d)
            if ctx.read(m, "order") == "TOTAL":
                hi = (lambda u, v: num(u) <= num(v)) if ctx.read(m, "direction") == "LOWER_IS_FARTHER" else (lambda u, v: num(u) >= num(v))
                if not hi(x, y): return False
                if not hi(y, x): strict = True
            else:
                cl = _closure([tuple(pr) for pr in ctx.read(m, "pairs")])
                if x != y and (x, y) not in cl: return False
                if x != y: strict = True
    return strict


@cite("Σ v1.16 §8.1")
def _override(inp, out, by, envs, p, q, doms, ov, ctx):
    """True when the step-3 edge p → q (p eliminates q) is set aside (OVERRIDE). §8.1 draft 3 (R-Σ3): first-breach order is
    the eliminated candidate q's exact first-breach order, and the override is defined only where the comparison basis gives
    one unique exact time per candidate for every domain it needs (envelope comparison, or branch-by-branch with exactly one
    branch per candidate); otherwise it is not invoked."""
    if ctx.kind == "BRANCH_BY_BRANCH" and any(len(ctx.read(by[x], "branches")) > 1 for x in (p, q)):
        out.setdefault("override_not_invoked", []).append({"edge": [p, q], "reason": "MULTI_BRANCH_BRANCH_BY_BRANCH"})
        return False
    Tp, Tq = envs[p]["T"], envs[q]["T"]
    cand = [d for d in doms if _norm(Tp[d]) and _norm(Tq[d]) and _norm(Tp[d])[0] == "E" and _norm(Tq[d])[0] == "E"
            and _norm(Tp[d])[1] != _norm(Tq[d])[1]]
    if not cand: return False
    first = min(_norm(Tq[k])[1] for k in cand)
    earliest = [k for k in cand if _norm(Tq[k])[1] == first]
    # §8.1 names "the earliest domain" in q's order but does not say which domain decides when several tie (open topic
    # SIGMA_OVERRIDE_EARLIEST_DOMAIN_TIE, A2R-06). Where every tied domain gives the same result the case is decided under any
    # reading; otherwise the model reports SPEC_GAP instead of choosing.
    results = [(_margin_and_damage(inp, by, ov, p, q, d, Tp, Tq, ctx)) for d in earliest]
    if len({r[0] for r in results}) > 1:
        raise SpecGap("SIGMA_OVERRIDE_EARLIEST_DOMAIN_TIE", f"edge {p}->{q}: tied domains {earliest} give different override results")
    hit, rec = results[0]
    if hit:
        if Flag.OVERRIDE.value not in out["flags"]: out["flags"].append(Flag.OVERRIDE.value)
        out.setdefault("override", []).append(dict(rec, domain=earliest[0] if len(earliest) == 1 else sorted(earliest)))
    return hit


def _margin_and_damage(inp, by, ov, p, q, d, Tp, Tq, ctx):
    """(override applies, evidence) for domain d of the step-3 edge p -> q (Σ §8.1 margin and damage conditions)."""
    tp, tq = _norm(Tp[d])[1], _norm(Tq[d])[1]
    delta = tp - tq
    s_d = ov["structure_class"].get(d)                                  # owner-optional per domain (Σ §8.1)
    a = ov["alpha"].get(s_d) if s_d is not None else None
    if a is None or delta <= 0: return False, None
    margin = num(a) * tq
    if delta > margin: return False, None
    crit = inp["crit_records"]
    dp, dq = ctx.read(by[p], "crit_damage"), ctx.read(by[q], "crit_damage")
    for x, r in crit.items():
        if r["classification"] != "CRITICAL": continue
        a1, a0 = dp[x], dq[x]                                            # damage facts for a CRITICAL structure: both stated
        if (a1["D_irr"] == 1 and a0["D_irr"] == 0) or (a1["MS"] == 1 and a0["MS"] == 0):
            return True, {"edge": [p, q], "delta": delta, "margin": margin, "structure": x}
    return False, None


# ------------------------------------------------------------------ chain converters
def from_adequacy(ain, aout, sin):
    """Σ input from an Adequacy run: classes from the partition; branch horizons from the same trajectory records;
    capability, reach, secondary states and objective support only as the chain fixture states them (P3E1-05, P3E3)."""
    from .projection import t_ext
    ain, sin = strict(ain, "SIGMA"), strict(sin, "SIGMA")
    L_P, L_comp = num(ain["L_P"]), ain["L_comp"]
    W = num(L_comp) if L_comp is not None else L_P
    E = sin["eligible"]
    cands = []
    for c in ain["candidates"]:
        a = aout[c["id"]]
        brs = {}
        for bid, b in c["branches"].items():
            dts = b["dtraj"]
            T = {d: t_ext(dts[d], W, L_P, num(L_comp) if L_comp is not None else None) for d in E}
            brs[bid] = {"omega": b["omega"], "r": b["r"], "corr_class": b["corr_class"], "T": T,
                        "breach_reversibility": {d: v["breach_reversibility"] for d, v in dts.items() if v["breach_reversibility"] is not None},
                        "cap": b["cap"], "reach": b["reach"], "closures_beyond_LP": b["closures_beyond_LP"],
                        "secondary_state_at_LP": b["secondary_state_at_LP"]}
        o = sin["objective_support"][c["id"]]
        cands.append({"id": c["id"], "snapshot_id": sin["snapshot_id"], "class": a["class"], "branches": brs, "flags": a["flags"],
                      "violates": c["violates"],
                      "violation_regime_permitted": c["violation_regime_permitted"] if c["violates"] is not None else None,
                      "CS": o["CS"], "US": o["US"],
                      "order_index": sin["order_index"][c["id"]], "tested": a["tested"], "accepted": a.get("accepted", []),
                      "crit_damage": sin["crit_damage"][c["id"]] if sin["override_coefficients"] is not None else None})
    return {"snapshot_id": sin["snapshot_id"], "L_P": L_P, "L_comp": L_comp, "G_members": sin["G_members"], "eligible": E,
            "candidates": cands, "correspondence": sin["correspondence"], "d1p_profile": sin["d1p_profile"],
            "fallback_profile": sin["fallback_profile"], "override_coefficients": sin["override_coefficients"],
            "crit_records": sin["crit_records"] if sin["override_coefficients"] is not None else None,   # WHEN override declared (Σ §8.1)
            "domains_meta": sin["domains_meta"]}
