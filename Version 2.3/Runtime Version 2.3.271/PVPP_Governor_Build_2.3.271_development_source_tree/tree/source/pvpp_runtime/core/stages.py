"""Stage dispatch (Fixture Schema §4): unit stages, composites in pipeline order, pairs and the rebuild harness."""
from .types import IntegrityFailure, InvalidSubtype
from .common import run_guarded, pair, integrity_record, req, strict, _plain
from .phi import phi
from .h import h, to_g_envelopes
from .g import g, g_late_dependency
from .r import r

STAGES = {}


def validated(name, inp):
    """STAGE_FIELD_SCHEMA v1 entry check: the first finding, in the schema's precedence order, is the integrity failure.
    Off only for diagnostics that emulate the pre-A2 defaults (pvpp.schema.EAGER)."""
    from . import schema
    if schema.EAGER and name in schema.SCHEMA["stages"]:
        found = schema.validate(name, _plain(inp))
        if found:
            f = dict(found[0]); st = f.pop("stage"); sub = f.pop("subtype"); kind = f.pop("kind")
            raise IntegrityFailure(st, InvalidSubtype(sub) if sub else None, kind, **{k: v for k, v in f.items() if v is not None},
                                   findings=len(found))
    return inp


def stage(name):
    """Register a stage. Its input is validated against STAGE_FIELD_SCHEMA v1 on entry, then wrapped as a StrictRecord
    attributed to the stage (P3E4-01): composite and harness fields are as strict as operator fields; each operator
    re-wraps its own section on entry."""
    def deco(fn):
        STAGES[name] = lambda inp, fn=fn: run_guarded(lambda x: fn(strict(validated(name, x), name)), inp)
        STAGES["_raw_" + name] = lambda inp, fn=fn: fn(strict(validated(name, inp), name))
        return fn
    return deco


def raw(name): return STAGES["_raw_" + name]


# ------------------------------------------------------------------ units
stage("PHI")(phi)
stage("H")(h)
stage("G")(g)
stage("G_LATE_DEPENDENCY")(g_late_dependency)
stage("R")(r)


# ------------------------------------------------------------------ composites (pipeline order)
def _h_checked(hin):
    hout = h(hin)
    if hout.get("integrity"):
        i = hout["integrity"][0]
        raise IntegrityFailure("H", InvalidSubtype(i["subtype"]), i["kind"], domain=i["domain"])
    return hout


def _g_with(gin, hout=None, sev=None):
    """G's input in a chain: H's envelopes and revision, Φ's severity. A fixture record never overrides an upstream
    operator's output; an overlap is CONTRADICTORY_RECORDS."""
    gin = _plain(gin)
    if hout is not None:
        henv = to_g_envelopes(hout)
        clash = sorted(d for d in set(henv) & set(gin["h"]) if gin["h"][d] != henv[d])
        if clash: raise IntegrityFailure("G", InvalidSubtype.CORRUPT, "CONTRADICTORY_RECORDS", domains=clash)
        gin["h"] = {**gin["h"], **henv}
        gin["h_revision"] = hout["h_revision"]
    if sev is not None:
        clash = sorted(d for d in set(sev) & set(gin["severity"]) if gin["severity"][d] != sev[d])
        if clash: raise IntegrityFailure("G", InvalidSubtype.CORRUPT, "CONTRADICTORY_RECORDS", domains=clash)
        gin["severity"] = {**gin["severity"], **sev}
    return gin


def _r_on(gout, gin, rin, current_h_revision):
    return r({"G": gout, "severity": gin["severity"], "R": rin, "current_h_revision": current_h_revision})


@stage("G_R")
def g_r(inp):
    gout = g(inp["G"])
    return {"G": gout, "R": _r_on(gout, inp["G"], inp["R"], req(inp, "current_h_revision", "R"))}


@stage("H_G")
def h_g(inp):
    hout = _h_checked(inp["H"])
    gin = _g_with(inp["G"], hout)
    return {"H": hout, "G": g(gin)}


@stage("H_G_R")
def h_g_r(inp):
    hout = _h_checked(inp["H"])
    gin = _g_with(inp["G"], hout)
    gout = g(gin)
    return {"H": hout, "G": gout, "R": _r_on(gout, gin, inp["R"], hout["h_revision"])}


@stage("PHI_G_R")
def phi_g_r(inp):
    pout = phi(inp["PHI"])
    gin = _g_with(inp["G"], sev=pout["severity"])
    gout = g(gin)
    return {"PHI": pout, "G": gout, "R": _r_on(gout, gin, inp["R"], req(inp, "current_h_revision", "R"))}


