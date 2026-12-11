"""Regime Classification Operator ℛ v0.7 (§§3–8)."""
from .common import req as _req
from .common import strict
from .types import (Regime, Severity, GBasis, HStatus, Reversibility, IntegrityFailure, InvalidSubtype, SpecGap, num, cite)

_TAU_H = {Regime.Existential: "tau_H_X", Regime.Survival: "tau_H_S", Regime.Stabilization: "tau_H_Stab"}
_PREFIX = {Regime.Existential: "X", Regime.Survival: "S", Regime.Stabilization: "Stab"}
_CONDITIONS = tuple(f"{p}_{k}" for p in ("X", "S", "Stab") for k in "abcd")      # ℛ §6 condition labels, most severe first
_LEVEL = {f"{p}_{k}": lv for lv, p in _PREFIX.items() for k in "abcd"}            # the regime level each condition maps to
_HORIZON = {"X_a": ("S_a", "Stab_a"), "S_a": ("Stab_a",), "Stab_a": ()}          # τ_H^X < τ_H^S < τ_H^Stab (§5): what each implies


@cite("ℛ v0.7 §4 (h_G,ub and h_G,cert on the envelope)")
def horizon_objects(G):
    h_E = G["h_E"]
    if h_E is None:
        return None, None, "NO_EXACT_FINITE"
    h_E = num(h_E)
    lb = {d: (None if v is None else num(v)) for d, v in G["lb"].items()}
    ub = {d: (None if v is None else num(v)) for d, v in G["ub"].items()}
    bounds = G["domain_bounds"]
    for d, u in ub.items():
        if u is not None and u == h_E and G["lb"][d] is not None and lb[d] != h_E:
            return h_E, None, "UNRESOLVED_PEER"            # an attaining domain has an unresolved earlier branch
    for d, l in lb.items():
        if l is not None and l < h_E:
            st = bounds[d][0]
            return h_E, None, ("SHORTER_CENSORED_PEER" if st == HStatus.RIGHT_CENSORED.value else
                               "UNRESOLVED_PEER" if st in (HStatus.UNRESOLVED.value, HStatus.EXACT_FINITE.value) else "PEER_LB_BELOW_h_E")
    return h_E, h_E, None


def _conditions(G, sev, chi, brev, T, h_ub):
    mem = G["members"]
    ub = {d: (None if v is None else num(v)) for d, v in G["ub"].items()}
    lb = {d: (None if v is None else num(v)) for d, v in G["lb"].items()}
    msev = {d: sev[d] for d in mem}
    breached = [d for d, b in mem.items() if GBasis.BREACHED.value in b]
    rev = {d: brev[d] for d in breached}          # stated for every BREACHED member (§2; R-3); absence is never UNRESOLVED (SF-07)
    def mult(key):
        return sum(1 for d in mem if d in breached or (G["ub"][d] is not None and ub[d] <= num(T[key])))
    c = {}
    c["X_a"] = h_ub is not None and h_ub <= num(T["tau_H_X"])
    c["X_b"] = any(s == Severity.EXISTENTIAL.value for s in msev.values())
    c["X_c"] = chi == 1
    c["X_d"] = any(rev[d] == Reversibility.TERMINAL.value for d in breached)
    c["S_a"] = h_ub is not None and h_ub <= num(T["tau_H_S"])
    c["S_b"] = any(s == Severity.SURVIVAL.value for s in msev.values())
    c["S_c"] = mult("tau_Hmult_S") >= num(T["tau_m_S"])
    c["S_d"] = any(rev[d] != Reversibility.TERMINAL.value for d in breached)
    c["Stab_a"] = h_ub is not None and h_ub <= num(T["tau_H_Stab"])
    c["Stab_b"] = any(s == Severity.STABILIZATION.value for s in msev.values())
    c["Stab_c"] = mult("tau_Hmult_Stab") >= num(T["tau_m_Stab"])
    c["Stab_d"] = any(GBasis.PRECAUTIONARY.value in b and G["lb"][d] is not None and lb[d] < num(T["tau_H_Stab"]) for d, b in mem.items())
    return c, rev


def _map(c):
    for reg, p in ((Regime.Existential, "X"), (Regime.Survival, "S"), (Regime.Stabilization, "Stab")):
        fired = [k for k in c if k.split("_")[0] == p and c[k]]
        if fired: return reg, fired
    return Regime.Mission, ["MISSION"]


