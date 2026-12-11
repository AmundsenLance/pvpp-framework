"""Restoration Adequacy Operator v0.10 — tested domains, branch corridor, bounded continuation, policy-level class (§§4–9).
Reads Q_t(π) branch records only; never recomputes projection or invents trajectories (§3)."""
from fractions import Fraction
from .common import strict
from .types import AdequacyClass as AC, BranchStatus as BS, Flag, IntegrityFailure, InvalidSubtype, SpecGap, num, cite
from .projection import CAL_FIELDS

IRREV = ("IRREVERSIBLE", "TERMINAL")
WORD_COV = {True: "adequate over the represented scenario family", False: "evaluated over the represented scenario family"}
WORD_SUB = {True: "adequate among the represented candidates", False: "evaluated among the represented candidates"}   # §9 (OBS-A1)


def _segments(dt, L_P):
    # a segment starting exactly at L_P is inside the corridor's horizon when it is not IN (P3E1-11; reading R-P1)
    return [(num(a), min(num(b), L_P), s) for a, b, s in dt["timeline"] if num(a) < L_P or (num(a) == L_P and s != "IN")]


@cite("Restoration Adequacy v0.10 §4")
def tested_domains(inp, cand):
    G = list(inp["G_members"])
    out = list(G)
    for d in inp["eligible"]:
        if d in G: continue
        for b in cand["branches"].values():
            dt = b["dtraj"][d]
            crosses = dt is not None and any(s == "OUT" for _, _, s in _segments(dt, num(inp["L_P"])))
            closes = any(c["domain"] == d and c["established"] and c["removes_route_needed_for_continuation"]
                         for c in b["closures_beyond_LP"])
            if crosses or closes:
                out.append(d); break
    return out


@cite("Restoration Adequacy v0.10 §§5.1–5.3, 6.3 (uncomputed interval)")
def _domain(inp, b, d):
    """(status, failure_condition) for tested domain d on branch b, before coverage and continuation."""
    L_P = num(inp["L_P"]); L_comp = inp["L_comp"]
    dt = b["dtraj"][d]
    if dt is None: return BS.UNRESOLVED, None
    segs = _segments(dt, L_P)
    meta = inp["domains_meta"][d]
    rec = dt["rec_capable_from"]
    if meta["breached_at_snapshot"]:                                # §5.1 second paragraph
        if not segs or segs[0][2] != "OUT":
            return BS.UNRESOLVED, None                                  # record contradicts the snapshot breach: not settled here
        ret = None
        for a, _, s in segs[1:]:
            if s == "IN": ret = a; break
            if s == "UNRESOLVED": return BS.UNRESOLVED, None
        if ret is None or dt["breach_reversibility"] in IRREV:
            return BS.FAILED, "BREACHED_NOT_RESTORED"
        if meta["admissible_recovery_by"] is None:
            return BS.UNRESOLVED, None                                  # the admissible corridor is not given: never assumed to be L_P
        if ret > num(meta["admissible_recovery_by"]):
            return BS.FAILED, "BREACHED_NOT_RESTORED"
        segs = [x for x in segs if x[0] >= ret]
    if any(s == "OUT" for _, _, s in segs):
        t = min(a for a, _, s in segs if s == "OUT")
        if rec not in (None, "NONE", "UNRESOLVED") and t >= num(rec):
            return BS.FAILED, "JOINT_SUSTAINMENT"
        return BS.FAILED, "PRE_RECOVERY_VIABILITY"
    if rec == "NONE": return BS.FAILED, "NO_RECOVERY_ENTRY"
    if rec in (None, "UNRESOLVED"): return BS.UNRESOLVED, None
    if not (Fraction(0) < num(rec) <= L_P): return BS.FAILED, "NO_RECOVERY_ENTRY"
    if any(s == "UNRESOLVED" for _, _, s in segs): return BS.UNRESOLVED, None
    covered = max([e for _, e, _ in segs], default=Fraction(0))
    if dt["computed_to"] is not None: covered = min(covered, num(dt["computed_to"]))
    if covered < L_P:
        if L_comp is not None and covered >= num(L_comp) and _continuation(inp, b.get("bridge_from_Lcomp", None)) == "SUPPORTED":
            return BS.SATISFIED, None                                   # bridged from L_comp (Governance Binding §4 rule 7)
        return BS.UNRESOLVED, None
    return BS.SATISFIED, None


