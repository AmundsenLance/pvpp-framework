"""Collapse Horizon Operator H v1.9 — baseline horizons, typed statuses, envelope (§§3–9)."""
from fractions import Fraction
from .common import req as _req
from .common import strict
from .types import HStatus, InvalidSubtype, IntegrityFailure, num, cite



def _qualified_path(b, d, inp, threshold, window):
    """RD-243-01: validate declared discrete solver evidence; derive, never accept, a censor endpoint.

    Evidence/model completeness is a host qualification assertion, not authenticated world truth.
    Unknown tail evidence remains in the input journal. No branch is removed or rewritten.
    """
    q = b.get("qualified_path")
    if q is None:
        if b["evidence"] == "PREFIX_QUALIFIED":
            raise IntegrityFailure("H", InvalidSubtype.CORRUPT, "CONTRADICTORY_RECORDS", reason="PREFIX_PATH_REQUIRED")
        return None

    def bad(reason="CONTRADICTORY_QUALIFIED_PATH", subtype=InvalidSubtype.CORRUPT):
        raise IntegrityFailure("H", subtype, "CONTRADICTORY_RECORDS", reason=reason, domain=d["id"], branch=b["id"])

    if b["evidence"] != "PREFIX_QUALIFIED":
        bad("PREFIX_MARKER_REQUIRED")
    if b["model"] != "SOLVER" or not b["solver_valid"]:
        bad("PREFIX_REQUIRES_QUALIFIED_SOLVER")
    if (q["domain_id"] != d["id"] or q["branch_id"] != b["id"] or
        q["snapshot_id"] != _req(inp, "snapshot_id", "H") or q["source"] != d["source"]):
        bad("QUALIFIED_PATH_IDENTITY_MISMATCH")
    if (q["domain_revision"] != d["rev"] or q["threshold_revision"] != d["threshold_rev"] or
        q["h_revision"] != inp["revision"]):
        bad("STALE_QUALIFIED_PATH", InvalidSubtype.STALE_REVISION)
    # Read required provenance even on direct-owner calls (entry schema also enforces it).
    for name in ("model_id", "model_revision", "continuation_id"):
        _req(q, name, "H")
    if num(q["window"]) != window or not q["complete"]:
        bad("INCOMPLETE_QUALIFIED_PATH")
    step = num(q["sample_step"])
    if step <= 0 or (window / step).denominator != 1:
        bad("INVALID_QUALIFIED_PATH_GRID")
    groups, seen, previous = {}, set(), None
    for sample in q["samples"]:
        t = num(sample["time"])
        if t < 0 or t > window or (t / step).denominator != 1 or (previous is not None and t < previous):
            bad("INVALID_QUALIFIED_PATH_ORDER")
        if sample["id"] in seen:
            bad("DUPLICATE_QUALIFIED_SAMPLE")
        seen.add(sample["id"]); previous = t
        if not sample["evidence_refs"]:
            bad("MISSING_QUALIFIED_SAMPLE_EVIDENCE")
        if (t == 0) != (sample["phase"] == "SNAPSHOT"):
            bad("QUALIFIED_SNAPSHOT_MISMATCH")
        groups.setdefault(t, []).append(sample)
    # No iteration proportional to an untrusted window: sample cardinality bounds the grid.
    count = (window / step).numerator
    if len(groups) != count + 1 or 0 not in groups or len(groups[0]) != 1:
        bad("INCOMPLETE_QUALIFIED_PATH_GRID")
    for t, samples in groups.items():
        if t and samples[-1]["phase"] != "BOUNDARY":
            bad("MISSING_QUALIFIED_BOUNDARY")
        phases = [s["phase"] for s in samples]
        ranks = {"SNAPSHOT":0, "ATOMIC":1, "AFTER_REALIZATION":2, "BOUNDARY":3}
        if phases != sorted(phases, key=ranks.__getitem__):
            bad("INVALID_QUALIFIED_PHASE_ORDER")
    initial = groups[0][0]["status"]
    breached = b["outside_region_at_snapshot"] if threshold is None else num(b["reserve"]) <= threshold
    if (initial == "OUT") != breached and initial != "UNRESOLVED":
        bad("QUALIFIED_SNAPSHOT_CONTRADICTION")
    if breached:
        return (HStatus.BREACHED_AT_SNAPSHOT, None)
    if initial != "IN":
        return (HStatus.UNRESOLVED, None)
    crossing = b["solver_crossing"]
    finite = crossing is not None and crossing != "NO_CROSSING"
    crossing = num(crossing) if finite else None
    last_in = Fraction(0)
    for t, samples in groups.items():
        statuses = [s["status"] for s in samples]
        if "UNRESOLVED" in statuses:
            # An unresolved sample at/before an asserted later crossing cannot certify it.
            if finite or any(s["status"] == "OUT" for later, ss in groups.items() if later >= t for s in ss):
                return (HStatus.UNRESOLVED, None)
            return (HStatus.UNRESOLVED, None) if last_in == 0 else (HStatus.RIGHT_CENSORED, last_in)
        if "OUT" in statuses:
            if not finite or crossing != t or not b["window_supports_crossing"]:
                bad("UNQUALIFIED_PATH_CROSSING")
            return (HStatus.EXACT_FINITE, crossing)
        last_in = t
    if finite and crossing <= window:
        bad("QUALIFIED_PATH_CROSSING_CONTRADICTION")
    return (HStatus.RIGHT_CENSORED, window)


