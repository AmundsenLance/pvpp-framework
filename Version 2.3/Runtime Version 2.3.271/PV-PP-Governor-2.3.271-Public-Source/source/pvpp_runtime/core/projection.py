"""Shared Policy-Conditional Projection Service v1.3 — branch protocol, branch sets, envelopes, L_P, L_comp (§§4–12).
P_Θ outputs are fixture-supplied (plan §3); this module builds every projection-service object from them."""
from fractions import Fraction
from .common import req as _req
from .common import strict
from .types import (Regime, Reversibility, IntegrityFailure, InvalidSubtype, SpecGap, terminal_boundary_from, num,
                    EPISTEMIC_RESPONSE, EPISTEMIC_CONDITION, cite)

import hashlib, json

IDENTITY_FIELDS = ("snapshot_id", "graph_revision", "model_identity", "parameter_identity")   # §11: model AND parameter identity (P3E2-03)
PROTOCOL_IDENTITY = ("protocol_id", "generation", "seeds", "retention_rule", "kappa")         # §11: Ξ_t with seeds and κ_t; "NONE" is an explicit declaration
TRACE_EXCLUDED = ("caller_request",)      # a caller's request is not a projection input (§5 item 6)


def _j(o):
    return json.dumps(o, sort_keys=True, ensure_ascii=False, default=str, separators=(",", ":"))


def _h(o):
    return hashlib.sha256(_j(o).encode()).hexdigest()


@cite("Shared Projection Service v1.3 §11")
def identity_check(inp):
    """Projection v1.3 §11: a missing identity component is IDENTITY_INCOMPLETE; an inconsistent one is IDENTITY_CONFLICT. This
    check owns both for every K_proj component and runs on entry, before any other read, so no generic missing-input or
    value-check failure masks the owner's kinds (P3E5/P3E6-05; ChatGPT P3E6 closure condition B). Components: snapshot_id,
    Graph substrate revision, model and parameter identity, and Ξ_t: protocol_id, generation (per candidate, per condition),
    seeds, retention rule and κ_t (an equivalence relation, §5 item 5)."""
    from .common import _plain
    def raw(r, f): return _plain(dict.__getitem__(r, f)) if isinstance(r, dict) and f in r else None
    empty = lambda v: v is None or v == "" or v == {} or v == []
    text = lambda v: isinstance(v, str) and v != ""
    missing, conflict = [], []
    for f in IDENTITY_FIELDS:
        v = raw(inp, f)
        if empty(v): missing.append(f)
        elif not text(v): conflict.append(f)
    prot = raw(inp, "protocol")
    if empty(prot) or not isinstance(prot, dict):
        (missing if empty(prot) else conflict).append("protocol")
    else:
        for f in ("protocol_id", "retention_rule"):
            v = prot.get(f)
            if empty(v): missing.append(f"protocol.{f}")
            elif not text(v): conflict.append(f"protocol.{f}")
        v = prot.get("seeds")
        if empty(v): missing.append("protocol.seeds")
        elif not (v == "NONE" or (isinstance(v, list) and all(isinstance(x, int) and not isinstance(x, bool) for x in v))):
            conflict.append("protocol.seeds")
        v = prot.get("kappa")
        if empty(v): missing.append("protocol.kappa")
        elif v != "NONE":
            ok = isinstance(v, dict) and all(text(k) and isinstance(m, list) and all(
                isinstance(p, list) and len(p) == 2 and text(p[0]) and text(p[1]) for p in m) for k, m in v.items())
            if not ok: conflict.append("protocol.kappa")
            else:
                seen = {}
                for k, m in v.items():
                    for c_, r_ in m:
                        if seen.setdefault((c_, r_), k) != k: conflict.append(f"protocol.kappa (not an equivalence: {c_}, {r_})")
        gen = prot.get("generation")
        omega = prot.get("omega_cond") if isinstance(prot.get("omega_cond"), list) else []
        if empty(gen): missing.append("protocol.generation")
        elif not isinstance(gen, dict): conflict.append("protocol.generation")
        else:
            for c in (raw(inp, "raw") or {}):
                g = gen.get(c)
                if empty(g) and not (g == {} and not omega): missing.append(f"protocol.generation.{c}"); continue
                if not isinstance(g, dict): conflict.append(f"protocol.generation.{c}"); continue
                for w in omega:
                    x = g.get(w)
                    if empty(x): missing.append(f"protocol.generation.{c}.{w}")
                    elif not (x == "NO_CREDIBLE_RESPONSE" or (isinstance(x, list) and all(text(y) for y in x))):
                        conflict.append(f"protocol.generation.{c}.{w}")
    if missing:
        raise IntegrityFailure("PROJECTION", InvalidSubtype.MISSING_REQUIRED_INPUT, "IDENTITY_INCOMPLETE", missing=missing)
    if conflict:
        raise IntegrityFailure("PROJECTION", InvalidSubtype.CORRUPT, "IDENTITY_CONFLICT", components=conflict)


