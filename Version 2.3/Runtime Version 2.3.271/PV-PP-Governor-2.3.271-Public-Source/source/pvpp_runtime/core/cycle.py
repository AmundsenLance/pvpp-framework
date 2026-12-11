"""Decision cycle outside the operators (lean step 3, 27 Oct 2026): no-selection time steps and their accounting record
(System State Dynamics §12), the staleness limit and the all-unresolved bound (Master Architecture §§7–9), active-policy
continuation through ε (ε §8), and Layer 1 event typing, routing and transition (Symbol Table §5A; Layer 1)."""
from fractions import Fraction
from .epsilon import epsilon

NO_SEL = ("NO_SELECTION_INVALID_INPUT", "NO_SELECTION_ALL_UNRESOLVED")


def _apply(state, *deltas):
    out = dict(state)
    for d in deltas:
        for k, v in (d or {}).items(): out[k] = out.get(k, 0) + v
    return out


def _cont(policy, sufficient, route, elapsed, limit, phase=None):
    """One ε continuation check for an active policy under a no-selection route (ε §8)."""
    lim = {"route": route, "elapsed": elapsed, ("staleness_limit" if route == "INVALID_INPUT" else "bound"): limit}
    return epsilon({"check": "CONTINUATION", "selection": None, "current_snapshot_id": None, "policy": policy, "profile": "MODEL",
                    "b2": "PASS", "limits": lim, "completion": None,
                    "context": {"hard_constraint_blocks": False, "continuation_sufficient": sufficient, "phase": phase,
                                "open_decision_material_choice": None}})


def effective_bound(limit, h_G_ub):
    """Master Architecture §8 item 4: the route lasts at most until the limit expires, shortened by h_G,ub where a governing
    worst-case crossing falls inside it: min(limit, h_G,ub), fixed at the route's first snapshot (Master Architecture draft 9)."""
    if limit is None: return None                                        # missing: stop at once (B3-01)
    return limit if h_G_ub is None else min(limit, h_G_ub)


def no_selection_step(inp):
    """A cycle's time step (SSD §12). A no-selection outcome produces NoNewSelection_t, starts no episode, and continues
    active policies only under ε continuation within the limit; an ordinary resolved cycle never needs the limit (MA §9)."""
    out = {"trace": [], "episode_started": False}
    out["next_state"] = _apply(inp["state"], inp["bundle"].get("decay"), inp["bundle"].get("exogenous"))
    outcome = inp["outcome"]
    if outcome not in NO_SEL:
        return out
    declared = inp.get("staleness_limit")
    out["agent_declared_limit"] = declared
    route = "INVALID_INPUT" if outcome == "NO_SELECTION_INVALID_INPUT" else "ALL_UNRESOLVED"
    if declared is None:
        out["trace"].append("MISSING_STALENESS_LIMIT"); eff = None      # effective zero: stop at once (B3-01)
    else:
        eff = effective_bound(declared, inp.get("h_G_ub")) if route == "ALL_UNRESOLVED" else declared
    out["effective_staleness_limit"] = 0 if eff is None else eff
    out["active"] = {}
    statuses = {}
    for a in inp.get("active_policies", []):
        r = _cont(a["policy"], a["continuation_sufficient"], route, inp["elapsed"], eff)
        out["active"][a["policy"]["id"]] = r
        statuses[a["policy"]["id"]] = {"HOLD": "held", "EXIT": "exited", "CONTINUE": "continuing"}.get(r["action"], r["action"])
    out["record"] = {"type": "NoNewSelection_t", "outcome": outcome, "subtype": inp.get("subtype"), "elapsed": inp["elapsed"],
                     "episode_started": False, "active_policies": statuses, "triggers": list(inp.get("triggers_from_cycle", []))}
    return out


def all_unresolved_sequence(inp):
    """Repeated all-unresolved cycles are bounded (MA §8; SSD §12, test A20): checks against the effective bound."""
    eff = effective_bound(inp["staleness_limit"], inp.get("h_G_ub"))
    out = {"effective_bound": eff, "checks": [], "records": []}
    held = False
    for c in inp["cycles"]:
        if held: break
        if c.get("h_G_ub") is not None and eff is not None:             # B3-02: a later cycle may bring the deadline
            eff = min(eff, c["t"] + c["h_G_ub"])                         # forward, never restart or extend it
        r = _cont(inp["active_policy"], inp["continuation_sufficient"], "ALL_UNRESOLVED", c["t"], eff)
        out["checks"].append(r)
        out["records"].append({"type": "NoNewSelection_t", "outcome": c["outcome"], "t": c["t"], "episode_started": False,
                               "triggers": list(c.get("triggers", []))})
        held = r["action"] != "CONTINUE"
    return out


def _kind(row):
    """Symbol Table §5A: the productive-role predicate needs a recipient, a function, an evidence basis and a scope."""
    claim = row["claim"]
    if claim == "HARM": return "ADVERSE_CONSEQUENCE"
    if claim == "PRODUCTIVE":
        ok = (row.get("recipient") and row.get("productive_role_ref") and row.get("evidence_protocol_ref")
              and row.get("qualification_evidence") and row.get("scope") and not row.get("disputed"))
        return "QUALIFIED_PV" if ok else "UNRESOLVED_PRODUCTIVE_CLAIM"
    return "OTHER_CONSEQUENCE"


WITNESS = {"SPV": "NO_RETENTION_WITNESS", "PP": "NO_REALIZED_CAPABILITY_WITNESS"}


def l1_event(inp):
    """Typed effect rows, no net balance; negative PV is not representable; each route needs its own witness (§5A)."""
    out = {"rows": {}, "events": {}, "rejected": {}, "routes": {}, "route_rejected": {}}
    for e in inp["events"]:
        kinds = []
        for row in e["rows"]:
            rid = row["effect_id"]
            if row.get("pv_value") is not None and row["pv_value"] < 0:
                out["rejected"][rid] = "NEGATIVE_PV_NOT_REPRESENTABLE"; continue
            k = _kind(row); out["rows"][rid] = {"effect_kind": k, "recipient": row["recipient"]}; kinds.append(k)
            acc, rej = [], {}
            for route in row.get("requested_routes", []):
                if row.get("route_witness", {}).get(route): acc.append(route)
                else: rej[route] = WITNESS.get(route, "NO_ROUTE_WITNESS")
            if row.get("requested_routes"): out["routes"][rid] = acc
            if rej: out["route_rejected"][rid] = rej
        out["events"][e["event_id"]] = {"has_qualified_pv": "QUALIFIED_PV" in kinds,
                                       "productive_classification_of_theft": False}   # an event is never classified as productive
    return out


def l1_transition(inp):
    """Only realized events enter the actual bundle; projected effects are excluded; unknown effects stay typed uncertain."""
    b = inp["bundle"]
    return {"next_state": _apply(inp["state"], *[e["delta"] for e in b.get("realized", [])]),
            "excluded": [e["event"] for e in b.get("projected_only", [])],
            "typed_uncertain": [e["event"] for e in b.get("unknown", [])]}
