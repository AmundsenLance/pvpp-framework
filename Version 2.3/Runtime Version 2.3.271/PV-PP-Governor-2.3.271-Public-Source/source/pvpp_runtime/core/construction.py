"""Graph Layer v0.6, Π v0.10, Π Completeness v0.6, Constraint System v0.8, Domain Framing v0.7, GovCritical v0.6,
Objective Interface v0.3 §7A — the construction and qualification stages between ℛ and Projection."""
from .common import req as _req
from .common import strict
from .types import (ConditionalClass, Family, Attemptability, GapFlag, PiCOutcome, Substrate, Disposition, Crit, CritBranch, Resp,
                    IntegrityFailure, InvalidSubtype, SpecGap, SpecDefect, Regime, GBasis, cite)

# ---------------------------------------------------------------------------------------------- Graph Layer
# Graph Layer v0.6 §7 item 6: the owner's class-to-family table, complete (P3E4-08). Labels are the owner's class names in
# lower case with spaces as underscores; any other label is undefined (integrity), never mapped by default.
CLASS_FAMILY = {
    "continue": Family.CONTINUATION, "wait": Family.CONTINUATION, "hold": Family.CONTINUATION,
    "maintenance": Family.LOCAL_ADJUSTMENT, "local_adjustment": Family.LOCAL_ADJUSTMENT, "repair": Family.LOCAL_ADJUSTMENT,
    "structural_reset": Family.STRUCTURAL_SHIFT, "exit": Family.STRUCTURAL_SHIFT, "transfer": Family.STRUCTURAL_SHIFT,
    "liquidation": Family.STRUCTURAL_SHIFT, "substitution": Family.STRUCTURAL_SHIFT, "release": Family.STRUCTURAL_SHIFT,
    "restructuring": Family.STRUCTURAL_SHIFT, "development": Family.STRUCTURAL_SHIFT,
    "emergency": Family.EMERGENCY_OR_ESCAPE, "escape": Family.EMERGENCY_OR_ESCAPE,
    "inspection": Family.INFORMATION_SEEKING, "measurement": Family.INFORMATION_SEEKING, "consultation": Family.INFORMATION_SEEKING,
}
from .construction_classes import CLASS_LABELS
assert set(CLASS_FAMILY) == CLASS_LABELS

@cite("Graph Layer v0.6 §§6–8, 10")
def graph(inp):
    """Decision-time substrate from qualified reachability facts. Objectives never create an edge or seed; unknown
    attemptability stays UNKNOWN; the gap review records evidence only (no materiality, no invented edge)."""
    inp = strict(inp, "GRAPH")
    seeds, att, fams = [], {}, set()
    for t in inp["transformations"]:
        a = Attemptability(t["attemptability"])
        att[t["transformation_id"]] = a.value
        if a is not Attemptability.NOT_ATTEMPTABLE:
            seeds.append(t["transformation_id"])
            if t["class"] not in CLASS_FAMILY:                             # an undefined class is never mapped to a family by default
                raise IntegrityFailure("GRAPH", InvalidSubtype.CORRUPT, "UNDEFINED_TRANSFORMATION_CLASS", cls=t["class"])
            fams.add(CLASS_FAMILY[t["class"]].value)
    flags = {}
    for e in inp["family_evidence"]:
        if e["represented"]: continue
        flags[e["family"]] = {"POSITIVE_REACHABLE_ATTEMPTABLE": GapFlag.KNOWN_GAP_GRAPH, "REACHABILITY_UNRESOLVED": GapFlag.UNKNOWN,
                              "SHOWN_UNAVAILABLE": GapFlag.EVIDENCED_UNREACHABLE}[e["evidence"]].value
    return {"seed_transformations": seeds, "seed_objectives": [], "attemptability": att, "gap_flags": flags,
            "families_present": sorted(fams), "objective_created_edges": [], "invented_edges": []}