def _branch(b: dict, threshold, window: Fraction, qualified=None):
    """One continuation branch → (status, value). Never manufactures a time (§§4, 6). threshold None: the domain is defined by a
    predicate over a region (§3); H estimates first exit from the viable region with a qualified solver, and the reserve
    arithmetic of §4 does not apply (ChatGPT P3S-09)."""
    if _req(b, "evidence", "H") not in ("OK", "PREFIX_QUALIFIED") or b["model"] == "NONE":
        return (HStatus.UNRESOLVED, None)
    if threshold is None:
        if b["outside_region_at_snapshot"]:
            return (HStatus.BREACHED_AT_SNAPSHOT, None)         # §5: already outside the viable region at the snapshot
    else:
        delta = num(b["reserve"]) - threshold                   # §3: Δ = r − θ
        if delta <= 0:
            return (HStatus.BREACHED_AT_SNAPSHOT, None)         # §5: takes priority over any prediction
    if qualified is not None:
        return qualified
    if b["model"] == "SOLVER":
        c = b["solver_crossing"]
        if c is None or c == "NO_CROSSING" or num(c) > window:
            return (HStatus.RIGHT_CENSORED, window)
        return (HStatus.EXACT_FINITE, num(c))
    rate = b["rate"]
    if rate is None:
        return (HStatus.UNRESOLVED, None)
    rate = num(rate)
    if rate < 0:                                               # depletion: d = −ṙ > 0, T = Δ / d (§4)
        t = delta / (-rate)
        if t > window:
            return (HStatus.RIGHT_CENSORED, window)
        if not _req(b, "window_supports_crossing", "H"):          # positive qualification (P3E2-16)
            return (HStatus.UNRESOLVED, None)                  # exact only if model and window support it
        return (HStatus.EXACT_FINITE, t)
    u = b["unbounded_justified_until"]                     # ṙ ≥ 0: censored, or unbounded where justified (§6)
    if u is not None:
        return (HStatus.UNBOUNDED_UNDER_STATED_ASSUMPTIONS, num(u))
    return (HStatus.RIGHT_CENSORED, window)


def _enc(st, v):
    return {HStatus.EXACT_FINITE: lambda: ["EXACT", v], HStatus.RIGHT_CENSORED: lambda: ["CENSORED", v],
            HStatus.UNBOUNDED_UNDER_STATED_ASSUMPTIONS: lambda: ["UNBOUNDED", v], HStatus.UNRESOLVED: lambda: ["UNRESOLVED"],
            HStatus.BREACHED_AT_SNAPSHOT: lambda: ["BREACHED"]}[st]()


@cite("H v1.9 §7 (envelope: worst retained branch, censor-aware)", "G v0.8 §5.1", "Fixture Schema §9 item 1")
def envelope(branches):
    sts = [s for s, _ in branches]
    if HStatus.BREACHED_AT_SNAPSHOT in sts:
        return {"status": HStatus.BREACHED_AT_SNAPSHOT.value, "ub": None, "unresolved_branch_could_cross_earlier": False}
    ex = [v for s, v in branches if s is HStatus.EXACT_FINITE]
    unres = HStatus.UNRESOLVED in sts
    if ex:
        # RD-245-01 (RR-244-U1): neither censor nor conditional coverage k < exact rules out an earlier exit.
        shorter = any(s in (HStatus.RIGHT_CENSORED, HStatus.UNBOUNDED_UNDER_STATED_ASSUMPTIONS) and v < min(ex) for s, v in branches)
        return {"status": HStatus.EXACT_FINITE.value, "ub": min(ex), "unresolved_branch_could_cross_earlier": unres or shorter}
    if unres:
        return {"status": HStatus.UNRESOLVED.value, "ub": None, "unresolved_branch_could_cross_earlier": True}
    cen = [v for s, v in branches if s is HStatus.RIGHT_CENSORED]
    unb = [v for s, v in branches if s is HStatus.UNBOUNDED_UNDER_STATED_ASSUMPTIONS]
    # RD-246-01 (RR-245-U2): the shortest retained coverage controls a non-exact envelope.
    if cen and not (unb and min(unb) < min(cen)):
        return {"status": HStatus.RIGHT_CENSORED.value, "ub": None, "bound": min(cen), "unresolved_branch_could_cross_earlier": False}
    return {"status": HStatus.UNBOUNDED_UNDER_STATED_ASSUMPTIONS.value, "ub": None, "covers_until": min(unb),
            "unresolved_branch_could_cross_earlier": False}