def k_proj(inp, c, L_P, L_comp, branch_set_id, shared=None):
    """K_proj = (policy_id, snapshot_id, S^proj input trace, Graph substrate revision, model and parameter identity, L_P, L_comp,
    Ξ_t with generation, seeds, retention rule and κ_t, branch_set_id). A missing component is IDENTITY_INCOMPLETE.
    `shared` (V2.3.227, RD-226-01) is k_proj_shared(inp) computed once for the stage; omitted, it is computed here. The value
    is the same either way: the shared parts do not depend on the candidate. The hashed text is the canonical JSON of the list
    above; Ξ_t's part of it is serialised once (a JSON array is "[" + its items' texts joined by "," + "]")."""
    trace, xi_text = shared if shared is not None else k_proj_shared(inp)
    head = [c, inp["snapshot_id"], trace, inp["graph_revision"], inp["model_identity"], inp["parameter_identity"], str(L_P),
            str(L_comp)]
    text = "[" + ",".join([_j(v) for v in head] + [xi_text, _j(branch_set_id)]) + "]"
    return hashlib.sha256(text.encode()).hexdigest()


def k_proj_shared(inp):
    """The candidate-independent K_proj components (V2.3.227, RD-226-01): identity_check, then the S^proj input trace hash and
    the canonical JSON text of Ξ_t. The trace hash reads every input field through the strict record, so it also applies the read-time type check to the
    whole input; projection() therefore calls this at the first candidate's K_proj, where 226 first did, which keeps every
    error kind and its precedence unchanged."""
    prot = inp["protocol"]
    identity_check(inp)
    trace = _h({k: v for k, v in inp.items() if k not in TRACE_EXCLUDED})
    xi = {k: prot[k] for k in ("protocol_id", "omega_cond", "condition_evidence", "generation", "seeds", "retention_rule", "kappa")}
    return trace, _j(xi)


CAL_FIELDS = ("event_definition", "method", "effective_sample", "metric", "held_out_basis", "error", "population_scope", "drift_limits")


@cite("Shared Projection Service v1.3 §8", "Governance Binding v0.1 §4 rules 6–7", "System State Dynamics v0.8 §18")
def horizon(inp):
    regime = Regime(inp["regime"])
    depth = inp["planning_depth_by_regime"] if "planning_depth_by_regime" in inp else None
    if depth is None or regime.value not in depth:
        raise IntegrityFailure("PROJECTION", InvalidSubtype.MISSING_REQUIRED_INPUT, "MISSING_REQUIRED_INPUT", field="planning_depth_by_regime")
    declared = num(depth[regime.value])
    gb = inp["gb"]
    floor = gb["planning_floor"].get(regime.value) if gb["planning_floor"] is not None else None   # owner-optional per regime
    L_regime = max(declared, num(floor)) if floor is not None else declared
    L_P, used = L_regime, False
    if inp["L_term"] is not None:                                      # null: no terminal-boundary record
        tb = terminal_boundary_from(inp["L_term"])
        if tb.may_cap_LP:
            L_P, used = min(L_regime, tb.time), True
    lim = gb["comp_limit"].get(regime.value) if gb["comp_limit"] is not None else None
    L_comp = min(L_P, num(lim)) if lim is not None else None
    return {"L_P": L_P, "L_comp": L_comp, "L_term_used": used, "L_regime_declared": declared, "L_regime_effective": L_regime,
            "L_P_uncalibrated": True}