# ---------------------------------------------------------------------------------------------- Π
_REGIME_FAMILIES = {Regime.Mission: {Family.CONTINUATION, Family.LOCAL_ADJUSTMENT, Family.STRUCTURAL_SHIFT},
                    Regime.Stabilization: {Family.CONTINUATION, Family.LOCAL_ADJUSTMENT, Family.STRUCTURAL_SHIFT},
                    Regime.Survival: {Family.CONTINUATION, Family.LOCAL_ADJUSTMENT, Family.STRUCTURAL_SHIFT, Family.EMERGENCY_OR_ESCAPE},
                    Regime.Existential: set(Family)}

_ALL_CC = [c.value for c in ConditionalClass]
_ORDER = [Regime.Mission, Regime.Stabilization, Regime.Survival, Regime.Existential]

def class_map(inp, stage):
    """The declared map relaxable_classes_by_regime (Symbol Table §4D draft 9; Constraint System §8 draft 4), read once per
    stage. Absent: Mission, Stabilization and Survival relax no class; Existential relaxes every conditional class. A declared
    map that relaxes in Mission, breaks the nesting, omits a class from Existential or names an undefined class is INVALID
    (CORRUPT; kind PROFILE_CONSTRAINT, a declared-profile constraint). A regime missing from a declared map relaxes nothing,
    except Existential, which the owner fixes as complete."""
    m = inp.get("relaxable_classes_by_regime", None)                   # owner-optional declared-profile entry
    eff = {Regime.Mission.value: [], Regime.Stabilization.value: [], Regime.Survival.value: [], Regime.Existential.value: list(_ALL_CC)}
    if m is None: return eff
    for r, cls in m.items():
        bad = [c for c in cls if c not in _ALL_CC]
        if bad: raise IntegrityFailure(stage, InvalidSubtype.CORRUPT, "INVALID_FIELD_VALUE", field=f"relaxable_classes_by_regime.{r}", value=repr(bad)[:80])
        eff[r] = list(cls)
    def fail(why): raise IntegrityFailure(stage, InvalidSubtype.CORRUPT, "PROFILE_CONSTRAINT", field="relaxable_classes_by_regime", rule=why)
    if eff[Regime.Mission.value]: fail("Mission relaxes no class")
    if set(eff[Regime.Existential.value]) != set(_ALL_CC): fail("Existential relaxes every conditional class")
    for lo, hi in zip(_ORDER, _ORDER[1:]):
        if not set(eff[lo.value]) <= set(eff[hi.value]): fail(f"{lo.value} ⊆ {hi.value}")
    return eff

def relaxation_permitted(regime: Regime, cls: str, eff, stage: str):
    """Constraint System §8 draft 4: the regime permits relaxing cls iff cls is in the effective class set for the regime
    (class_map). The class is one of the four conditional classes (§4) before any regime rule applies (P3E6-01)."""
    if cls not in _ALL_CC:
        raise IntegrityFailure(stage, InvalidSubtype.CORRUPT, "INVALID_FIELD_VALUE", field="conditional class", value=repr(cls)[:80])
    return cls in eff[regime.value]


