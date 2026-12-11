"""Step 3, Decide: the Layer 2 stack in order, with the seven invocation points and the single rebuild token
(Runtime spec §4 step 3; Master Architecture §§3–7).

Wiring rule. Every field an upstream operator produces is taken from that operator's output, never from the adapter; the
adapter supplies only what the owners leave to the domain. Adapter records that are keyed to an upstream set (policy,
constraint, objective and projection records keyed by candidate) must cover that set exactly: a gap or an extra record is an
integrity failure of the consuming stage, routed through the token like any other.

Rebuild token. On an integrity failure (an integrity record, an established omission routed REBUILD_PI or REBUILD_GRAPH, or a
Framing rebuild request) the earliest affected stage is the failing operator's typed origin where it gives one (Framing's
rebuild_from; the Constraint System's EMPTY_VALID_SET), REBUILD_PI → PI, REBUILD_GRAPH → GRAPH, otherwise the failing stage.
The adapter revises the evidence, the stack is recomputed from that stage once, and a persisting failure or a second request
ends the cycle in NO_SELECTION_INVALID_INPUT with the failure's subtype. Unresolved results never use the token."""
from .core.stages import STAGES
from .core.common import run_guarded
from .core.h import to_g_envelopes
from .core.adequacy import adequacy, from_projection
from .core.sigma import sigma, from_adequacy
from .core.types import IntegrityFailure, InvalidSubtype
from .trace import canonical, sha

ORDER = ["PHI", "H", "G", "R", "GRAPH", "PI", "PI_COMPLETENESS", "CONSTRAINTS", "CRIT_PROVISIONAL", "FRAMING", "CRIT_FINAL",
         "OBJECTIVES", "PROJECTION", "ADEQUACY", "SIGMA"]
STAGE_NAME = {"CRIT_PROVISIONAL": "CRIT", "CRIT_FINAL": "CRIT"}
FINDINGS = ("__spec_gap__", "__spec_defect__")

# The operator registry used for invocation and replay. Every unit stage's input is validated against STAGE_FIELD_SCHEMA v1.3
# (spec §10) before the operator runs. One tolerance: a field the schema marks as a chain field (an upstream operator's
# record, such as G's output inside ℛ's input) carries that operator's whole output, so keys the consumer does not read are
# not EXTRA_FIELD findings there; every other finding stands. This is stricter than the reference composites, which skip
# validation for chained inputs. Adequacy and Σ are entered from their glue functions, as in the reference
# PROJECTION_ADEQUACY_SIGMA composite, which build the input the reference model defines.
from . import contract as _contract  # noqa: F401  (applies the reference-contract deltas before any operator runs)
from .core import schema as _schema
from .core.common import strict as _strict, _plain
from .core.phi import phi as _phi
from .core.h import h as _h
from .core.g import g as _g
from .core.r import r as _r
from .core.construction import graph as _graph, pi as _pi, pi_completeness as _pic, constraints as _cons, framing as _framing, \
    crit as _crit, objectives as _obj
from .core.projection import projection as _projection

_UNIT = {"PHI": _phi, "H": _h, "G": _g, "R": _r, "GRAPH": _graph, "PI": _pi, "PI_COMPLETENESS": _pic, "CONSTRAINTS": _cons,
         "CRIT": _crit, "FRAMING": _framing, "OBJECTIVES": _obj, "PROJECTION": _projection}
CHAIN = {n: [f["path"] for f in _schema.SCHEMA["stages"][n]["fields"] if f.get("chain")] for n in _UNIT}


def _validated(name, inp):
    found = [f for f in _schema.validate(name, _plain(inp))
             if not (f["kind"] == "EXTRA_FIELD" and any((f.get("field") or "").startswith(c + ".") for c in CHAIN[name]))]
    if found:
        f = dict(found[0]); st = f.pop("stage"); sub = f.pop("subtype"); kind = f.pop("kind")
        raise IntegrityFailure(st, InvalidSubtype(sub) if sub else None, kind, **{k: v for k, v in f.items() if v is not None},
                               findings=len(found))
    return inp


OPERATORS = {n: (lambda fn, n: (lambda x: run_guarded(lambda y: fn(_strict(_validated(n, y), n)), x)))(fn, n) for n, fn in _UNIT.items()}
OPERATORS.update({n: STAGES[n] for n in ("EPSILON", "L1_TRANSITION", "L1_EVENT")})
OPERATORS["ADEQUACY"] = lambda x: run_guarded(adequacy, x)
OPERATORS["SIGMA"] = lambda x: run_guarded(sigma, x)