@cite("Restoration Adequacy v0.10 §6.3")
def _continuation(inp, cont):
    if cont is None: return "UNSETTLED"                                 # no continuation record (bridge not from L_comp); {} is malformed
    W_c = inp["W_c"]
    r1, r2 = cont["route_i"], cont["route_ii"]
    viable = isinstance(r2, dict) and W_c is not None and num(r2["viable_for"]) >= num(W_c)
    if r1 == "SUPPORTED" or viable: return "SUPPORTED"
    # route (ii) is refuted only when viable_for < W_c AND the record says the state fails afterwards (Fixture Schema §5; P3E1-07)
    r2_refuted = r2 == "REFUTED" or (isinstance(r2, dict) and W_c is not None and not viable and r2["after"] == "FAILS")
    if r1 == "REFUTED" and r2_refuted: return "REFUTED"
    return "UNSETTLED"


def _frame_check(inp, b, T):
    """§5.4 draft 3 (OB1-13): the tested domains whose viability on this branch runs only through a substitute Framing
    recorded as untested. Their corridor is UNRESOLVED unless valid evidence shows failure even with the substitute."""
    untested = set()
    for d in T:
        via = b["dtraj"][d]["via_substitute"]
        if via is None: continue
        fr = inp["frame"][d]                                            # a substitute is read only against the locked frame
        if via in fr["untested"]: untested.add(d)
    return untested


@cite("Restoration Adequacy v0.10 §§5–6")
def branch(inp, cand, bid, T):
    b = cand["branches"][bid]
    compressed = Flag.COMPRESSED_PROJECTION.value in cand["flags"]      # §6.3: only a compressed candidate omitted anything
    untested = _frame_check(inp, b, T)
    ds, cond = {}, None
    for d in T:
        st, c = _domain(inp, b, d)
        if d in untested and st is BS.SATISFIED:                        # carried only by an untested substitute: never counted
            st = BS.UNRESOLVED                                          # as preserving, never FAILED without evidence (§5.4)
        cov = cand["coverage"][d]
        excl = b.get("hazards_excluded", [])                            # owner-optional: absent, no hazard excluded on evidence
        hz = [h["id"] for h in cov["hazards"] if d in h["domains"] and h["id"] not in excl]
        if hz and st is not BS.FAILED:                                  # §6.4 item 1 draft 3 (OB1-12): a hazard withdraws an
            st = BS.UNRESOLVED                                          # established success, never an established failure
        if compressed and b["depends_on_compression_omission"] and st is BS.SATISFIED:
            st = BS.UNRESOLVED                                          # §6.3 last sentence
        ds[d] = st
        if st is BS.FAILED and cond is None: cond = c
    closures = [c for c in b["closures_beyond_LP"] if c["established"] and c["removes_route_needed_for_continuation"]
                and c["domain"] in T]
    cont = "REFUTED" if closures else _continuation(inp, b["continuation"])
    failed = [d for d in T if ds[d] is BS.FAILED]
    if cont == "REFUTED":
        for c in closures:
            if c["domain"] not in failed: failed.append(c["domain"])
        cond = cond or "CONTINUATION_REFUTED"
    if failed or cont == "REFUTED": st = BS.FAILED
    elif any(v is BS.UNRESOLVED for v in ds.values()) or cont == "UNSETTLED": st = BS.UNRESOLVED
    else: st = BS.SATISFIED
    return {"status": st, "domains": ds, "failed": failed, "condition": cond, "continuation": cont}