@cite("Π v0.10 §§2, 6, 6A, 7, 8, 9")
def pi(inp):
    """Candidate construction from snapshot inputs and recorded prior-cycle triggers only. The current cycle's
    results, the Constraint System's soft classification, raw memory and coverage requests are never read."""
    inp = strict(inp, "PI")
    regime = Regime(inp["regime"]); G = inp["G"]
    mem = G["members"]
    prec = [d for d, b in mem.items() if GBasis.PRECAUTIONARY.value in b]
    acute = [d for d, b in mem.items() if GBasis.ACUTE.value in b or GBasis.BREACHED.value in b]
    unres_dep = G["unresolved_dependencies"]
    prior = inp["prior_triggers"]
    unattributed = "UNATTRIBUTED_ACUTE_THREAT" in inp["R_basis"]
    cc = {c["c"]: c for c in inp["conditional_constraints"]}
    eff = class_map(inp, "PI")                                           # Π §6A draft 7 reads the declared map
    governing_condition = bool(acute) or regime.rank >= Regime.Survival.rank
    prior_failure = any(p["type"] in ("PRIOR_FALLBACK_SELECTION", "PRIOR_ALL_INADEQUATE", "PRIOR_REPEATED_FAILURE") for p in prior)
    info_targets = set(prec) | set(unres_dep) | {p["target"] for p in prior if p["type"] == "INFO_SEEKING"}
    allowed = set(_REGIME_FAMILIES[regime])
    if info_targets or unattributed: allowed.add(Family.INFORMATION_SEEKING)
    if acute or unattributed: allowed.add(Family.EMERGENCY_OR_ESCAPE)
    cands, used, constructible, blocked, viol, dev = [], [], [], [], [], []
    cont_seed = False
    for s in inp["seeds"]:
        fam = Family(s["family"])
        if s["attemptability"] == "NOT_ATTEMPTABLE": continue
        if s["activation_conditional"] is not None:                      # GOVERNING_CONDITION, or null
            if not (governing_condition or prior_failure):
                blocked.append(s["seed_id"]); continue
            constructible.append(s["seed_id"]); allowed_here = True
        else:
            allowed_here = fam in allowed
        if fam is Family.INFORMATION_SEEKING and not (set(s["addresses"]) & info_targets or unattributed or regime is Regime.Existential):
            allowed_here = False
        if not allowed_here: continue
        if s["violates"] is not None:
            if s["violates"] not in cc:                                  # Π §6A: only a DECLARED conditional constraint (P3E4-04)
                raise IntegrityFailure("PI", InvalidSubtype.CORRUPT, "VIOLATED_CONSTRAINT_NOT_DECLARED", seed=s["seed_id"], constraint=s["violates"])
            c = cc[s["violates"]]
            if not relaxation_permitted(regime, c["class"], eff, "PI"): continue           # Π §6A: only where the regime permits it
            viol.append({"seed": s["seed_id"], "violates": s["violates"], "records_violation": True})
        if fam is Family.CONTINUATION: cont_seed = True
        if s["kind"] == "development": dev.append(s["seed_id"])
        used.append(s["seed_id"])
        cands.append({"id": s["seed_id"], "family": fam.value, "addresses": s["addresses"], "violates": s["violates"]})
    if not cont_seed:          # mandatory continuation family (§6), constructed with or without a seed
        cands.insert(0, {"id": "continuation", "family": Family.CONTINUATION.value, "addresses": [], "violates": None})
    return {"candidates": cands, "families": sorted({c["family"] for c in cands}), "seeds_used": used,
            "constructible": constructible, "activation_blocked": blocked, "development_candidates": dev,
            "violating_candidates": viol, "trigger_sources": sorted({p["source"] for p in prior}),
            "continuation_constructed_without_seed": not cont_seed, "current_cycle_results_read": False, "raw_memory_read": False}


