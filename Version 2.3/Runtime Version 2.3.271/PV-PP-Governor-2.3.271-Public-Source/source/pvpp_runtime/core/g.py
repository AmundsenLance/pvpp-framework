"""Governing Domain Identification Operator G v0.8 (§§2–8)."""
from .common import req as _req
from .common import strict
from .types import (GBasis, GResult, HStatus, Severity, Route, EvidenceStatus, DependencyKind, RecoveryDependency,
                    IntegrityFailure, InvalidSubtype, num, cite)

BASIS_ORDER = [GBasis.BREACHED, GBasis.ACUTE, GBasis.EARLIEST_FINITE, GBasis.PRECAUTIONARY, GBasis.DEPENDENCY_CLOSURE]


@cite("G v0.8 §2", "Symbol Table v0.7 §4B (two relation types; inclusion by reference)", "Typed Relational Memory §6A rule 3",
      "Governance Binding v0.1 §4 (care exclusion at B1)")
def eligibility(inp):
    """Eligible universe from own domains, EVIDENCED care relations and EVIDENCED recovery dependencies. Claims by
    identification, remembered dependence or raw relational memory are not routes and are ignored."""
    deps = {d["id"]: d for d in inp["dependencies"]}
    excluded = set(inp["gb_excluded_care_relations"])
    unit = inp["unit_id"]
    # §8: a foreign domain present without an evidenced route is INVALID. A domain claimed as the agent's own but owned by
    # another unit has no route at all, so it never enters D_i(t) as an own domain (ChatGPT P3S-05). A foreign domain that
    # claims a care or dependency route whose evidence fails is non-qualification (§2; Typed Relational Memory §6A rule 3),
    # carried with an information-seeking trigger, never an integrity failure (§8, unresolved evidence).
    bad = sorted({d["id"] for d in inp["domains"] if d["route"] == "OWN" and d["owner"] != unit})
    if bad: raise IntegrityFailure("G", InvalidSubtype.CORRUPT, "FOREIGN_WITHOUT_ROUTE", domains=bad, unit=unit)
    own_ids = {d["id"] for d in inp["domains"] if d["route"] == "OWN"}
    elig, routes, owner, triggers = [], {}, {}, []
    for d in inp["domains"]:
        did, r = d["id"], d["route"]
        ok = False
        if r == "OWN":
            ok = True
        elif r == "CARE_RELATION":
            st = d["care_status"]
            if st == "EVIDENCED" and d["care_relation"] not in excluded:
                ok = True
            elif st in ("DECLARED_UNCORROBORATED", "UNRESOLVED"):
                triggers.append(f"INFO_SEEKING:{d['care_relation']}")
        elif r == "DEPENDENCY_TO_OWN_DOMAIN":
            if d["dependency_id"] not in deps:                            # a dangling reference is inconsistent input, not absence of evidence
                raise IntegrityFailure("G", InvalidSubtype.CORRUPT, "DANGLING_DEPENDENCY_REFERENCE", domain=did, dependency=d["dependency_id"])
            rec = deps[d["dependency_id"]]
            if rec["supporting"] != did:                                  # the record referenced is about another domain: an
                raise IntegrityFailure("G", InvalidSubtype.CORRUPT, "CONTRADICTORY_RECORDS", domain=did,   # inconsistent reference
                                       dependency=d["dependency_id"], record_supporting=rec["supporting"])
            # a consistent record that is unevidenced, or whose dependent is not an own domain, is nonqualification (no route)
            ok = rec["evidence_status"] == "EVIDENCED" and rec["dependent"] in own_ids
        if ok and did not in routes:
            elig.append(did); routes[did] = r; owner[did] = d["owner"]
    return elig, routes, owner, triggers


def _lb_ub(e):
    st = e["status"]
    if st == HStatus.EXACT_FINITE.value:
        ub = num(e["ub"])
        return (0 if e["unresolved_branch_could_cross_earlier"] else ub), ub
    if st == HStatus.RIGHT_CENSORED.value: return num(e["bound"]), None
    if st == HStatus.UNBOUNDED_UNDER_STATED_ASSUMPTIONS.value: return num(e["covers_until"]), None
    if st == HStatus.UNRESOLVED.value: return 0, None                     # never ignored numerically (§5.1)
    if st == HStatus.BREACHED_AT_SNAPSHOT.value: return None, None
    raise IntegrityFailure("G", InvalidSubtype.CORRUPT, "UNDEFINED_ENVELOPE_STATUS", status=st)


def _bound_enc(e):
    st = e["status"]
    key = {HStatus.EXACT_FINITE.value: "ub", HStatus.RIGHT_CENSORED.value: "bound",
           HStatus.UNBOUNDED_UNDER_STATED_ASSUMPTIONS.value: "covers_until"}.get(st)
    v = e[key] if key else None
    return [st, v] if v is not None else [st]