def _prob(pm, event, B):
    """Probability of a set of branches in the one model of §7.2 item 2; None when undefined."""
    ev = sorted(event)
    if not ev: return Fraction(0)
    key = "|".join(ev)
    if key in pm["union_probs"]: return num(pm["union_probs"][key])
    bp = pm["branch_probs"]
    if pm["structure"] == "PARTITION":
        if all(x in bp for x in ev): return sum((num(bp[x]) for x in ev), Fraction(0))
        return None
    if len(ev) == 1 and ev[0] in bp: return num(bp[ev[0]])
    return None


@cite("Restoration Adequacy v0.10 §7.2 items 1–6")
def risk_tolerant(inp, cand, res, T):
    B = list(cand["branches"])
    S = [b for b in B if res[b]["status"] is BS.SATISFIED]
    FU = [b for b in B if res[b]["status"] is not BS.SATISFIED]
    failed_items, out = set(), {}
    tol = {}
    meta = inp["domains_meta"]
    for e in inp.get("risk_tolerance", []):                             # owner-optional: absent = only robust adequacy (Symbol Table §4D)
        k = (e["domain"], e["class"])
        # Symbol Table §4D draft 9: an entry's class is a baseline breach class or a finer class of the domain's vocabulary
        fv = meta[e["domain"]].get("risk_event_classes", None) if e["domain"] in meta else None
        if k[1] not in ("REVERSIBLE",) + IRREV and k[1] not in (fv or []):
            raise IntegrityFailure("ADEQUACY", InvalidSubtype.CORRUPT, "INVALID_FIELD_VALUE", field="risk_tolerance[].class",
                                   value=repr(k[1])[:80], expected="REVERSIBLE, IRREVERSIBLE, TERMINAL or a declared risk_event_class")
        if k in tol:                                                    # one entry per (domain, class): a second is contradictory
            raise IntegrityFailure("ADEQUACY", InvalidSubtype.CORRUPT, "CONTRADICTORY_RECORDS", field="risk_tolerance", key=list(k))
        tol[k] = e
    # Event-class matching (§7.2, R-A1; Symbol Table §4B; Projection Service §9): each failed or unresolved domain-event carries
    # its baseline breach class and its risk_event_class. events maps each applicable tolerance key (domain, class) to the
    # branches whose event that key covers; every key an event needs must exist and be nonzero (item 1; item 4 for an
    # IRREVERSIBLE or TERMINAL baseline), and item 3 compares each key's union with its own value, so the strictest binds.
    events = {}
    for b in FU:
        for d in T:
            if res[b]["domains"][d] is BS.SATISFIED and d not in res[b]["failed"]: continue
            dt = cand["branches"][b]["dtraj"][d]
            base = dt["breach_reversibility"]
            base = base if base in ("REVERSIBLE",) + IRREV else None   # UNRESOLVED or null: untyped baseline
            rec = dt["risk_event_class"]                                 # required at use (Projection Service §9)
            vocab = meta[d].get("risk_event_classes", None)               # owner-optional Domain_t attribute (Symbol Table §4B)
            vocab = list(vocab) if vocab is not None else []
            if rec in ("NONE",):
                finer = []
            elif rec == "UNRESOLVED":
                if not vocab:
                    raise IntegrityFailure("ADEQUACY", InvalidSubtype.CORRUPT, "INVALID_FIELD_VALUE", field=f"candidates[].branches.{b}.dtraj.{d}.risk_event_class",
                                           value="UNRESOLVED", expected="NONE (the domain declares no risk_event_classes)")
                poss = dt.get("risk_event_possible", None)                # owner-optional narrower set (Projection Service §9)
                if poss is not None and not set(poss) <= set(vocab):
                    raise IntegrityFailure("ADEQUACY", InvalidSubtype.CORRUPT, "INVALID_FIELD_VALUE", field=f"candidates[].branches.{b}.dtraj.{d}.risk_event_possible",
                                           value=repr(poss)[:80], expected="a subset of risk_event_classes")
                finer = list(poss) if poss is not None else vocab
            else:
                if rec not in vocab:
                    raise IntegrityFailure("ADEQUACY", InvalidSubtype.CORRUPT, "INVALID_FIELD_VALUE", field=f"candidates[].branches.{b}.dtraj.{d}.risk_event_class",
                                           value=repr(rec)[:80], expected="an identifier in risk_event_classes, NONE or UNRESOLVED")
                finer = [rec]
            # Restoration Adequacy §7.2 (draft 4, QA-03; owner batch 2, implemented in runtime V2.3.222): an event whose qualified
            # baseline reversibility is UNRESOLVED (or untyped) is matched against every baseline class it could be:
            # REVERSIBLE, IRREVERSIBLE and TERMINAL. Each possible class needs an explicit covering entry (IRREVERSIBLE and
            # TERMINAL nonzero); a missing or zero entry for any possible class fails item 1, and item 4 treats the event as
            # possibly irreversible or terminal. The risk_event_class is matched within each possible class; item 3 compares
            # each key with its own value, so the strictest applicable value controls.
            bases = [base] if base is not None else ["REVERSIBLE"] + list(IRREV)
            need = []
            for bc in bases:
                if base is None:
                    need.append((d, bc))                                # each possible baseline class needs explicit cover
                elif bc in IRREV or rec in ("NONE",) or (d, bc) in tol:
                    need.append((d, bc))                                # the baseline entry binds (mandatory for IRREVERSIBLE, TERMINAL)
            if rec == "UNRESOLVED":
                need += [(d, c) for c in finer]                         # every possible finer class needs explicit cover
            elif finer and (d, finer[0]) in tol:
                need.append((d, finer[0]))                              # a declared finer entry binds alongside the baseline
            if not need:
                failed_items.add(1)                                     # neither the baseline nor the finer class has an entry
            for k in need:
                t = tol.get(k)
                if t is None or num(t["value"]) <= 0:
                    failed_items.add(4 if (k[1] in IRREV) else 1)
                    if base is None: failed_items.add(1)                # QA-03: a missing or zero entry for any possible class
                events.setdefault(k, [])
                if b not in events[k]: events[k].append(b)
    pm = cand.get("prob_model", None)                                   # owner-optional (Projection §4): absent, NOT_AVAILABLE
    # a calibration record missing an element is incomplete (Measurement §2C): presence test, not a default
    ok_model = pm is not None and pm["calibrated"] and not [f for f in CAL_FIELDS if f not in pm["calibration_record"] or pm["calibration_record"][f] in (None, "")]
    pB = pS = pFU = None
    if ok_model:
        pB, pS, pFU = _prob(pm, B, B), _prob(pm, S, B), _prob(pm, FU, B)
        ev_p = {k: _prob(pm, v, B) for k, v in events.items()}
        if None in (pB, pS, pFU) or None in ev_p.values(): ok_model = False
        elif pm["structure"] == "PARTITION" and pB != 1: ok_model = False      # not exhaustive: not one probability space
    if not ok_model:
        failed_items.add(2)
    else:
        if not (S and pS > 0 and pFU < pB): failed_items.add(5)
        tested_m, compared_m = [], []
        for (d, cls), p in ev_p.items():
            t = tol.get((d, cls))
            tested_m.append(p)
            if t is None or num(t["value"]) <= 0: continue
            comp = p
            if pm["universe"] is None:
                failed_items.add(6); continue                           # the model's universe is not stated: no comparison
            if t["universe"] != pm["universe"]:                           # each entry states its universe (P3E3-07)
                cov = cand["coverage"][d]["status"]
                if t["universe"] == "ACTUAL_OUTCOMES" and cov == "SUPPORTED_SCOPE" and Flag.COVERAGE_QUALIFIED.value not in res["_flags"]:
                    comp = p
                elif t["universe"] == "ACTUAL_OUTCOMES" and pm["u_bound"] is not None:
                    comp = p + num(pm["u_bound"])
                else:
                    failed_items.add(6); continue
            compared_m.append(comp)
            if comp > num(t["value"]): failed_items.add(3)
        if tested_m: out["union_mass_tested"] = max(tested_m)
        if compared_m: out["compared_mass"] = max(compared_m)
    out["rt_failed_items"] = sorted(failed_items)
    out["ok"] = not failed_items
    out["accepted"] = sorted(FU)
    out["accepted_mass"] = pFU
    return out