# ---------------------------------------------------------------------------------------------- Π Completeness
@cite("Π Completeness v0.6 §§4–9")
def pi_completeness(inp):
    inp = strict(inp, "PI_COMPLETENESS")
    regime = Regime(inp["regime"]); sub = Substrate(inp["substrate"])                         # never assumed CLEAN (P3E3-08)
    removed = set(inp["contamination_removed_families"])
    built = {c["family_id"] for c in inp["candidates"]}
    est, pot, req = [], [], None
    eff = class_map(inp, "PI_COMPLETENESS")                              # read only to check Π against Π §6A
    for c in inp["candidates"]:
        if c["stop_binding"] == "UNDECIDED":                             # §§4, 9 draft 6 (OB1-11): an undecided stop binding is an
            est.append(("PI", c["family_id"])); req = req or "STOP_BINDING"   # established omission attributed to Π
            continue
        if c["hold_exit_field"] == "MISSING":
            est.append(("PI", c["family_id"])); req = req or "HOLD_EXIT_FIELD"
    if not any(c["family"] == Family.CONTINUATION.value for c in inp["candidates"]):
        est.append(("PI", "continuation")); req = "CONTINUATION"
    for f in inp["families"]:
        fid = f["family_id"]
        if fid in built: continue
        if f["violates"] is not None and not relaxation_permitted(regime, _req(f, "violates_class", "PI_COMPLETENESS"), eff, "PI_COMPLETENESS"):
            continue
        mat = _req(f, "material", "PI_COMPLETENESS")
        if not _req(f, "in_substrate", "PI_COMPLETENESS"):
            if f["known_gap_graph"] or fid in removed:
                if mat == "TRUE": est.append(("GRAPH", fid))
                elif mat == "UNRESOLVED": pot.append(fid)
            continue
        att = f["attemptability"]
        if att == "NOT_ATTEMPTABLE" or mat == "FALSE": continue
        if att == "ATTEMPTABLE" and mat == "TRUE":
            est.append(("PI", fid))
            if req is None:
                req = "MISSION_DEVELOPMENT" if regime is Regime.Mission and f["kind"] == "development" else "REGIME_FAMILY"
        else:
            pot.append(fid)
    qualified = sub is not Substrate.CLEAN and not removed
    out = {"substrate": sub.value, "omitted_established": [fid for _, fid in est], "omitted_potential": pot, "flags": [], "triggers": [],
           "graph_materiality_claim_used": False}
    if est:
        graph_attr = any(a == "GRAPH" for a, _ in est)
        out["attribution"] = "GRAPH" if graph_attr else "PI"
        out["route"] = "REBUILD_GRAPH" if graph_attr else "REBUILD_PI"
        if req: out["requirement"] = req
        if qualified:
            out["outcome"] = PiCOutcome.LAYERED.value
            out["components"] = [f"ESTABLISHED_OMISSION:{out['attribution']}", PiCOutcome.QUALIFIED_SUBSTRATE.value]
            out["flags"].append("SUBSTRATE_QUALIFIED")
        else:
            out["outcome"] = PiCOutcome.ESTABLISHED_OMISSION.value
        return out
    if pot or qualified:
        out["flags"].append("SUBSTRATE_QUALIFIED"); out["route"] = "PROCEED"
        out["triggers"] = [f"INFO_SEEKING:{fid}" for fid in pot]
        out["outcome"] = (PiCOutcome.POTENTIAL_OMISSION if pot else PiCOutcome.QUALIFIED_SUBSTRATE).value
        return out
    out.update({"outcome": PiCOutcome.PASS.value, "route": "PROCEED"})
    return out


# ---------------------------------------------------------------------------------------------- Constraint System
@cite("Constraint System v0.8 §§3–5, 8–10")
def constraints(inp):
    """Feasibility only. Never creates a candidate; soft constraints never remove; no downstream result is read."""
    inp = strict(inp, "CONSTRAINTS")
    regime = Regime(inp["regime"]); relax = class_map(inp, "CONSTRAINTS")
    valid, removed, flags = [], {}, {}
    for c in inp["candidates"]:
        if c["continuation_member"] == "WAIT":                           # §5 draft 4 (OB1-R3): constraints filter acts; waiting performs
            valid.append(c["id"])                                        # none, so it is never removed. Its breaches are consequences
            br = list(c["hard_violations"]) + [v["c"] for v in c["conditional_violations"]]   # projected on its branches
            if br: flags[c["id"]] = [f"WAIT_CONSEQUENCE:{x}" for x in br]
            continue
        if c["hard_violations"]: removed[c["id"]] = "HARD_CONSTRAINT"; continue
        if not _req(c, "otherwise_executable", "CONSTRAINTS"): removed[c["id"]] = "NOT_EXECUTABLE"; continue
        why = None
        for v in c["conditional_violations"]:
            if not _req(v, "genuinely_conditional", "CONSTRAINTS"): why = "NOT_GENUINELY_CONDITIONAL"; break
            if not relaxation_permitted(regime, v["class"], relax, "CONSTRAINTS"): why = "REGIME_DOES_NOT_PERMIT"; break
            flags.setdefault(c["id"], []).append(f"VIOLATES:{v['c']}")
        if why: removed[c["id"]] = why; flags.pop(c["id"], None); continue
        valid.append(c["id"])
    if not valid:                                                        # §5: never empty in a valid decision situation
        raise IntegrityFailure("CONSTRAINTS", InvalidSubtype.CORRUPT, "EMPTY_VALID_SET", removed=removed,
                               extra_output={"rebuild_from": "CONSTRAINTS"})
    return {"valid": valid, "removed": removed, "flags": flags, "created": [], "downstream_read": False}