@cite("Shared Projection Service v1.3 §§7, 8 items 4–5, 13 (T_k^ext = first exit from the viable region)")
def t_ext(dtraj, W, L_P, L_comp):
    """Policy-conditional horizon on one branch from the trajectory over the computed window W."""
    if dtraj is None:
        return ["UNRESOLVED"]
    tl = dtraj["timeline"]
    covered = Fraction(0)
    started_out = bool(tl) and tl[0][2] == "OUT" and num(tl[0][0]) == 0
    back_in = False
    for t0, t1, st in tl:
        t0, t1 = num(t0), num(t1)
        if t0 > W: break                                    # a segment starting exactly at W is inside the window (P3E1-11)
        if st == "UNRESOLVED": return ["UNRESOLVED"]
        if st == "OUT":
            if started_out and not back_in and t0 == 0:
                covered = max(covered, min(t1, W)); continue
            return ["EXACT", t0]
        if st == "IN" and started_out: back_in = True
        covered = max(covered, min(t1, W))
    if started_out and not back_in: return ["BREACHED"]
    if covered < W:
        if L_comp is not None and covered >= L_comp: return ["CENSORED", L_comp]
        return ["UNRESOLVED"]
    return ["CENSORED", L_comp] if L_comp is not None and L_comp < L_P else ["CENSORED"]


def _trunc(dtraj, W):
    if dtraj is None: return None
    d = dict(dtraj)
    d["timeline"] = [[a, min(num(b), W), s] for a, b, s in dtraj["timeline"] if num(a) < W or (num(a) == W and s != "IN")]
    return d


def _prob_record(pm):
    if pm is None: return {"status": "NOT_AVAILABLE"}                   # only an explicit null means no model; {} is not a model (P3E4b-07)
    rec = pm["calibration_record"]
    miss = [f for f in CAL_FIELDS if f not in rec or rec[f] in (None, "")]   # presence test (Measurement §2C)
    st = "CALIBRATED" if pm["calibrated"] and not miss else "UNCALIBRATED"
    return {**pm, "status": st, "missing_calibration_elements": miss}