STAGES["PHI_PAIR"] = pair(phi, "PHI_PAIR", "PHI")
STAGES["G_PAIR"] = pair(g, "G_PAIR", "G")
STAGES["R_PAIR"] = pair(r, "R_PAIR", "R")


# ------------------------------------------------------------------ rebuild harness (Master Architecture §§5–7)
FINDINGS = ("__spec_gap__", "__spec_defect__")


def _failure(out):
    """Integrity failure signalled by a stage output: an IntegrityFailure, an established omission routed to rebuild, or a
    Framing rebuild request. Returns (subtype, gap_topic, terminal); terminal means the stage itself has already ended the
    cycle in NO_SELECTION_INVALID_INPUT (Framing with no token), which no harness may turn into a continuation (P3E5-04)."""
    if "integrity" in out and "rebuild_requested" in out and out["rebuild_requested"] is True:
        i = out["integrity"] if isinstance(out["integrity"], dict) else out["integrity"][0]
        return i["subtype"] if "subtype" in i else None, i["gap_topic"] if "gap_topic" in i else None, False
    route = out["route"] if "route" in out else None
    if route in ("REBUILD_PI", "REBUILD_GRAPH"): return "ESTABLISHED_OMISSION", None, False
    if route == "REBUILD": return out["rebuild_subtype"], out["rebuild_gap_topic"], False     # typed by Framing, never assumed
    if route == "NO_SELECTION_INVALID_INPUT": return out["rebuild_subtype"], out["rebuild_gap_topic"], True
    return None


def _finding_only(out):
    """A stage output that is a specification finding and nothing else (no route, no integrity record): the specification
    does not determine the result, so the harness cannot say CONTINUE."""
    return any(k in out for k in FINDINGS) and "route" not in out and "integrity" not in out


@stage("REBUILD_HARNESS")
def rebuild_harness(inp):
    """Single rebuild token (Master Architecture §6): on an integrity failure, recompute once from the earliest affected stage
    (the fixture supplies the revised inputs); a persisting failure or a second request ends in NO_SELECTION_INVALID_INPUT.
    rebuild_from is read only when a rebuild is requested (it names where the rebuild starts; with no rebuild there is
    nothing to start); then it is taken from the failing operator where that operator types it (Framing), else it must be
    stated, never assumed to be the invoked stage (P3E4-01, P3E5-01). A stage that has itself ended the cycle, or a
    specification finding in either pass, propagates unchanged (P3E5-04)."""
    fn = STAGES[inp["stage"]]
    first = fn(inp["inputs"])
    found = {k: first[k] for k in FINDINGS if k in first}
    if _finding_only(first):
        return {"first_pass": first, "rebuilds_used": 0, **found}
    f = _failure(first)
    if f is None:
        return {"first_pass": first, "rebuilds_used": 0, "route": "CONTINUE", "final": first, **found}
    # the failing operator's typed origin is authoritative; a harness-supplied rebuild_from is then redundant and must agree
    # (P3E6-06); without a typed origin the harness field is required
    if "rebuild_from" in first:
        origin = first["rebuild_from"]
        if "rebuild_from" in inp and inp["rebuild_from"] != origin:
            raise IntegrityFailure("REBUILD_HARNESS", InvalidSubtype.CORRUPT, "CONTRADICTORY_RECORDS", field="rebuild_from",
                                   stated=inp["rebuild_from"], typed_origin=origin)
    else:
        origin = inp["rebuild_from"]
    res = {"first_pass": first, "rebuild_from": origin}
    sub, gap, terminal = f
    gaps = [gap] if sub is None and gap else []
    def fail(s, g, extra):
        out = {**res, **extra, "route": "NO_SELECTION_INVALID_INPUT", "subtype": s, **found}
        if g and s is None: out["__spec_gap__"] = sorted(set(out.get("__spec_gap__", [])) | {g})
        return out
    if terminal:                                                         # the stage already decided: no second pass
        return fail(sub, gap, {"rebuilds_used": 0})
    if not inp["token_available"]:                                      # token state is stated, never assumed (P3E4-01)
        return fail(sub, gap, {"rebuilds_used": 0})
    second = fn(inp["rebuild_inputs"])
    found2 = {k: second[k] for k in FINDINGS if k in second}
    if _finding_only(second):
        return {**res, "rebuilds_used": 1, "second_pass": second, **found, **found2}
    f2 = _failure(second)
    if f2 is not None:
        out = fail(f2[0], f2[1], {"rebuilds_used": 1, "second_pass": second})
        for k, v in found2.items(): out[k] = sorted(set(out.get(k, [])) | set(v))
        return out
    return {**res, "rebuilds_used": 1, "route": "CONTINUE", "final": second, **found, **found2}


