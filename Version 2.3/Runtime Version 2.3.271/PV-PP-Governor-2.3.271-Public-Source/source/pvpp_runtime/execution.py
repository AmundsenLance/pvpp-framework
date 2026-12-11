"""Steps 4 and 7: realization through ε and execution persistence (Runtime spec §4; ε v1.9; Active Policy State §§4, 9–12).

Route and elapsed time (Master Architecture §§7–9, spec §4 step 4; see route_for):
- a SELECTED cycle is the ordinary route: no limit applies to continuation;
- NO_SELECTION_INVALID_INPUT: elapsed is measured from the last valid state; the limit is the declared staleness limit;
- NO_SELECTION_ALL_UNRESOLVED: elapsed is measured from the route's first cycle; the bound is min(limit, h_G,ub), fixed at
  the route's first snapshot; a later cycle whose h_G,ub falls inside it brings it forward, never back (batch 3, B3-02);
- a missing limit stops active policies at once, even at elapsed 0 (B3-01).

Statuses (Active Policy State §11): CONTINUE keeps a policy active; HOLD → held; EXIT → exited; ABORT_RETURN → cancelled;
UNSUPPORTED_CONTINUATION keeps it active with the flag. An episode that ends receives exactly one completion result from ε's
completion check (ε §7); for an ended episode the status follows that result (completed, partially completed, failed) unless
a stop gave it (exited, cancelled). An episode ended by a stop with no completion facts fails the cycle (V2.3.219, T218-01).

Completion checks run at a completion point the adapter reports (COMPLETION context, at_completion_point true) and whenever a
stop ends an episode. A held episode stays in Act, receives no continuation check, and at a completion point receives no result:
its held status is the runtime's, never overridden by adapter facts (T218-02). Ended episodes leave Act."""
from .core.cycle import effective_bound
from .decision import OPERATORS
from .trace import canonical

DEFAULT_CONTEXT_KEYS = ("hard_constraint_blocks", "continuation_sufficient", "phase", "open_decision_material_choice")
RESULT_STATUS = {"COMPLETED": "completed", "COMPLETED_STAGED": "completed", "PARTIAL": "partially completed", "FAILED": "failed"}
STOP_STATUS = {"HOLD": "held", "EXIT": "exited", "ABORT_RETURN": "cancelled"}


from .errors import AdapterError, RuntimeDefect  # noqa: E402,F401  (re-exported)


def route_for(outcome, X, profile, h_G_ub, t):
    """Update the route records and return the route record for this cycle's continuation checks.

    The all-unresolved route (X["au_route"]) ends only at a SELECTED cycle: an intervening invalid-input cycle does not restart
    it, so its bound is never restarted or extended (Master Architecture §8; B3-02). The invalid-input route measures elapsed
    time from the last valid state, or from its own first cycle when no valid state exists (X["iu_start"]); any valid cycle
    ends it."""
    limit = profile.get("staleness_limit")
    if outcome == "SELECTED":
        X["au_route"] = None; X["iu_start"] = None
        return {"kind": "ORDINARY", "elapsed": None, "bound": None}
    if outcome == "NO_SELECTION_ALL_UNRESOLVED":
        X["iu_start"] = None
        r = X["au_route"]
        if r is None:
            r = X["au_route"] = {"start_t": t, "bound": effective_bound(limit, h_G_ub)}
        elapsed = t - r["start_t"]
        if r["bound"] is not None and h_G_ub is not None:
            r["bound"] = min(r["bound"], elapsed + h_G_ub)
        return {"kind": "ALL_UNRESOLVED", "elapsed": elapsed, "bound": r["bound"]}
    if X["iu_start"] is None: X["iu_start"] = t
    base = X["last_valid_t"] if X["last_valid_t"] is not None else X["iu_start"]
    return {"kind": "INVALID_INPUT", "elapsed": t - base, "bound": limit}


def _limits(route):
    if route["kind"] == "ORDINARY": return {"route": "ORDINARY"}
    key = "staleness_limit" if route["kind"] == "INVALID_INPUT" else "bound"
    return {"route": route["kind"], "elapsed": route["elapsed"], key: route["bound"]}


def _ctx(adapter, pid, check, t, state, required=True):
    c = adapter.context(pid, check, t, state)
    if c is None:
        if required: raise AdapterError(f"no {check} context for policy {pid}")
        return None
    return c