@cite("ℛ v0.7 §§3–8")
def r(inp: dict) -> dict:
    inp = strict(inp, "R")
    G, Rin = inp["G"], inp["R"]
    if G["h_revision"] != inp["current_h_revision"]:
        raise IntegrityFailure("R", InvalidSubtype.STALE_REVISION, "G_BUILT_ON_SUPERSEDED_H")
    if not Rin["profile_rev_ok"]: raise IntegrityFailure("R", InvalidSubtype.STALE_REVISION, "PROFILE_REVISION")
    if not Rin["g_snapshot_ok"]: raise IntegrityFailure("R", InvalidSubtype.CORRUPT, "G_SNAPSHOT_MISMATCH")
    T = Rin["thresholds"]; chi = Rin["chi"]
    sev = inp["severity"]
    h_ub, h_cert, why = horizon_objects(G)
    c, rev = _conditions(G, sev, chi, Rin["breach_reversibility"], T, h_ub)
    regime, fired = _map(c)
    mapped = regime
    fired_all = [k for k in _CONDITIONS if c[k]]                         # every condition that holds now, at every level
    basis = list(fired)
    breach_basis = dict(rev)
    for d, v in rev.items():
        if v == Reversibility.IRREVERSIBLE.value: basis.append("IRREVERSIBLE_BREACH")
        if v == Reversibility.UNRESOLVED.value: basis.append("BREACH_REVERSIBILITY_UNRESOLVED")
    out = {}
    if chi == 1:
        qual = [i for i in G["interruptions"] if _req(i, "qualified", "R")]
        if qual and not any(i["names"] for i in qual):                 # §6.4: a qualified record naming no domain
            basis.append("UNATTRIBUTED_ACUTE_THREAT"); out["reobservation_required"] = True; out["G_treated_as_exhaustive"] = False
    rp = Rin["rpers"]
    prior = rp["prior_regime"]
    # §7 item 4: horizons are comparable only across the same domain, threshold and model scope (ChatGPT P3S-04). The current
    # scope's domain set must be G's eligible set; a different set is a contradictory record (§8).
    cur = Rin["scope"]
    if set(cur["domains"]) != set(G["domain_bounds"]):                     # G's record of every eligible domain's bound
        raise IntegrityFailure("R", InvalidSubtype.CORRUPT, "CONTRADICTORY_RECORDS", field="R.scope.domains",
                               stated=sorted(cur["domains"]), eligible=sorted(G["domain_bounds"]))
    ps = rp["scope"]
    same_scope = (prior is not None and ps is not None and set(ps["domains"]) == set(cur["domains"])
                  and ps["thresholds"] == cur["thresholds"] and ps["model"] == cur["model"])
    # §7 item 2 (RD-229-01, build 2.3.230; T230-01, build 2.3.231): which conditions hold the prior regime and the levels
    # below it. Absent or null: not recorded (a run state written before 2.3.230); every level being left is then treated as
    # held by a horizon condition, which is the pre-2.3.230 rule.
    holding = rp.get("holding")
    p_ub = rp["prior_h_G_ub"] if same_scope else None
    if holding is not None:
        _check_holding(holding, prior, None if p_ub is None else num(p_ub), T)
    if same_scope and p_ub is not None and h_ub is not None and h_ub < num(p_ub) - num(T["delta_esc"]) \
            and Regime(prior).rank > regime.rank:
        # §7 item 1: a compressing h_G,ub (beyond δ_esc, compatible scope) keeps the regime the same or escalates it, so no
        # de-escalation below the prior regime (schema-authoring finding SF-01: the rule was not implemented)
        regime, basis = Regime(prior), basis + ["ESCALATION_MONOTONICITY"]
        out["escalation_monotonicity_applied"] = True; out["de_escalation_supported"] = False
    elif same_scope and Regime(prior).rank > regime.rank:
        target, levels = _deescalation(Regime(prior), regime, h_cert, T, holding)
        out["de_escalation_levels"] = levels
        if target is Regime(prior):
            out["de_escalation_supported"] = False
            regime, basis = Regime(prior), basis + ["HYSTERESIS_HOLD"]
        elif target is not regime:                                       # §7 item 2 draft 3 (OB1-10): partial de-escalation
            out["de_escalation_supported"] = True; out["de_escalation_partial"] = True
            out["de_escalation_stopped_at"] = target.value
            regime, basis = target, basis + ["PARTIAL_DEESCALATION"]
        else:
            out["de_escalation_supported"] = True
    out["holding"] = _carry(fired_all, holding, prior, same_scope, mapped, regime, h_cert, T)
    mem = G["members"]
    out.update({"regime": regime.value, "basis": list(dict.fromkeys(basis)), "breach_basis": breach_basis, "h_G_ub": h_ub,
                "h_G_cert": h_cert, "pressure_unavailable": sorted(d for d in mem if sev[d] in (Severity.UNRESOLVED.value, Severity.NOT_DECLARED.value))})
    if h_cert is None: out["h_G_cert_absent_reason"] = why
    return out


def _closed(labels):
    """Closure under the horizon implications X_a ⇒ S_a ⇒ Stab_a (§5: τ_H^X < τ_H^S < τ_H^Stab, so an h_G,ub at or below a
    higher horizon threshold is at or below every lower one). Returned in the §6 order."""
    keep = set(labels)
    for k in list(keep):
        if k in _HORIZON:
            keep.update(_HORIZON[k])
    return [k for k in _CONDITIONS if k in keep]