# ---------------------------------------------------------------------------------------------- Domain Framing
REQ_FIELDS = ("purpose", "request_id", "snapshot_id", "unit", "policy", "feasible_set_id", "preliminary_domain", "lineage",
              "conditioning", "model", "L_P", "evidence_method")
PIPE = ["PHI", "H", "G", "R", "GRAPH", "PI", "PI_COMPLETENESS", "CONSTRAINTS", "FRAMING"]

@cite("Domain Framing v0.7 §§5–12", "Shared Projection Service v1.3 §10", "Master Architecture v1.6 §6")
def framing(inp):
    inp = strict(inp, "FRAMING")
    if not inp["snapshot_ok"]: raise IntegrityFailure("FRAMING", InvalidSubtype.CORRUPT, "FRAMING_INPUT_BINDING")
    for rq in inp["framing_requests"]:
        # every field is read through the strict record, so present values are checked (P3E6-04); absence, null or empty is
        # the request-contract failure (Shared Projection Service §10 item 4)
        miss = [f for f in REQ_FIELDS if f not in rq or rq[f] is None or rq[f] == "" or rq[f] == {}]
        if miss: raise IntegrityFailure("FRAMING", InvalidSubtype.MISSING_REQUIRED_INPUT, "FRAMING_REQUEST_FIELDS_MISSING", missing=miss, request=rq["request_id"] if "request_id" in rq else None)
    ev = inp["upstream_evidence"]
    doms = inp["domains"]
    out = {"requests_valid": True, "changed_owner_records": [], "framing_edited_owner_record": False}
    if ev["owner_revision_needed"] or ev["graph_omission_revealed"] or ev["substitute_class_change_material"]:
        if ev["owner_revision_needed"]:
            kind = _req(ev, "revision_kind", "FRAMING")                  # stated whenever an owner revision is needed
            if kind not in ("THRESHOLD_APPLICABILITY", "PREDICATE", "CARE_RELATION_APPLICABILITY", "OWNER", "FUNCTION", "RECOVERY_DEPENDENCY"):
                raise IntegrityFailure("FRAMING", InvalidSubtype.CORRUPT, "INVALID_FIELD_VALUE", field="upstream_evidence.revision_kind")
            # §11 draft 5 (OB1-07, OB1-R1): every owner-record revision here can change D_i(t) or a domain's record, which Φ and
            # H read (Φ §5; H §§2, 3, 9): the rebuild starts at Φ. A persisting defect is STALE_REVISION (OB1-07a).
            start = "PHI"; sub, gap = "STALE_REVISION", None
        elif ev["graph_omission_revealed"]:
            start = "GRAPH"; sub, gap = "ESTABLISHED_OMISSION", None    # a persisting Graph omission (CE-20; §11 draft 5)
        else:
            start = "GRAPH"                                              # substitute class alone: its first reader (§11 draft 5)
            out["changed_substitute_class"] = True
            sub, gap = None, "FRAMING_REBUILD_SUBTYPE"                   # still open in the owner text, as agreed
        out.update({"disposition": {d["id"]: Disposition.REBUILD_REQUESTED.value for d in doms}, "rebuild_from": start,
                    "recompute": PIPE[PIPE.index(start):], "rebuild_subtype": sub, "rebuild_gap_topic": gap})
        out["route"] = "REBUILD" if inp["token_available"] else "NO_SELECTION_INVALID_INPUT"
        return out
    disp, frame = {}, {}
    for d in doms:
        subs = [s for s in inp["substitutes"] if s["domain"] == d["id"]]
        good = lambda s: all(s[k] for k in ("threshold_preservation", "reachability", "sustainability", "no_hidden_collapse"))
        est = [s["id"] for s in subs if s["reply"] == "SUPPORTED_LOCAL" and good(s)]
        unres = [s["id"] for s in subs if s["reply"] == "FRAMING_EVIDENCE_UNRESOLVED"]
        notp = [s["id"] for s in subs if s["reply"] == "NOT_PRESERVING_LOCAL" or (s["reply"] == "SUPPORTED_LOCAL" and not good(s))]
        removed = [x for x in notp if x in d["preliminary_counted_substitutes"]]
        # §11 draft 5 (OB1-08, OB1-R2): the disposition follows from the combined result
        if d["mechanism_nonsubstitutable"]: x = Disposition.CONFIRMED
        elif est and removed: x = Disposition.REFRAMED
        elif est: x = Disposition.EXPANDED
        elif removed: x = Disposition.NARROWED
        elif unres: x = Disposition.FRAMED_WITHOUT_UNTESTED_SUBSTITUTE
        else: x = Disposition.CONFIRMED
        disp[d["id"]] = x.value
        frame[d["id"]] = {"qualified_substitutes": est, "unresolved_substitutes": unres, "excluded_substitutes": notp,
                          "removed_substitutes": removed, "other_substitutes_denied": False}
    out.update({"disposition": disp, "frame": frame, "route": "LOCK", "rebuilds_used": 0})
    return out