def _eps(log, inp, label):
    inp = canonical(inp)
    out = OPERATORS["EPSILON"](inp)
    log.record("REALIZE", "EPSILON", "EPSILON", inp, out, check=inp["check"], subject=label, b2_called=out.get("b2_called"))
    if "integrity" in out:
        raise RuntimeDefect(f"ε integrity failure at {label}: {out['integrity']}")
    return out


def _eps_governed(log, inp, label, binding, b2_args):
    """ε with Governance Binding B2 (GB §5). ε owns the order: B2 is consulted only after ε's own sufficiency checks. The
    runtime first evaluates ε (a pure function) with a provisional PASS to learn whether its order reaches B2; only then is
    B2 called (fresh, against current authority state), and the logged ε invocation carries B2's actual result. In MODEL the
    binding is the identity and ε is called once."""
    if binding is None:
        return _eps(log, inp, label)
    probe = OPERATORS["EPSILON"](canonical({**inp, "profile": "GOVERNED", "b2": "PASS"}))
    if "integrity" in probe:
        raise RuntimeDefect(f"ε integrity failure at {label}: {probe['integrity']}")
    b2 = binding.b2(*b2_args)["result"] if probe.get("b2_called") else "PASS"
    return _eps(log, {**inp, "profile": "GOVERNED", "b2": b2}, label)


def _completion_check(log, ep, comp, sid, profile="MODEL"):
    return _eps(log, {"check": "COMPLETION", "selection": None, "current_snapshot_id": sid, "policy": ep["record"],
                      "profile": profile, "b2": "PASS", "limits": None, "completion": comp,
                      "context": {k: None for k in DEFAULT_CONTEXT_KEYS}}, ep["episode"])


def realize(dec, X, profile, adapter, log, sid, t, state_view, binding=None):
    """Step 4. Returns the ε results; Act is changed only in `persist` (step 7). `binding` is the GOVERNED profile's
    Governance Binding (B2 at entry and continuation), or None in MODEL."""
    prof = "MODEL" if binding is None else "GOVERNED"
    h_ub = dec["outputs"]["R"]["h_G_ub"] if "R" in dec["outputs"] and dec["outcome"] != "NO_SELECTION_INVALID_INPUT" else None
    route = route_for(dec["outcome"], X, profile, h_ub, t)
    res = {"route": route, "entry": None, "entered": None, "continuation": {}, "completion": {}, "ended": {}}
    # entry for a new selection (ε §5): sufficiency, then B2 (always PASS in MODEL), then instantiation
    if dec["outcome"] == "SELECTED":
        sel = dec["selected"]
        pol = dict(dec["policies"][sel])
        ctx = _ctx(adapter, sel, "ENTRY", t, state_view)
        pol["preconditions"] = {**pol["preconditions"], **(ctx.get("preconditions") or {})}
        flags = list(dec["outputs"]["SIGMA"].get("lineage_flags", []))
        e = _eps_governed(log, {"check": "ENTRY", "selection": {"selected": sel, "snapshot_id": sid, "flags": flags},
                                "current_snapshot_id": sid, "policy": pol, "profile": "MODEL", "b2": "PASS", "limits": None,
                                "completion": None, "context": {k: ctx.get(k) for k in DEFAULT_CONTEXT_KEYS}}, sel,
                          binding, ("ENTRY", sel, f"{sel}@{t}", sid))
        res["entry"] = e
        if e["result"] == "ENTERED":
            res["entered"] = {"episode": f"{sel}@{t}", "policy": sel, "record": dec["policies"][sel], "status": "active",
                              "start_t": t, "snapshot_id": sid, "flags": flags, "progress": None}
    # active and held policies (ε §§4, 6–8; Active Policy State §§4, 11)
    for eid, ep in list(X["Act"].items()):
        pid = ep["policy"]
        held = ep["status"] == "held"
        cc = _ctx(adapter, pid, "COMPLETION", t, state_view, required=False)
        if cc is not None and cc.get("at_completion_point") not in (True, False):
            raise AdapterError(f"{eid}: COMPLETION context must state at_completion_point (true or false)")
        if cc is not None and cc["at_completion_point"]:
            # a completion point (ε §4). Whether the episode is held is the runtime's persisted status, never an adapter
            # field (T218-02): stated facts must agree with it; a held episode has not ended and receives no result
            facts = _facts(cc, eid, in_hold=held, termination_cause=None)
            res["completion"][eid] = c = _completion_check(log, ep, facts, sid, prof)
            if c.get("episode_ended"):
                res["ended"][eid] = {"status": RESULT_STATUS[c["result"]], "result": c["result"],
                                     "termination_cause": c["termination_cause"]}
            continue
        if held:
            continue                                                    # a held policy is stopped: no continuation check
        ctx = _ctx(adapter, pid, "CONTINUATION", t, state_view)
        out = _eps_governed(log, {"check": "CONTINUATION", "selection": None, "current_snapshot_id": sid, "policy": ep["record"],
                                  "profile": "MODEL", "b2": "PASS", "limits": _limits(route), "completion": None,
                                  "context": {k: ctx.get(k) for k in DEFAULT_CONTEXT_KEYS}}, eid,
                            binding, ("CONTINUATION", pid, eid, ep["snapshot_id"]))
        res["continuation"][eid] = out
        if out["action"] in ("EXIT", "ABORT_RETURN"):
            # the stop ends the episode, which receives exactly one completion result (ε §7). The facts come from the
            # adapter's COMPLETION context; without them the cycle fails and nothing is committed (T218-01). The runtime
            # owns in_hold (false: the episode ended) and the termination cause (the stop action).
            if cc is None:
                raise AdapterError(f"{eid}: ended by {out['action']} but no completion facts were supplied (ε §7)")
            facts = _facts(cc, eid, in_hold=False, termination_cause=out["action"])
            res["completion"][eid] = c = _completion_check(log, ep, facts, sid, prof)
            if not c.get("episode_ended") or c.get("result") is None:
                raise RuntimeDefect(f"{eid}: an episode ended by {out['action']} received no completion result")
            res["ended"][eid] = {"status": STOP_STATUS[out["action"]], "result": c["result"],
                                 "termination_cause": c["termination_cause"]}
    return res


