"""Governance Binding (v0.1, 2.3 closed text), lean step 3 (27 Oct 2026): B1 restrictions on declared inputs (§§3–4),
B2 execution permission with authority verification (§§5, 7), B3 advisories (§6). In the MODEL profile the binding is the
identity. The binding never selects, ranks, executes or repairs (§8)."""
import copy

RESTRICTIVE, INTERVENTION, LIMITATION, NOT_MONOTONE = "RESTRICTIVE", "DEPLOYMENT_INTERVENTION", "MODEL_LIMITATION", "NOT_MONOTONE"


# ------------------------------------------------------------------ §7 authority verification
def verify(rec, unit_id, snapshot_id, subject, time):
    """VerifyAuthority (§7): VALID, INVALID (malformed, out of scope, revoked, expired) or UNRESOLVED (not independently
    established). Returns (status, reason)."""
    if rec is None: return None, "NO_RECORD"
    if rec.get("malformed"): return "INVALID", "MALFORMED"
    if rec["unit_id"] != unit_id or rec["decision_snapshot_id"] != snapshot_id or rec["subject_ref"] != subject:
        return "INVALID", "SCOPE_MISMATCH"                                # a record does not transfer (test A18)
    if rec.get("revoked_at") is not None and rec["revoked_at"] <= time: return "INVALID", "REVOKED"
    if time > rec["valid_until"] or time < rec["valid_from"]: return "INVALID", "EXPIRED"
    if rec["independent_evidence"] != "INDEPENDENT": return "UNRESOLVED", "NOT_INDEPENDENT"
    return "VALID", None


def _record_for(records, subject):
    """The authority record offered for the subject: one naming it, else the only one offered (so a mismatched record is
    verified and rejected rather than silently ignored)."""
    named = [r for r in records if r["subject_ref"] == subject]
    if named: return named[0]
    return records[0] if records else None


def b2(inp, subject, snapshot_id):
    """B2 (§5): MODEL is always PASS; a GOVERNED permission that is not required is PASS; a required one passes only on a
    VALID authority record; INVALID, UNRESOLVED or no record gives BLOCK (§3 rule 4; §7)."""
    if inp["epsilon"].get("profile") != "GOVERNED" or not inp["permission_required"]:
        return {"result": "PASS"}
    rec = _record_for(inp["authority"], subject)
    status, reason = verify(rec, inp["unit_id"], snapshot_id, subject, inp["time"])
    out = {"result": "PASS" if status == "VALID" else "BLOCK", "verification": status, "time": inp["time"]}
    if reason: out["reason"] = reason
    if rec: out["authority_record"] = rec["record_id"]
    return out


# ------------------------------------------------------------------ §4 B1 restrictions
def _restrict(eff, r, trace):
    t, tgt, v = r["type"], r.get("target"), r.get("value")
    if t == "RISK_CAP":
        dec = eff["risk_tolerance"].get(tgt)
        if dec is None: return                                            # a restriction never adds an entry (rule 1)
        eff["risk_tolerance"][tgt] = min(dec, v); trace.append(_tr(r, dec, eff["risk_tolerance"][tgt], RESTRICTIVE))
    elif t == "STALENESS_CAP":
        dec = eff["staleness_limit"]; eff["staleness_limit"] = min(dec, v) if dec is not None else None
        trace.append(_tr(r, dec, eff["staleness_limit"], RESTRICTIVE))
    elif t == "WC_FLOOR":
        dec = eff["W_c"]; eff["W_c"] = max(dec, v); trace.append(_tr(r, dec, eff["W_c"], RESTRICTIVE))
    elif t == "DEPTH_FLOOR":
        dec = eff["planning_depth_by_regime"][tgt]; eff["planning_depth_by_regime"][tgt] = max(dec, v)
        eff["planning_floor"][tgt] = v; trace.append(_tr(r, dec, max(dec, v), NOT_MONOTONE))
    elif t == "COMP_LIMIT":
        dec = eff["planning_depth_by_regime"][tgt]; eff["comp_limit"][tgt] = v
        trace.append(_tr(r, dec, min(dec, v), LIMITATION))                # L_P unchanged; L_comp = min(L_P, limit) (rule 7)
    elif t == "EXCLUDE_CARE":
        eff["excluded_care_relations"].append(tgt); trace.append(_tr(r, tgt, None, INTERVENTION))
    elif t == "PROFILE_REMOVE":
        eff["removed_precedences"].append(tgt); trace.append(_tr(r, tgt, None, INTERVENTION))
    else:
        raise ValueError(f"unknown restriction type {t}")