from .errors import SpecificationFinding  # noqa: E402,F401  (re-exported)


class _Fail(Exception):
    def __init__(self, stage, subtype, origin, record, terminal=False):
        self.stage, self.subtype, self.origin, self.record, self.terminal = stage, subtype, origin, record, terminal


def _integrity(stage, kind, **data):
    return IntegrityFailure(stage, InvalidSubtype.CORRUPT, kind, **data)


def _keyed(stage, what, records, ids):
    """Adapter records keyed to an upstream set must cover it: a missing record is an integrity failure of the consuming
    stage. Records for ids outside the set are not used: the adapter supplies evidence before Π, the Constraint System or
    a governed restriction decide the set, so it can hold records for candidates that were not constructed or not kept
    (V2.3.222, R-10). Returns the records restricted to the set, in its order."""
    have = set(records or {})
    missing = [i for i in ids if i not in have]
    if missing:
        raise _integrity(stage, "CONTRADICTORY_RECORDS", field=what, missing=missing)
    return {i: records[i] for i in ids}


def _failure(stage, out):
    """Classify a stage output: None (proceed) or a _Fail."""
    if any(k in out for k in FINDINGS) and "route" not in out and "integrity" not in out:
        raise SpecificationFinding(stage, out)
    if out.get("rebuild_requested") is True and "integrity" in out:
        i = out["integrity"] if isinstance(out["integrity"], dict) else out["integrity"][0]
        return _Fail(stage, i.get("subtype"), out.get("rebuild_from", stage), i)
    if stage == "H" and out.get("integrity"):
        i = out["integrity"][0]
        return _Fail(stage, i.get("subtype"), stage, i)
    route = out.get("route")
    if route == "REBUILD_PI": return _Fail(stage, "ESTABLISHED_OMISSION", "PI", {"route": route})
    if route == "REBUILD_GRAPH": return _Fail(stage, "ESTABLISHED_OMISSION", "GRAPH", {"route": route})
    if route == "REBUILD": return _Fail(stage, out["rebuild_subtype"], out["rebuild_from"], {"route": route})
    if route == "NO_SELECTION_INVALID_INPUT":
        return _Fail(stage, out["rebuild_subtype"], out.get("rebuild_from", stage), {"route": route}, terminal=True)
    return None