FACT_KEYS = ("completion_condition_met", "staged", "stage_boundary_complete", "milestones_reached")


def _facts(cc, eid, in_hold, termination_cause):
    """Completion facts for ε §7: the domain's facts from the adapter, with the runtime-owned fields wired from runtime state.
    A stated runtime-owned field that disagrees with the runtime is a contradictory record and fails the cycle."""
    f = cc.get("completion")
    if not isinstance(f, dict) or any(k not in f for k in FACT_KEYS):
        raise AdapterError(f"{eid}: completion facts must state {FACT_KEYS}")
    if "in_hold" in f and f["in_hold"] is not None and f["in_hold"] != in_hold:
        raise AdapterError(f"{eid}: completion facts state in_hold={f['in_hold']} but the episode is "
                           f"{'held' if in_hold else 'not held'} (Active Policy State §11; ε §7)")
    tc = termination_cause if termination_cause is not None else f.get("termination_cause")
    if termination_cause is not None and f.get("termination_cause") not in (None, termination_cause):
        raise AdapterError(f"{eid}: completion facts state termination cause {f['termination_cause']!r}; the stop was "
                           f"{termination_cause}")
    out = {k: f[k] for k in FACT_KEYS}
    out.update({"in_hold": in_hold, "termination_cause": tc})
    if f.get("external_cause"): out["external_cause"] = f["external_cause"]
    return out


def attempts(X, eps):
    """Step 5: the episodes instantiated or continuing this cycle (Active Policy State §10)."""
    out = []
    for eid, ep in X["Act"].items():
        if eid in eps["ended"]: continue
        c = eps["continuation"].get(eid)
        if c is not None and c["action"] in ("CONTINUE", "UNSUPPORTED_CONTINUATION"):
            out.append({"episode": eid, "policy": ep["policy"]})
    if eps["entered"]: out.append({"episode": eps["entered"]["episode"], "policy": eps["entered"]["policy"]})
    return out


def persist(X, eps, t):
    """Step 7: apply ε's results to Act."""
    for eid, c in eps["continuation"].items():
        if eid in eps["ended"]: continue
        ep = X["Act"][eid]
        a = c["action"]
        if a == "HOLD":
            ep["status"] = "held"; ep["state_entered"] = c.get("state_entered")
        elif a == "UNSUPPORTED_CONTINUATION":
            if "UNSUPPORTED_CONTINUATION" not in ep["flags"]: ep["flags"].append("UNSUPPORTED_CONTINUATION")
        if c.get("adaptation_applied"): ep["adaptation_applied"] = c["adaptation_applied"]
    for eid, e in eps["ended"].items():
        ep = X["Act"].pop(eid)
        X["history"].append({**ep, **e, "end_t": t})
    if eps["entered"]:
        X["Act"][eps["entered"]["episode"]] = eps["entered"]