# ---------------------------------------------------------------------------------------------- Governing-Critical Structure
@cite("Governing-Critical Structure v0.6 §§4–6")
def crit(inp):
    inp = strict(inp, "CRIT")
    if inp["G_empty"]:
        return {"D_crit": [], "D_crit_type": "NO_GOVERNING_DOMAINS", "crit": {}, "provisional": not (inp["pi_completeness_passed"] and inp["frame_locked"])}
    members = inp["members"]
    res, rec, crit_for = {}, {}, {}
    for s in inp["structures"]:
        per = {}
        for b, c in s["branches"].items():
            if _req(c, "evidence", "CRIT") != "OK" or c["bypass"] == "UNRESOLVED": per[b] = CritBranch.UNRESOLVED_ON_BRANCH
            elif (c["direct_governance"] or c["recovery_necessity"] or c["near_term_indispensability"]) and c["bypass"] == "NONE":
                per[b] = CritBranch.CRITICAL_ON_BRANCH
            else: per[b] = CritBranch.NOT_CRITICAL_ON_BRANCH
        vals = set(per.values())
        if vals == {CritBranch.CRITICAL_ON_BRANCH}: x = Crit.CRITICAL
        elif vals == {CritBranch.NOT_CRITICAL_ON_BRANCH}: x = Crit.NOT_CRITICAL
        elif CritBranch.CRITICAL_ON_BRANCH in vals and CritBranch.NOT_CRITICAL_ON_BRANCH in vals: x = Crit.BRANCH_DEPENDENT
        else: x = Crit.UNRESOLVED
        res[s["id"]] = x.value; rec[s["id"]] = {b: v.value for b, v in per.items()}
        doms = sorted({d for c in s["branches"].values() for k in ("direct_governance", "recovery_necessity", "near_term_indispensability") for d in c[k]})
        crit_for[s["id"]] = [{"member": d, "basis": members[d]} for d in doms]
    return {"crit": res, "branch_record": rec, "critical_for": crit_for, "D_crit": [k for k, v in res.items() if v == Crit.CRITICAL.value],
            "provisional": not (inp["pi_completeness_passed"] and inp["frame_locked"])}


# ---------------------------------------------------------------------------------------------- objective support
@cite("Actor Purpose and Objective Interface v0.3 §7A")
def objectives(inp):
    """CS(π): SUPPORTS on every retained branch; US(π): SUPPORTS or UNRESOLVED on every branch. Exports only."""
    inp = strict(inp, "OBJECTIVES")
    act = [o["id"] for o in inp["objectives"] if o["active"]]
    out = {}
    for c, brs in inp["resp"].items():
        # Branch data is invariant within this invocation. Keep the strict read,
        # but validate/materialize it once rather than for every objective.
        # With no active objectives, preserve the original absence of reads.
        branches = tuple(brs.values()) if act else ()
        cs = [o for o in act if all(b[o] == Resp.SUPPORTS.value for b in branches)]
        us = [o for o in act if all(b[o] in (Resp.SUPPORTS.value, Resp.UNRESOLVED.value) for b in branches)]
        out[c] = {"CS": cs, "US": us}
    return out