class Decision:
    """One cycle's decision. `run()` returns the cycle outcome record."""

    def __init__(self, snapshot_id, t, profile, loop, adapter, log, state_view, unit):
        self.sid, self.t, self.P, self.X, self.A, self.log, self.unit = snapshot_id, t, profile, loop, adapter, log, unit
        self.state_view = state_view
        self.U = {}                 # stage outputs of the current pass
        self.policies = {}          # policy records read from the adapter for this snapshot

    # ------------------------------------------------------------------ invocation
    def _invoke(self, key, build):
        stage = STAGE_NAME.get(key, key)
        try:
            inp = canonical(build())
        except IntegrityFailure as e:     # a wiring check failed: an integrity failure of the consuming stage
            from .core.common import integrity_record
            out = {"integrity": integrity_record(e), "rebuild_requested": True}
            self.log.record("DECIDE", stage, "WIRING", {"key": key}, out, provisional=None)
            raise _Fail(stage, out["integrity"]["subtype"], stage, out["integrity"])
        out = OPERATORS[stage](inp)
        extra = {"provisional": out.get("provisional")} if stage == "CRIT" else {}
        self.log.record("DECIDE", stage, stage, inp, out, **extra)
        f = _failure(stage, out)
        if f is not None: raise f
        self.U[key] = out
        return out

    # ------------------------------------------------------------------ wiring (derived inputs)
    def _members(self): return self.U["G"]["members"]

    def _g_empty(self): return not self._members()

    def _relax(self, d):
        m = self.P.get("relaxable_classes_by_regime")
        if m is not None: d["relaxable_classes_by_regime"] = m
        g = self.P.get("relaxable_classes_effective")                       # GOVERNED: declared map minus B1 removals
        if g is not None: d["relaxable_classes_effective"] = g
        return d

    def build(self, key, ev):
        U, P, X = self.U, self.P, self.X
        if key == "PHI": return ev["PHI"]
        if key == "H": return ev["H"]
        if key == "G":
            return {**ev["G"], "h": to_g_envelopes(U["H"]), "h_revision": U["H"]["h_revision"], "severity": U["PHI"]["severity"],
                    "gb_excluded_care_relations": list(P.get("excluded_care_relations", []))}   # B1; empty in MODEL
        if key == "R":
            return {"G": U["G"], "severity": U["PHI"]["severity"], "current_h_revision": U["H"]["h_revision"],
                    "R": {**ev["R"], "rpers": X["rpers"]}}
        if key == "GRAPH": return {**ev["GRAPH"], "regime": U["R"]["regime"]}
        if key == "PI":
            return self._relax({**ev["PI"], "regime": U["R"]["regime"], "G": U["G"], "R_basis": U["R"]["basis"],
                                "prior_triggers": X["prior_triggers"]})
        if key == "PI_COMPLETENESS":
            cands = []
            for c in U["PI"]["candidates"]:
                pol = self.A.policy(c["id"])
                if pol is None: raise _integrity("PI_COMPLETENESS", "MISSING_POLICY_RECORD", candidate=c["id"])
                self.policies[c["id"]] = pol
                cands.append({"id": c["id"], "family": c["family"], "family_id": pol["family_id"],
                              "hold_exit_field": pol["hold_exit_field"], "stop_binding": pol["stop_binding"]})
            return self._relax({**ev["PI_COMPLETENESS"], "regime": U["R"]["regime"], "G_empty": self._g_empty(), "candidates": cands})
        if key == "CONSTRAINTS":
            ids = [c["id"] for c in U["PI"]["candidates"]]
            recs = _keyed("CONSTRAINTS", "CONSTRAINTS.records", ev["CONSTRAINTS"]["records"], ids)
            return self._relax({"regime": U["R"]["regime"], "candidates": [{"id": c, **recs[c]} for c in ids]})
        if key in ("CRIT_PROVISIONAL", "CRIT_FINAL"):
            return {**ev["CRIT"], "G_empty": self._g_empty(), "members": self._members(),
                    "pi_completeness_passed": U["PI_COMPLETENESS"]["route"] == "PROCEED", "frame_locked": key == "CRIT_FINAL"}
        if key == "FRAMING":
            fe = ev["FRAMING"]
            stated = [k for k in ("substitutes", "framing_requests") if k in fe]
            if stated:                                   # spec §4 step 3 item 2: substitute evidence arrives only as replies
                raise _integrity("FRAMING", "FRAMING_EVIDENCE_NOT_FROM_SERVICE", fields=stated)
            requests, subs = self._framing_evidence(ev)
            rest = {k: v for k, v in fe.items() if k != "framing_evidence_requests"}
            return {"snapshot_ok": True, **rest, "framing_requests": requests, "substitutes": subs, "token_available": X["token"]}
        if key == "OBJECTIVES":
            valid = U["CONSTRAINTS"]["valid"]
            return {**ev["OBJECTIVES"], "resp": _keyed("OBJECTIVES", "OBJECTIVES.resp", ev["OBJECTIVES"]["resp"], valid)}
        if key == "PROJECTION":
            valid = U["CONSTRAINTS"]["valid"]
            pe = ev["PROJECTION"]
            if pe.get("snapshot_id") != self.sid:                         # Σ §2: a projection record bound to another snapshot
                raise _integrity("PROJECTION", "SNAPSHOT_RECORD_WRONG", field="PROJECTION.snapshot_id",
                                 stated=pe.get("snapshot_id"), snapshot=self.sid)
            pe = {**pe, "raw": _keyed("PROJECTION", "PROJECTION.raw", pe["raw"], valid)}
            for k in ("coverage", "required_branches", "probabilities"):     # other candidate-keyed records: restricted alike
                if isinstance(pe.get(k), dict) and set(pe[k]) - set(valid) and set(valid) <= set(pe[k]):
                    pe[k] = {c: pe[k][c] for c in valid}
            gen = (pe.get("protocol") or {}).get("generation")
            if isinstance(gen, dict) and set(valid) <= set(gen):
                pe["protocol"] = {**pe["protocol"], "generation": {c: gen[c] for c in valid}}
            acute = sorted(d for d, b in self._members().items() if "ACUTE" in b or "BREACHED" in b)
            return {**pe, "regime": U["R"]["regime"], "planning_depth_by_regime": P["planning_depth_by_regime"],
                    "gb": P.get("gb", {"planning_floor": None, "comp_limit": None}), "eligible": U["G"]["eligible"],
                    "flags_in": list(U["PI_COMPLETENESS"]["flags"]), "acute_members": acute}
        if key == "ADEQUACY":
            full = from_projection(U["PROJECTION"], self._ain(ev))
            for c in full["candidates"]:                 # Constraint System §9: a violating candidate is in Π_valid(t) only
                if c["violates"] is not None:            # where the regime permitted its violation; Σ reads that permission
                    c["violation_regime_permitted"] = c["id"] in U["CONSTRAINTS"]["valid"]
            self._ain_full = canonical(full)
            return full
        if key == "SIGMA":
            return from_adequacy(self._ain_full, U["ADEQUACY"], self._sin(ev))   # flags as Adequacy reports them (RCF-218-01)
        raise KeyError(key)

    def _framing_evidence(self, ev):
        """Invocation point 2 (spec §4 step 3; Shared Projection Service §10). For each framing-evidence request Domain
        Framing makes, the runtime builds the request record (purpose, identity, snapshot, unit, feasible-set identity and the
        G, Graph, Π and Constraints lineage come from the runtime; the policy, preliminary domain, conditioning, model, L_P
        and evidence method from the domain), serves it through the adapter's projection service, logs the call with a
        purpose-scoped identity K_frame, and checks the reply (§10 items 3–4). Replies are never Q_t(π)."""
        U = self.U
        valid = U["CONSTRAINTS"]["valid"]
        fsid = "feasible:" + sha(sorted(valid))[:16]
        lineage = {"G": "G:" + sha(U["G"])[:16], "Graph": "Graph:" + sha(U["GRAPH"])[:16], "Pi": "Pi:" + sha(U["PI"])[:16],
                   "Constraints": "Constraints:" + sha(U["CONSTRAINTS"])[:16]}
        kproj = {ev["PROJECTION"].get(k) for k in ("graph_revision", "model_identity", "parameter_identity")}
        requests, subs = [], []
        for n, it in enumerate(ev["FRAMING"].get("framing_evidence_requests", [])):
            miss = [k for k in ("substitute", "policy", "preliminary_domain", "conditioning", "model", "L_P", "evidence_method")
                    if it.get(k) in (None, "", {})]
            if miss:
                raise IntegrityFailure("FRAMING", InvalidSubtype.MISSING_REQUIRED_INPUT, "FRAMING_REQUEST_FIELDS_MISSING",
                                       missing=miss, request=n)
            if it["policy"] not in valid:
                raise _integrity("FRAMING", "FRAMING_REQUEST_POLICY_NOT_FEASIBLE", policy=it["policy"])
            req = {"purpose": "FRAMING_EVIDENCE_ONLY", "request_id": f"{self.sid}:FE{n}", "snapshot_id": self.sid,
                   "unit": self.unit, "policy": it["policy"], "feasible_set_id": fsid, "preliminary_domain": it["preliminary_domain"],
                   "lineage": lineage, "conditioning": it["conditioning"], "model": it["model"], "L_P": it["L_P"],
                   "evidence_method": it["evidence_method"]}
            call = canonical({"request": req, "substitute": it["substitute"]})
            kframe = "kframe:" + sha({"purpose": "FRAMING_EVIDENCE_ONLY", **call})
            if kframe in kproj: raise _integrity("FRAMING", "FRAMING_IDENTITY_COLLISION", K_frame=kframe)   # §10 item 2
            reply = canonical(self.A.framing_evidence(call["request"], call["substitute"]))
            self.log.record("DECIDE", "FRAMING_EVIDENCE", "PROJECTION_SERVICE", {**req, "substitute": it["substitute"]}, reply,
                            K_frame=kframe,
                            purpose="FRAMING_EVIDENCE_ONLY", request_id=req["request_id"])
            subs.append(self._check_reply(req, it["substitute"], reply))
            requests.append(req)
        return requests, subs

    @staticmethod
    def _check_reply(req, sub, reply):
        """Shared Projection Service §10 items 3–4: a missing or inconsistent required field is an integrity failure."""
        if not isinstance(reply, dict):
            raise _integrity("FRAMING", "FRAMING_REPLY_NOT_A_RECORD", request=req["request_id"])
        bind = {"request_id": req["request_id"], "purpose": "FRAMING_EVIDENCE_ONLY", "tested_policy": req["policy"],
                "substitute": sub}
        for k, v in bind.items():
            if k not in reply:
                raise IntegrityFailure("FRAMING", InvalidSubtype.MISSING_REQUIRED_INPUT, "FRAMING_REPLY_FIELD_MISSING",
                                       field=k, request=req["request_id"])
            if reply[k] != v:
                raise _integrity("FRAMING", "FRAMING_REPLY_INCONSISTENT", field=k, request=req["request_id"])
        r = reply.get("reply")
        if r not in _schema.VOCAB["FramingReply"]:
            raise IntegrityFailure("FRAMING", InvalidSubtype.MISSING_REQUIRED_INPUT if r is None else InvalidSubtype.CORRUPT,
                                   "FRAMING_REPLY_FIELD_MISSING" if r is None else "INVALID_FIELD_VALUE", field="reply",
                                   request=req["request_id"])
        out = {"id": sub["id"], "domain": sub["domain"], "reply": r}
        if r == "SUPPORTED_LOCAL":
            for k in ("threshold_preservation", "reachability", "sustainability", "no_hidden_collapse"):
                if not isinstance(reply.get(k), bool):
                    raise IntegrityFailure("FRAMING", InvalidSubtype.MISSING_REQUIRED_INPUT, "FRAMING_REPLY_FIELD_MISSING",
                                           field=k, request=req["request_id"])
                out[k] = reply[k]
        return out

    def _ain(self, ev):
        U = self.U
        frame = {d: {"disposition": U["FRAMING"]["disposition"][d], "untested": f["unresolved_substitutes"],
                     "qualified_substitutes": f["qualified_substitutes"]} for d, f in U["FRAMING"]["frame"].items()}
        facts = {c["id"]: {"violates": c["violates"]} for c in U["PI"]["candidates"] if c["id"] in U["CONSTRAINTS"]["valid"]}
        ain = {"G_members": sorted(self._members()), "G_empty": self._g_empty(), "eligible": U["G"]["eligible"],
               "W_c": self.P["W_c"], "risk_tolerance": self.P["risk_tolerance"], "frame": frame, "candidate_facts": facts,
               "domains_meta": ev["ADEQUACY"]["domains_meta"]}
        return ain

    def _sin(self, ev):
        U, P = self.U, self.P
        valid = U["CONSTRAINTS"]["valid"]
        order = ev["SIGMA"].get("order_index") or {c["id"]: i + 1 for i, c in
                                                   enumerate(c for c in U["PI"]["candidates"] if c["id"] in valid)}
        sin = {"snapshot_id": self.sid, "G_members": sorted(self._members()), "eligible": U["G"]["eligible"],
               "objective_support": U["OBJECTIVES"], "order_index": order, "correspondence": ev["SIGMA"].get("correspondence"),
               "d1p_profile": P["priority_profile"], "fallback_profile": P["fallback_priority_profile"],
               "override_coefficients": P["override_coefficients"], "crit_damage": ev["SIGMA"].get("crit_damage", {}),
               "domains_meta": ev["SIGMA"]["domains_meta"]}
        if P["override_coefficients"] is not None:
            fin = U["CRIT_FINAL"]
            sin["crit_records"] = {k: {"status": "FINAL", "classification": v, "computed_before_lock": False}
                                   for k, v in fin["crit"].items()}
        return sin

    # ------------------------------------------------------------------ the pass and the token
    def _pass(self, ev, start):
        if start not in ORDER: raise KeyError(start)
        i = ORDER.index(start)
        for key in ORDER[:i]:
            if key not in self.U: raise RuntimeError(f"rebuild from {start}: {key} has no output")
        for key in ORDER[i:]:
            self.U.pop(key, None)
        for key in ORDER[i:]:
            self._invoke(key, lambda key=key: self.build(key, ev))

    def run(self):
        ev = self.A.evidence(self.sid, self.t, self.state_view)
        rebuild = None
        try:
            self._pass(ev, "PHI")
        except _Fail as f:
            rebuild = {"used": 0, "requested_by": f.stage, "from": f.origin, "subtype": f.subtype, "result": None}
            if f.terminal or not self.X["token"]:
                rebuild["result"] = "NO_TOKEN" if not f.terminal else "TERMINAL"
                return self._invalid(rebuild, f, ev)
            self.X["token"] = False
            rebuild["used"] = 1
            origin = f.origin if f.origin in ORDER else "PHI"
            ev = {**ev, **self.A.refresh(self.sid, self.t, origin, f.record, self.state_view)}
            try:
                self._pass(ev, origin)
            except _Fail as f2:
                rebuild["result"] = "PERSISTED"
                return self._invalid(rebuild, f2, ev)
            rebuild["result"] = "REPAIRED"
        return self._resolved(rebuild, ev)

    def _invalid(self, rebuild, f, ev):
        return {"outcome": "NO_SELECTION_INVALID_INPUT", "subtype": f.subtype, "failing_stage": f.stage, "rebuild": rebuild,
                "selected": None, "outputs": self.U, "evidence": ev, "policies": self.policies}

    def _resolved(self, rebuild, ev):
        s = self.U["SIGMA"]
        return {"outcome": s["outcome"], "subtype": None, "rebuild": rebuild, "selected": s.get("selected"),
                "outputs": self.U, "evidence": ev, "policies": self.policies}
