"""Realization Operator ε (v1.9, 2.3 closed text): entry, continuation and completion checks (§§4–7); stopping under the
hold and exit field and its stop binding (§6; Active Policy State §4); Governance Binding B2 only after sufficiency (§5;
Governance Binding §5). ε never selects, never substitutes a policy and never chooses between declared states."""
from .types import IntegrityFailure, InvalidSubtype

ENTRY, CONT, COMP = "ENTRY", "CONTINUATION", "COMPLETION"


def _b2(inp):
    """Governance Binding B2. In pure theory (profile MODEL) the result is always PASS (§5 step 3)."""
    if inp.get("profile") != "GOVERNED": return "PASS"
    return inp["b2"]


def _limit_expired(lim, out):
    """§8: invalid-input staleness limit or all-unresolved bound; 'past' the limit expires it. No declared staleness
    limit is an effective limit of zero, traced MISSING_STALENESS_LIMIT."""
    route = (lim or {}).get("route", "ORDINARY")
    if route == "ORDINARY": return False
    key = "staleness_limit" if route == "INVALID_INPUT" else "bound"
    limit = lim.get(key)
    if limit is None:                                   # Master Architecture section 9 (B3-01): a missing limit stops at once,
        out["flags"].append("MISSING_STALENESS_LIMIT")  # whatever the elapsed time, including zero
        return True
    return lim.get("elapsed", 0) > limit


def _applicable(state, phase):
    return state["entry_conditions_hold"] and (state.get("phase") is None or phase is None or state["phase"] == phase)


def _stop(cause, inp, out):
    """§6: the bound state if its entry conditions hold; STOP_BINDING_AMBIGUOUS or a stop needing another kind of policy:
    abort and return; no applicable declared stop: abort and return if the activity can cease, else UNSUPPORTED_CONTINUATION."""
    pol, phase = inp["policy"], inp["context"].get("phase")
    he = pol["hold_exit"]
    state = None
    if he.get("type") == "STATES" and he.get("states"):
        states = {s["id"]: s for s in he["states"]}
        b = he.get("binding", {}).get(cause)
        if isinstance(b, dict): b = b.get(phase)
        if b is None and len(states) == 1: b = next(iter(states))        # a single listed state is the bound state
        if b is None or b == "UNDECIDED":
            if sum(_applicable(s, phase) for s in states.values()) > 1:
                out["flags"].append("STOP_BINDING_AMBIGUOUS"); out["action"] = "ABORT_RETURN"; return
        elif b in states and _applicable(states[b], phase):
            state = states[b]
    if state is not None:
        out["action"] = state["kind"]; out["state_entered"] = state["id"]; return
    if pol["can_cease"]:
        out["action"] = "ABORT_RETURN"
    else:
        out["action"] = "UNSUPPORTED_CONTINUATION"; out["flags"].append("UNSUPPORTED_CONTINUATION")
        out["next_cycle_state"].append(f"UNSUPPORTED_CONTINUATION:{pol['id']}")


def _earlier(inp, out):
    """A selection not entered leaves earlier active policies to their own continuation sufficiency (Governance Binding §5;
    finding E-2). Only their sufficiency is given in the fixture; a stop would need their hold and exit fields."""
    act = inp.get("active_policies")
    if act:
        out["active"] = {a["id"]: {"cause": "SUFFICIENT" if a["continuation_sufficient"] else "INSUFFICIENT",
                                   "action": "CONTINUE" if a["continuation_sufficient"] else "STOP_UNDER_OWN_FIELD"} for a in act}


def epsilon(inp):
    out = {"flags": [], "triggers": [], "next_cycle_state": [], "b2_called": False, "substitute_run": False,
           "choice_made_by_epsilon": False}
    sel, check, ctx, pol = inp.get("selection"), inp["check"], inp["context"], inp["policy"]
    if check == ENTRY:
        if sel is None or sel.get("selected") is None:
            out["result"] = None; return out                              # §5 step 1: nothing to enter
        if sel["snapshot_id"] != inp["current_snapshot_id"]:              # §10: an integrity failure, not an ε repair
            raise IntegrityFailure("EPSILON", InvalidSubtype.CORRUPT, "SNAPSHOT_RECORD_WRONG", field="selection.snapshot_id")
        sufficient = all(v is True for v in pol["preconditions"].values()) and not ctx["hard_constraint_blocks"]
        if not sufficient:
            out["result"] = "SELECTED_NOT_ENTERED"; out["triggers"].append("REEVALUATE_NEXT_CYCLE")
            out["next_cycle_state"].append(f"SELECTED_NOT_ENTERED:{pol['id']}")
            out["instantiated"] = False; _earlier(inp, out); return out
        out["b2_called"] = True; out["b2_result"] = _b2(inp)
        if out["b2_result"] == "BLOCK":
            out["result"] = "NOT_EXECUTED/GOVERNANCE_BLOCKED"; out["triggers"].append("REEVALUATE_NEXT_CYCLE")
            out["next_cycle_state"].append(f"GOVERNANCE_BLOCKED:{pol['id']}")   # the block is state for the next cycle (GB §5)
            out["instantiated"] = False; _earlier(inp, out); return out
        out["result"] = "ENTERED"; out["instantiated"] = True; out["entered_policy"] = pol["id"]
        out["active_record"] = {"policy": pol["id"], "flags": list(sel.get("flags", [])), "status": "active"}
        return out
    if check == CONT:
        if _limit_expired(inp.get("limits"), out): cause = "LIMIT_EXPIRED"
        elif not ctx["continuation_sufficient"] or ctx["hard_constraint_blocks"]: cause = "INSUFFICIENT"
        else:
            out["b2_called"] = True; out["b2_result"] = _b2(inp)
            cause = "GOVERNANCE_BLOCKED" if out["b2_result"] == "BLOCK" else "SUFFICIENT"
        out["cause"] = cause
        if cause == "SUFFICIENT":
            ch = ctx.get("open_decision_material_choice")
            if ch and not ch.get("parameterized_by_policy") and ch.get("differ_on"):
                out["action"] = "ABORT_RETURN"; out["triggers"].append("REEVALUATE_NEXT_CYCLE"); return out   # §7
            out["action"] = "CONTINUE"
            if ch and ch.get("parameterized_by_policy"):
                rule = next((r for r in pol["adaptation_rules"] if r.get("trigger")), None)
                if rule: out["adaptation_applied"] = rule["rule"]
            return out
        _stop(cause, inp, out)
        out["triggers"].append("REEVALUATE_NEXT_CYCLE")
        return out
    if check == COMP:
        c = inp["completion"]
        if c["in_hold"]:
            out["episode_ended"] = False; return out                     # a held episode has not ended
        out["episode_ended"] = True
        if c["completion_condition_met"]: r = "COMPLETED"
        elif c["staged"] and c["stage_boundary_complete"]: r = "COMPLETED_STAGED"
        elif c["milestones_reached"] > 0: r = "PARTIAL"
        else: r = "FAILED"
        out["result"] = r; out["termination_cause"] = c["termination_cause"]
        if c.get("external_cause"): out["external_cause"] = c["external_cause"]
        return out
    raise IntegrityFailure("EPSILON", InvalidSubtype.CORRUPT, "INVALID_FIELD_VALUE", field="check")