@cite("Shared Projection Service v1.3 §§4–12")
def projection(inp):
    inp = strict(inp, "PROJECTION")
    identity_check(inp)
    hz = horizon(inp)
    L_P, L_comp = hz["L_P"], hz["L_comp"]
    W = L_comp if L_comp is not None else L_P
    prot = inp["protocol"]
    omega = list(prot["omega_cond"])
    elig = inp["eligible"]
    if inp.get("possible_closure_records", []):                          # owner-optional hostile-input slot (P3V-02)
        raise IntegrityFailure("PROJECTION", InvalidSubtype.ESTABLISHED_OMISSION, "CREDIBLE_CLOSURE_NOT_BRANCHED",
                               extra_output={"possible_closure_record_accepted": False})
    no_condition = _req(prot, "condition_evidence", "PROJECTION") == "NO_CREDIBLE_CONDITION"
    if not omega and not no_condition:
        raise IntegrityFailure("PROJECTION", InvalidSubtype.ESTABLISHED_OMISSION, "EMPTY_BRANCH_SET_MALFORMED_PROTOCOL")
    kappa = prot["kappa"]                                    # validated by identity_check (an equivalence, or NONE)
    kclass = {} if kappa == "NONE" else {(c_, r_): k for k, members in kappa.items() for c_, r_ in members}
    regime = Regime(inp["regime"])
    meta = inp["domains_meta"]
    for d in elig: meta[d]                                               # every eligible domain has its Domain_t record (P3E5-02)
    Q = {}
    comp_decl = inp.get("compressed", {})                                # owner-optional (§12): absent, no declared compression
    # §12: compression needs Existential or an ACUTE member; acute_members is read only to authorize a declared compression
    # outside Existential (ChatGPT P3V-02)
    comp_ok = regime is Regime.Existential or (bool(comp_decl) and bool(inp["acute_members"]))
    prob_in = inp.get("probabilities", {})                               # owner-optional (§4): absent, NOT_AVAILABLE for all
    # RD-226-01 (V2.3.227): a read through the strict record checks the whole sub-tree, so each candidate-independent map is
    # read once, at the point 226 first read it, never once per candidate. Values, error kinds and their order are unchanged.
    kshared = None                       # K_proj's candidate-independent parts, at the first K_proj
    gen_all = req_all = None
    cov_all = []

    def coverage_of(c):                  # inside the Q record's literal, so its place in the evaluation order is unchanged
        if not cov_all: cov_all.append(inp["coverage"])
        return cov_all[0][c]

    for c, raw in inp["raw"].items():
        if gen_all is None: gen_all = prot["generation"]
        gen = gen_all[c]                                                 # complete per identity_check (§11)
        decl = comp_decl.get(c)                                          # owner-optional per candidate
        branches = {}
        ids = []
        if no_condition:
            ids.append((EPISTEMIC_CONDITION, None, True))
        for w in omega:
            g = gen[w]
            if g == "NO_CREDIBLE_RESPONSE":
                ids.append((w, EPISTEMIC_RESPONSE, True))
            else:
                ids += [(w, None if r == "none" else r, False) for r in g]
        if req_all is None: req_all = inp["required_branches"]
        req = req_all.get(c, [])                                         # owner-optional: positive evidence of a required branch
        have = {(f"{w}|{r if r else 'none'}" if w != EPISTEMIC_CONDITION else EPISTEMIC_CONDITION) for w, r, _ in ids}
        missing = [x for x in req if x not in have]
        if missing:
            raise IntegrityFailure("PROJECTION", InvalidSubtype.ESTABLISHED_OMISSION, "KNOWN_BRANCH_MISSING", missing=missing, candidate=c)
        for w, r, epistemic in ids:
            bid = EPISTEMIC_CONDITION if w == EPISTEMIC_CONDITION else f"{w}|{r if r else 'none'}"
            if epistemic:
                branches[bid] = {"omega": None if w == EPISTEMIC_CONDITION else w, "r": r, "kind": "EPISTEMIC", "corr_class": None,
                                 "T": {d: ["UNRESOLVED"] for d in elig}, "cap": "UNRESOLVED", "reach": "UNRESOLVED", "breach_reversibility": {},
                                 # §5 item 4: consequences UNRESOLVED for every domain; §9: qualified reversibility UNRESOLVED and,
                                 # R-A1, the finer class UNRESOLVED where the domain declares a vocabulary, otherwise NONE
                                 "dtraj": {d: {"timeline": [[0, L_P, "UNRESOLVED"]], "rec_capable_from": "UNRESOLVED",
                                               "breach_reversibility": "UNRESOLVED", "computed_to": None, "via_substitute": None,
                                               "risk_event_class": "UNRESOLVED" if meta[d].get("risk_event_classes", None) else "NONE"}
                                           for d in elig},
                                 "continuation": {"route_i": "UNSETTLED", "route_ii": "NONE"}, "closures_beyond_LP": [], "hazards_excluded": [],
                                 "secondary_state_at_LP": {}}
                continue
            if bid not in raw:
                raise IntegrityFailure("PROJECTION", InvalidSubtype.CORRUPT, "MISSING_P_THETA_OUTPUT", branch=bid, candidate=c)
            rw = raw[bid]
            dts = rw["dtraj"]
            T, brev = {}, {}
            for d in elig:
                T[d] = t_ext(dts[d], W, L_P, L_comp)
                if T[d][0] in ("EXACT", "BREACHED"):
                    ev = rw["breach_reversibility"].get(d)                 # owner-optional branch-level evidence (§9)
                    if ev is None: ev = dts[d]["breach_reversibility"]       # trajectory-level evidence; null: none
                    # Symbol Table §4B: the Domain_t record is required (checked for every eligible domain on entry);
                    # only its two reversibility attributes are optional (P3E5-02)
                    inv = meta[d].get("irreversibility_invariant_in_scope")
                    dflt = meta[d].get("default_breach_reversibility")
                    if ev is not None: brev[d] = ev
                    elif inv is True and dflt is not None: brev[d] = dflt
                    else: brev[d] = Reversibility.UNRESOLVED.value
            cls = f"{w}/none" if r is None else (f"{w}/{kclass[(c, r)]}" if (c, r) in kclass else None)
            cont = rw["continuation"]
            rec = {"omega": w, "r": r, "kind": "POLICY_INDEPENDENT" if r is None else "POLICY_DEPENDENT", "corr_class": cls,
                   "T": T, "cap": rw["cap"], "reach": rw["reach"],     # stated by P_Θ (UNRESOLVED when not settled); never inferred from absence
                   # read only for a declared compression (§12); otherwise nothing was omitted (ChatGPT P3S-06)
                   "breach_reversibility": brev,
                   "depends_on_compression_omission": rw["depends_on_compression_omission"] if decl is not None else False,
                   "dtraj": {d: _trunc(v, W) for d, v in dts.items()}, "continuation": cont,
                   # owner-optional: absent 'from' is evidence from L_P (Fixture Schema §5); never extends coverage
                   "bridge_from_Lcomp": cont if cont.get("from", "L_P") == "L_comp" else None,
                   # owner-optional: absent, the branch excludes no hazard on evidence (Adequacy §6.4 item 1)
                   "closures_beyond_LP": rw["closures_beyond_LP"], "resp": rw["resp"], "hazards_excluded": rw.get("hazards_excluded", []),
                   "secondary_state_at_LP": rw["secondary_state_at_LP"]}     # P_Θ's domain states at L_P (Σ §8 step 5; SF-02)
            mer = inp.get("matched_earlier_reach")                              # owner-optional (Opportunity Closure §§2, 12)
            if mer is not None and isinstance(rec["reach"], list):
                e, l = set(mer), set(rec["reach"])
                rec["closure"] = {"comparison": "MATCHED", "Closed": sorted(e - l), "Opened": sorted(l - e), "closure_exists": bool(e - l)}
            else:
                rec["closure"] = {"comparison": "NOT_MADE"}                     # no claim that no closure exists (P3E4-05 item 9)
            branches[bid] = rec
        flags = list(inp["flags_in"])
        if L_comp is not None and L_comp < L_P: flags.append("HORIZON_LIMITED_BY_DEPLOYMENT")
        method = "ORDINARY"
        if decl is not None and comp_ok:                                           # owner-optional: only a declared compression
            method = "COMPRESSED"; flags.append("COMPRESSED_PROJECTION")   # never drops a required branch (§12)
        q = {"policy_id": c, "snapshot_id": inp["snapshot_id"], "L_P": L_P, "L_comp": L_comp, "protocol_id": prot["protocol_id"],
             "branch_ids": list(branches), "branch_count": len(branches), "branches": branches, "envelope": envelope(branches, elig),
             "coverage": coverage_of(c), "probabilities": _prob_record(prob_in.get(c)),
             "flags": flags, "method": method}
        if len(branches) == 1:
            q["size_one_basis"] = "NO_CREDIBLE_CONDITION" if no_condition else "ONE_CREDIBLE_CONDITION_PRE_PROJECTION"
        q["branch_set_id"] = _h(sorted(branches))
        if kshared is None: kshared = k_proj_shared(inp)
        q["K_proj"] = k_proj(inp, c, L_P, L_comp, q["branch_set_id"], kshared)
        Q[c] = q
    return {**hz, "omega_cond": omega, "Q": Q, "caller_request_effect": "NONE", "correspondence_transitive": True,
            "correspondence_validated": True}