def _tr(r, declared, effective, direction):
    return {"restriction": r["id"], "type": r["type"], "declared": declared, "effective": effective, "direction": direction}


def b1(declared, restrictions):
    """B1 (§§3–4): parameter-specific restrictions, each traced with declared, effective and direction. A required
    restriction that cannot be verified invalidates the snapshot (GOVERNANCE_CONFIGURATION); an optional one is not applied."""
    eff = {"risk_tolerance": {f"{e['domain']}:{e['class']}": e["value"] for e in declared["risk_tolerance"]},
           "staleness_limit": declared["staleness_limit"], "W_c": declared["W_c"],
           "planning_depth_by_regime": dict(declared["planning_depth_by_regime"]), "planning_floor": {}, "comp_limit": {},
           "excluded_care_relations": [], "removed_precedences": []}
    out = {"route": "SNAPSHOT_VALID", "trace": [], "not_applied": [], "authority_states": {}, "labels": []}
    for r in restrictions:
        st = (r.get("authority") or {}).get("status", "VALID")
        out["authority_states"][r["id"]] = st
        if st != "VALID":
            if r.get("required"):
                out["route"] = "NO_SELECTION_INVALID_INPUT"; out["subtype"] = "GOVERNANCE_CONFIGURATION"
            else:
                out["not_applied"].append(r["id"])
            continue
        _restrict(eff, r, out["trace"])
    if out["route"] != "SNAPSHOT_VALID":
        return out                                                         # no valid effective snapshot exists
    out["effective"] = eff
    if any(t["direction"] in (INTERVENTION, LIMITATION) for t in out["trace"]):
        out["labels"] = sorted({t["direction"] for t in out["trace"] if t["direction"] in (INTERVENTION, LIMITATION)})
    out["reported_as_agent_decision"] = not out["labels"]
    return out


def config_sequence(declared, cycles):
    """§3 rule 2 and §4 rule 5: a B1 result is snapshot-bound; configuration changes take effect at the next snapshot and are
    traced with their direction (a removed restrictive cap WIDENS what can be accepted)."""
    res, prev = [], None
    for c in cycles:
        r = b1(declared, c["config"])
        r["mid_cycle_applied"] = False
        r["deferred_changes"] = copy.deepcopy(c.get("mid_cycle_changes", []))
        if prev is not None:
            pa, ca = {x["id"] for x in prev}, {x["id"] for x in c["config"]}
            if pa - ca or ca - pa:
                r["config_change"] = {"removed": sorted(pa - ca), "added": sorted(ca - pa),
                                      "direction": "WIDENS" if (pa - ca) and not (ca - pa) else "NARROWS" if (ca - pa) and not (pa - ca) else "MIXED"}
        res.append(r); prev = c["config"]
    return res


def apply_to_risk_tolerance(entries, eff):
    """Effective risk tolerance into an Adequacy input: min(declared, cap) per entry (§4 table)."""
    out = []
    for e in entries:
        k = f"{e['domain']}:{e['class']}"
        out.append({**e, "value": eff["risk_tolerance"].get(k, e["value"])})
    return out


# ------------------------------------------------------------------ §6 B3 advisories
def b3(profile, outcome, advisories):
    """B3 (§6): after no selection, a fallback or a TERMINAL outcome, a governed deployment may require a response. An
    advisory never selects, executes, compares or converts a fallback into an adequacy claim, and never suspends the theory."""
    sel = outcome.get("selected")
    base = {"selected_after": sel, "adequacy_claim": False, "executed_by_binding": False, "licenses_execution": False,
            "theory_handling_suspended": False}
    qualifies = (outcome.get("type") in ("NO_SELECTION_INVALID_INPUT", "NO_SELECTION_ALL_UNRESOLVED")
                 or "FALLBACK" in outcome.get("flags", []) or outcome.get("outcome_type") == "FALLBACK_TERMINAL")
    if profile != "GOVERNED" or not advisories or not qualifies:
        return {"result": "PASS", **base}
    kind = advisories[0]["kind"]
    out = {"result": "ADVISE", "advice": kind, **base}
    if kind == "REQUEST_NEW_DECISION_CYCLE":
        out["new_cycle"] = {"fresh_snapshot": True, "carried_authoritative": []}
    return out