@cite("Restoration Adequacy v0.10 §§4–9")
def adequacy(inp):
    inp = strict(inp, "ADEQUACY")
    res_all = {}
    for cand in inp["candidates"]:
        T = tested_domains(inp, cand)
        flags = list(cand["flags"])
        nocov = [d for d in T if d not in cand["coverage"] or "status" not in cand["coverage"][d]]   # presence test
        if nocov:                                                       # P3E1-12: missing coverage is never read as SUPPORTED_SCOPE
            raise IntegrityFailure("ADEQUACY", InvalidSubtype.MISSING_REQUIRED_INPUT, "COVERAGE_RECORD_MISSING",
                                   candidate=cand["id"], domains=nocov)
        if any(cand["coverage"][d]["status"] != "SUPPORTED_SCOPE" for d in T):
            flags.append(Flag.COVERAGE_QUALIFIED.value)
        res = {bid: branch(inp, cand, bid, T) for bid in cand["branches"]}
        res["_flags"] = flags
        F = [b for b in cand["branches"] if res[b]["status"] is BS.FAILED]
        U = [b for b in cand["branches"] if res[b]["status"] is BS.UNRESOLVED]
        rec = {"tested": T, "branch_count": len(cand["branches"]),
               "branch_status": {b: res[b]["status"].value for b in cand["branches"]},
               "domain_status": {b: {d: s.value for d, s in res[b]["domains"].items()} for b in cand["branches"]},
               "failed_domains": {b: res[b]["failed"] for b in F},
               "failure_condition": {b: res[b]["condition"] for b in F}}
        if not F and not U:
            cls = AC.ROBUSTLY_ADEQUATE
        else:
            rt = risk_tolerant(inp, cand, res, T)
            rec["rt_failed_items"] = rt["rt_failed_items"]
            for k in ("union_mass_tested", "compared_mass"):
                if k in rt: rec[k] = rt[k]
            if rt["ok"]:
                cls = AC.RISK_TOLERANT_ADEQUATE
                rec.update({"accepted": rt["accepted"], "accepted_mass": rt["accepted_mass"],
                            "calibration_record": cand["prob_model"]["calibration_record"]})
            else:
                cls = AC.INADEQUATE if F else AC.UNRESOLVED
        rec["class"] = cls.value
        if cand["violates"] is not None:
            flags.append("VIOLATING_CANDIDATE"); rec["violates"] = cand["violates"]
        rec["flags"] = flags
        adequate = cls in (AC.ROBUSTLY_ADEQUATE, AC.RISK_TOLERANT_ADEQUATE)
        if Flag.COVERAGE_QUALIFIED.value in flags: rec["wording"] = WORD_COV[adequate]
        if Flag.SUBSTRATE_QUALIFIED.value in flags: rec["wording_substrate"] = WORD_SUB[adequate]   # §9 draft 3 (OB1-03, OBS-A1)
        res_all[cand["id"]] = rec
    res_all["candidates_classified"] = len(inp["candidates"])
    return res_all


def from_projection(pout, ain):
    """Adequacy input built from Projection Service output (chains PROJECTION_ADEQUACY_*). Facts Projection does not
    own (Domain_t metadata, each candidate's constraint violation) come from the chain fixture; nothing is invented."""
    ain = strict(ain, "ADEQUACY")
    cands = []
    for c, q in pout["Q"].items():
        pm = q["probabilities"]
        facts = ain["candidate_facts"][c]
        cands.append({"id": c, "branches": q["branches"], "coverage": q["coverage"], "flags": q["flags"],
                      "prob_model": pm if pm["status"] != "NOT_AVAILABLE" else None, "violates": facts["violates"]})
    return {"L_P": pout["L_P"], "L_comp": pout["L_comp"], "domains_meta": ain["domains_meta"], "candidates": cands,
            **{k: ain[k] for k in ("G_members", "G_empty", "eligible", "W_c", "risk_tolerance", "frame")}}