def _check_holding(holding, prior, p_ub, T):
    """The holding record is ℛ's own persistence record (§2: Rpers); a record that contradicts the prior regime, is not closed
    under the horizon implications, or (same scope, p_ub not None) lacks a horizon label that the persisted prior h_G,ub proves,
    is CORRUPT (§8). ℛ never repairs it."""
    def bad(rule):
        raise IntegrityFailure("R", InvalidSubtype.CORRUPT, "CONTRADICTORY_RECORDS", field="R.rpers.holding", rule=rule,
                               holding=list(holding), prior_regime=prior)
    if any(k not in _LEVEL for k in holding): bad("only ℛ §6 condition labels (X_a … Stab_d) can hold a regime")
    if prior is None:
        if len(holding) > 0: bad("no prior regime, so no condition held one")
        return
    top = Regime(prior)
    if any(_LEVEL[k].rank > top.rank for k in holding): bad("a condition above the prior regime would have mapped to it (§3)")
    if top is not Regime.Mission and not any(_LEVEL[k] is top for k in holding): bad("a non-Mission prior regime was held by a condition at its level")
    if _closed(holding) != [k for k in _CONDITIONS if k in set(holding)]:
        bad("a horizon label implies every lower horizon label (§5: τ_H^X < τ_H^S < τ_H^Stab)")
    if p_ub is not None:
        for lv, p in _PREFIX.items():
            if p_ub <= num(T[_TAU_H[lv]]) and f"{p}_a" not in holding:
                bad("the persisted prior h_G,ub was at or below this level's horizon threshold, so its horizon condition held (§6)")


def _carry(fired_all, holding, prior, same_scope, mapped, regime, h_cert, T):
    """Rpers for the next cycle (§7 item 2; Lance's ruling of 7 November 2026 on T230-01):
    - the conditions that hold now;
    - every prior label at a level the regime is still held at above the current mapping (a hold or a partial de-escalation);
    - every prior horizon label at or below the resulting regime that is not certified away now, i.e. unless h_G,cert exceeds
      its level's threshold by more than δ_H^deesc. A horizon threat stays on record until a certified horizon clears it,
      even through a cycle where another condition holds that level;
    closed under the horizon implications. A scope change (§7 item 4), or no prior regime, starts a fresh record.
    None: not recorded (state written before 2.3.230), kept unknown until the regime returns to Mission; never invented. A
    prior Mission was held by nothing, so its record is known even when not written."""
    if not same_scope:
        return _closed(fired_all)
    if holding is None:                                                  # nothing holds Mission, so a Mission end is known
        return _closed(fired_all) if Regime.Mission in (regime, Regime(prior)) else None
    d = num(T["delta_deesc"])
    def certified(k):
        return h_cert is not None and h_cert > num(T[_TAU_H[_LEVEL[k]]]) + d
    keep = set(fired_all)
    for k in holding:
        rank = _LEVEL[k].rank
        if mapped.rank < rank <= regime.rank:
            keep.add(k)
        elif rank <= regime.rank and k in _HORIZON and not certified(k):
            keep.add(k)
    return _closed(keep)


@cite("ℛ v0.7 §7 item 2 (de-escalation discipline, per condition); §11 (conformance examples)")
def _deescalation(prior: Regime, mapped: Regime, h_cert, T, holding):
    """Leaving a level needs current inputs showing that the lower-severity condition holds (§7 item 2): for a horizon
    condition, a certified h_G,cert above that level's horizon threshold by more than δ; for a pressure, multiplicity, breach
    or interruption condition, its clearing under the current records; for the precautionary floor, the floor no longer holding.
    The current mapping is below every level being left, so none of that level's conditions holds now: only a horizon condition
    needs the further certified test. `holding` (Rpers) names the conditions that held each level; None (not recorded, a state
    written before 2.3.230) treats every level as horizon-held, the pre-2.3.230 rule.
    Returns the regime reached, decided level by level, down to the lowest regime whose exits are all supported, never below
    the current mapping (§7 item 2, OB1-10); the prior regime when leaving it is not supported; and the per-level record."""
    order = [Regime.Mission, Regime.Stabilization, Regime.Survival, Regime.Existential]
    levels = [lv for lv in order[mapped.rank + 1: prior.rank + 1]][::-1]     # levels being left, highest first
    d = num(T["delta_deesc"])
    reached, log = prior, []
    for lv in levels:
        held_by = None if holding is None else [k for k in holding if _LEVEL[k] is lv]
        horizon = held_by is None or f"{_PREFIX[lv]}_a" in held_by
        ok = (h_cert is not None and h_cert > num(T[_TAU_H[lv]]) + d) if horizon else True
        log.append({"level": lv.value, "held_by": held_by, "test": "CERTIFIED_HORIZON" if horizon else "CLEARED_UNDER_CURRENT_RECORDS",
                    "supported": ok})
        if not ok: break
        reached = order[lv.rank - 1]
    return reached, log