# ------------------------------------------------------------------ construction stages
from .construction import graph, pi, pi_completeness, constraints, framing, crit, objectives
for _n, _f in (("GRAPH", graph), ("PI", pi), ("PI_COMPLETENESS", pi_completeness), ("CONSTRAINTS", constraints),
               ("FRAMING", framing), ("CRIT", crit), ("OBJECTIVES", objectives)):
    stage(_n)(_f)
STAGES["PI_PAIR"] = pair(pi, "PI_PAIR", "PI")
STAGES["CONSTRAINTS_PAIR"] = pair(constraints, "CONSTRAINTS_PAIR", "CONSTRAINTS")


@stage("G_R_PI")
def g_r_pi(inp):
    gout = g(inp["G"])
    rout = _r_on(gout, inp["G"], inp["R"], req(inp, "current_h_revision", "R"))
    pin = {**inp["PI"], "regime": rout["regime"], "G": gout, "R_basis": rout["basis"]}
    return {"G": gout, "R": rout, "PI": pi(pin)}


# ------------------------------------------------------------------ projection service
from .projection import projection, projection_repeat
stage("PROJECTION")(projection)
stage("PROJECTION_REPEAT")(projection_repeat)


# ------------------------------------------------------------------ adequacy
from .adequacy import adequacy, from_projection
stage("ADEQUACY")(adequacy)
STAGES["ADEQUACY_PAIR"] = pair(adequacy, "ADEQUACY_PAIR", "ADEQUACY")


# ------------------------------------------------------------------ selection
from .sigma import sigma, from_adequacy
stage("SIGMA")(sigma)
STAGES["SIGMA_PAIR"] = pair(sigma, "SIGMA_PAIR", "SIGMA")


@stage("ADEQUACY_SIGMA")
def adequacy_sigma(inp):
    aout = adequacy(inp["adequacy"])
    return {"adequacy": aout, "sigma": sigma(from_adequacy(inp["adequacy"], aout, inp["sigma"]))}


@stage("PROJECTION_ADEQUACY_SIGMA")
def projection_adequacy_sigma(inp):
    pout = projection(inp["projection"])
    ain = from_projection(pout, inp["adequacy"])
    aout = adequacy(ain)
    return {"projection": pout, "adequacy": aout, "sigma": sigma(from_adequacy(ain, aout, inp["sigma"]))}


# ------------------------------------------------------------------ ε (lean step 3, 27 Oct 2026; no schema stage)
from .epsilon import epsilon
STAGES["EPSILON"] = lambda inp: run_guarded(epsilon, _plain(inp))

def sigma_epsilon(inp):
    """Σ then ε: the selection record and its lineage flags pass from Σ to ε (ε §7; Active Policy State §4)."""
    sout = STAGES["SIGMA"](inp["sigma"])
    if "integrity" in sout or "selected" not in sout: return {"sigma": sout}
    e_in = dict(_plain(inp["epsilon"]))
    e_in["selection"] = {"selected": sout["selected"], "snapshot_id": e_in["selection"]["snapshot_id"],
                         "flags": list(sout["lineage_flags"])}
    return {"sigma": sout, "epsilon": run_guarded(epsilon, e_in)}
STAGES["SIGMA_EPSILON"] = lambda inp: run_guarded(sigma_epsilon, inp)

from .cycle import no_selection_step, all_unresolved_sequence, l1_event, l1_transition
for _n, _f in (("NO_SELECTION_STEP", no_selection_step), ("ALL_UNRESOLVED_SEQUENCE", all_unresolved_sequence),
               ("L1_EVENT", l1_event), ("L1_TRANSITION", l1_transition)):
    STAGES[_n] = (lambda f: (lambda inp: run_guarded(f, _plain(inp))))(_f)

# ------------------------------------------------------------------ Governance Binding (lean step 3)
from . import governance as GB

def _gb_b2_epsilon(inp):
    e = dict(inp["epsilon"])
    subject = e["policy"]["id"]
    res = GB.b2(inp, subject, e["current_snapshot_id"])
    e["b2"] = res["result"]
    eo = epsilon(e)
    out = {"epsilon": eo, "rebuild_requested": False}
    if eo["b2_called"]: out["b2"] = res                                   # B2 is called only after sufficiency (GB §5)
    return out