@cite("G v0.8 §§4–8")
def g(inp: dict) -> dict:
    inp = strict(inp, "G")
    elig, routes, owner, triggers = eligibility(inp)
    eu = inp.get("eligible_universe", None)                               # owner-optional fixture assertion (FIXTURE)
    if eu is not None:
        bad = [d for d in eu if d not in elig]
        if bad: raise IntegrityFailure("G", InvalidSubtype.CORRUPT, "FOREIGN_WITHOUT_ROUTE", domains=bad)
    adt = inp.get("agent_defined_thresholds", {})                         # owner-optional hostile-input map (P3V-03)
    for did in adt:
        if routes.get(did) not in (None, "OWN"):
            raise IntegrityFailure("G", InvalidSubtype.CORRUPT, "CONTRADICTORY_RECORDS", domain=did)
    H = inp["h"]
    for did in elig:
        if did not in H: raise IntegrityFailure("G", InvalidSubtype.MISSING_REQUIRED_INPUT, "MISSING_H_RECORD", domain=did)
        if not H[did]["rev_ok"]: raise IntegrityFailure("G", InvalidSubtype.STALE_REVISION, "STALE_H_REVISION", domain=did)
        if not H[did]["snapshot_ok"]: raise IntegrityFailure("G", InvalidSubtype.CORRUPT, "SNAPSHOT_MISMATCH", domain=did)
    window = num(inp["window"])
    lb, ub = {}, {}
    for did in elig:
        lb[did], ub[did] = _lb_ub(H[did])
    members = {}
    def add(d, b): members.setdefault(d, set()).add(b)
    sev = inp["severity"]
    named = {n for i in inp["interruptions"] if _req(i, "qualified", "G") for n in i["names"]}
    for did in elig:                                                       # §5.2 items 1–2
        if H[did]["status"] == HStatus.BREACHED_AT_SNAPSHOT.value: add(did, GBasis.BREACHED)
        if sev[did] in (Severity.SURVIVAL.value, Severity.EXISTENTIAL.value) or did in named: add(did, GBasis.ACUTE)
    exact = [ub[d] for d in elig if ub[d] is not None and H[d]["status"] != HStatus.BREACHED_AT_SNAPSHOT.value]
    h_E = min(exact) if exact else None
    W = h_E if h_E is not None else window
    for did in elig:                                                       # §5.2 items 3–4
        if h_E is not None and ub[did] is not None and ub[did] == h_E:
            add(did, GBasis.EARLIEST_FINITE)
        elif lb[did] is not None and lb[did] < W:
            add(did, GBasis.PRECAUTIONARY)
    deps = [RecoveryDependency(r["id"], r["dependent"], r["supporting"], DependencyKind(r["kind"]), EvidenceStatus(r["evidence_status"]))
            for r in inp["dependencies"]]
    unresolved = []
    changed = True
    while changed:                                                         # §5.3 closure over recorded relations only
        changed = False
        for r in deps:
            if r.dependent_domain_ref in members and r.drives_closure and r.supporting_domain_ref in elig:
                if GBasis.DEPENDENCY_CLOSURE not in members.get(r.supporting_domain_ref, set()):
                    add(r.supporting_domain_ref, GBasis.DEPENDENCY_CLOSURE); changed = True
    for r in deps:
        if r.dependent_domain_ref in members and r.evidence_status is EvidenceStatus.UNRESOLVED and r.dependency_id not in unresolved:
            unresolved.append(r.dependency_id); triggers.append(f"INFO_SEEKING:{r.dependency_id}")
    mem = {d: [b.value for b in BASIS_ORDER if b in bs] for d, bs in members.items()}
    return {"result": (GResult.NONEMPTY if mem else GResult.EMPTY_NO_FINITE_THREAT_IN_WINDOW).value,
            "eligible": elig, "domain_routes": routes, "domain_owner": owner, "members": mem,
            "certified": {d: GBasis.PRECAUTIONARY.value not in b for d, b in mem.items()},
            "h_E": h_E, "lb": lb, "ub": ub, "window": window,
            "domain_bounds": {d: _bound_enc(H[d]) for d in elig}, "unresolved_dependencies": unresolved,
            "triggers": triggers, "flags": [], "all_bases": sorted({b for bs in mem.values() for b in bs}),
            "binding_diagnostic_used": False, "interruptions": inp["interruptions"],
            "h_revision": inp["h_revision"]}                                    # the H revision this G was built on (ℛ currency check)


@cite("G v0.8 §5.3 item 4", "Symbol Table v0.7 §4B")
def g_late_dependency(inp):
    """A dependency discovered later in the cycle never changes this cycle's G; one showing a snapshot record wrong
    in a decision-material way is an integrity failure."""
    inp = strict(inp, "G")
    gout = g(inp["G"])
    nxt = []
    for x in inp["discovered"]:
        if x["contradicts_snapshot_record"] is not None and _req(x, "decision_material", "G"):
            raise IntegrityFailure("G", InvalidSubtype.CORRUPT, "SNAPSHOT_RECORD_WRONG", record=x["contradicts_snapshot_record"])
        if x["record"] is not None: nxt.append(x["record"]["id"])
    return {"G_changed": False, "members": gout["members"], "next_snapshot_records": nxt}