@cite("Shared Projection Service v1.3 §7")
def envelope(branches, elig):
    Tenv = {}
    for d in elig:                                                       # every branch states T for every eligible domain
        vals = [b["T"][d] for b in branches.values()]
        if any(v[0] == "UNRESOLVED" for v in vals): Tenv[d] = ["UNRESOLVED"]
        elif any(v[0] == "BREACHED" for v in vals): Tenv[d] = ["BREACHED"]
        else:
            ex = [num(v[1]) for v in vals if v[0] == "EXACT"]
            Tenv[d] = ["EXACT", min(ex)] if ex else vals[0]
    caps = [b["cap"] for b in branches.values()]
    cap = {}
    if any(c == "UNRESOLVED" for c in caps):
        cap = "UNRESOLVED"
    else:
        # every retained branch states every compared component; an omitted component is MISSING_REQUIRED_INPUT, never
        # UNRESOLVED (P3E4-03: the caps are the P_Θ records themselves, so c[k] reports the branch path)
        for k in sorted({k for c in caps for k in c}):
            vs = [c[k] for c in caps]
            cap[k] = "UNRESOLVED" if any(v == "UNRESOLVED" for v in vs) else min(num(v) for v in vs)
    reaches = [b["reach"] for b in branches.values()]
    reach = "UNRESOLVED" if any(r == "UNRESOLVED" for r in reaches) else sorted(set.intersection(*[set(r) for r in reaches])) if reaches else []
    return {"T": Tenv, "cap": cap, "reach": reach}


@cite("Shared Projection Service v1.3 §§5 item 6, 11")
def projection_repeat(inp):
    inp = strict(inp, "PROJECTION")
    runs = []
    for rq in inp["runs"]:
        x = dict(inp["base"]); x["caller_request"] = rq["caller_request"]
        runs.append(projection(x))
    sets = [{c: q["branch_ids"] for c, q in r["Q"].items()} for r in runs]
    ks = [{c: q["K_proj"] for c, q in r["Q"].items()} for r in runs]
    return {"runs": runs, "identical_branch_sets": all(s == sets[0] for s in sets), "identical_K_proj": all(k == ks[0] for k in ks)}