STAGES["GB_B2_EPSILON"] = lambda inp: run_guarded(_gb_b2_epsilon, _plain(inp))
STAGES["GB_B2_EPSILON_PAIR"] = pair(_gb_b2_epsilon, "GB_B2_EPSILON_PAIR")

def _gb_b2_action(inp):
    """B2 for a governance action a deployment ties to an issuer (GB §7; test A19)."""
    rec = GB._record_for(inp["authority"], inp["action"])
    st, reason = GB.verify(rec, inp["unit_id"], rec["decision_snapshot_id"] if rec else None, inp["action"], inp["time"])
    out = {"verification": st, "result": "PASS" if st == "VALID" else "BLOCK", "observation_authorized": st == "VALID"}
    if reason: out["reason"] = reason
    return out
STAGES["GB_B2_ACTION"] = lambda inp: run_guarded(_gb_b2_action, _plain(inp))

STAGES["GB_B1"] = lambda inp: run_guarded(lambda x: GB.b1(x["declared"], x["restrictions"]), _plain(inp))
STAGES["GB_CONFIG_SEQUENCE"] = lambda inp: run_guarded(lambda x: {"cycles": GB.config_sequence(x["declared"], x["cycles"])}, _plain(inp))

def _gb_cfg_adequacy(inp):
    cyc = GB.config_sequence(inp["declared"], inp["cycles"])
    for c, ain in zip(cyc, inp["adequacy_by_cycle"]):
        a = {k: v for k, v in ain.items() if k != "risk_use_grant"}       # 2.3 has no risk-use grant; it is never read
        a["risk_tolerance"] = GB.apply_to_risk_tolerance(a["risk_tolerance"], c["effective"])
        c["adequacy"] = STAGES["ADEQUACY"](a); c["grant_consulted"] = False
    return {"cycles": cyc}
STAGES["GB_CONFIG_SEQUENCE_ADEQUACY"] = lambda inp: run_guarded(_gb_cfg_adequacy, _plain(inp))

def _gb_b1_adequacy(inp):
    b = GB.b1(inp["B1"]["declared"], inp["B1"]["restrictions"])
    a = dict(inp["adequacy"]); a["W_c"] = b["effective"]["W_c"]
    return {"B1": b, "adequacy": STAGES["ADEQUACY"](a)}
STAGES["GB_B1_ADEQUACY"] = lambda inp: run_guarded(_gb_b1_adequacy, _plain(inp))

def _gb_b1_proj_adequacy(inp):
    b = GB.b1(inp["B1"]["declared"], inp["B1"]["restrictions"])
    p = dict(inp["projection"]); eff = b["effective"]
    p["gb"] = {"planning_floor": eff["planning_floor"] or None, "comp_limit": eff["comp_limit"] or None}
    pout = STAGES["PROJECTION"](p)
    if "integrity" in pout: return {"B1": b, "projection": pout}
    ain = from_projection(pout, inp["adequacy"])
    return {"B1": b, "projection": pout, "adequacy": run_guarded(adequacy, ain)}   # as the existing projection chains do
STAGES["GB_B1_PROJECTION_ADEQUACY"] = lambda inp: run_guarded(_gb_b1_proj_adequacy, _plain(inp))

def _gb_b1_g_r(inp):
    b = GB.b1(inp["B1"]["declared"], inp["B1"]["restrictions"])
    gin = dict(inp["G"]); gin["gb_excluded_care_relations"] = list(b["effective"]["excluded_care_relations"])
    gout = STAGES["G"](gin)
    return {"B1": b, "G": gout, "labels": b["labels"], "reported_as_agent_decision": b["reported_as_agent_decision"]}
STAGES["GB_B1_G_R"] = lambda inp: run_guarded(_gb_b1_g_r, _plain(inp))

STAGES["GB_B3"] = lambda inp: run_guarded(lambda x: GB.b3(x["profile"], x["outcome"], x["advisories_configured"]), _plain(inp))

def _sigma_b3(inp):
    s = STAGES["SIGMA"](inp["sigma"])
    if "integrity" in s: return {"sigma": s}
    oc = {"type": "SELECTED", "selected": s.get("selected"), "flags": s.get("flags", []), "outcome_type": s.get("type")}
    return {"sigma": s, "b3": GB.b3(inp["b3"]["profile"], oc, inp["b3"]["advisories_configured"])}
STAGES["SIGMA_B3"] = lambda inp: run_guarded(_sigma_b3, _plain(inp))

def _sequence(inp):
    return {"steps": [STAGES[st["stage"]](st["input"]) for st in inp["steps"]]}
STAGES["SEQUENCE"] = lambda inp: run_guarded(_sequence, _plain(inp))