@cite("H v1.9 §§5, 9 (integrity status INVALID)")
def _integrity(d):
    if not d["units_consistent"]:
        return InvalidSubtype.UNIT_INCONSISTENCY, "UNIT_INCONSISTENCY"
    if d["rev"] != d["snapshot_rev"]:
        return InvalidSubtype.STALE_REVISION, "STALE_RECORD_REVISION"
    if d["threshold_rev"] != d["snapshot_threshold_rev"]:
        rq = d.get("requalification")                                   # owner-optional: no record means no requalification
        if not (rq and rq["requested"] and rq["new_observation"]):     # requalification needs a new observation
            return InvalidSubtype.STALE_REVISION, "STALE_THRESHOLD_REVISION"
    if d["source"] != "PERCEIVED":
        return InvalidSubtype.CORRUPT, "ACTUAL_PERCEIVED_SOURCE_MISMATCH"
    for b in d["branches"]:
        if b["model"] == "SOLVER" and not b["solver_valid"]:
            return InvalidSubtype.CORRUPT, "CROSSING_WITHOUT_VALID_SOLVER"
        if d["threshold"] is None and b["model"] == "LINEAR":          # §3: the reserve arithmetic needs a signed reserve
            return InvalidSubtype.CORRUPT, "CONTRADICTORY_RECORDS"     # representation; a predicate domain has none
    return None


@cite("H v1.9 §§2–9")
def h(inp: dict) -> dict:
    """Baseline horizon records. Projected closures from Q_t(π) are never read (H §8 item 3; Opportunity Closure §4)."""
    inp = strict(inp, "H")
    window = num(inp["window"])
    if any("qualified_path" in b for d in inp["domains"] for b in d["branches"]):
        ids = [d["id"] for d in inp["domains"]]
        if len(ids) != len(set(ids)) or any(len(d["branches"]) != len({b["id"] for b in d["branches"]}) for d in inp["domains"]):
            raise IntegrityFailure("H", InvalidSubtype.CORRUPT, "CONTRADICTORY_RECORDS", reason="DUPLICATE_QUALIFIED_PATH_IDENTITY")
    out, integ = {}, []
    for d in inp["domains"]:
        bad = _integrity(d)
        if bad:
            out[d["id"]] = {"status": HStatus.INVALID.value, "integrity": bad[0].value}
            integ.append({"domain": d["id"], "subtype": bad[0].value, "kind": bad[1], "stage": "H"})
            continue
        th = None if d["threshold"] is None else num(d["threshold"])   # domain-local threshold, never assumed (P3E3-09);
                                                                        # null: a predicate domain (§3), stated, never defaulted
        brs = [(b["id"], _branch(b, th, window, _qualified_path(b, d, inp, th, window))) for b in d["branches"]]
        env = envelope([r for _, r in brs])
        rec = {"status": env["status"], "branches": {bid: _enc(*r) for bid, r in brs}, "branch_count": len(brs),
               "envelope": env, "domain_revision": d["rev"], "snapshot_rev": d["snapshot_rev"], "source": d["source"],
               "owner": d["owner"], "route": d["route"]}
        if env["status"] == HStatus.EXACT_FINITE.value: rec["time"] = env["ub"]
        if env["status"] == HStatus.RIGHT_CENSORED.value: rec["bound"] = env["bound"]
        if env["status"] == HStatus.UNBOUNDED_UNDER_STATED_ASSUMPTIONS.value: rec["covers_until"] = env["covers_until"]
        if env["status"] == HStatus.BREACHED_AT_SNAPSHOT.value: rec["breach_observed_at"] = "snapshot"
        out[d["id"]] = rec
    res = {"domains": out, "projected_closures_used": False, "h_revision": inp["revision"]}   # record-set revision G is built on
    if integ:   # integrity failures are routed through the single rebuild (H §5; Master Architecture §6)
        res.update({"integrity": integ, "integrity_subtypes": sorted({i["subtype"] for i in integ}), "rebuild_requested": True})
    return res


def to_g_envelopes(hout: dict) -> dict:
    """H's per-domain envelope records in the form G reads (G v0.8 §2)."""
    res = {}
    for did, r in hout["domains"].items():
        e = r["envelope"]
        # provenance derived from the H record itself, never written as success (P3E3-09)
        res[did] = {"status": e["status"], "ub": e.get("ub"), "bound": e.get("bound"), "covers_until": e.get("covers_until"),
                    "unresolved_branch_could_cross_earlier": e["unresolved_branch_could_cross_earlier"],
                    "rev_ok": r["domain_revision"] == r["snapshot_rev"], "snapshot_ok": r["source"] == "PERCEIVED"}
    return res
