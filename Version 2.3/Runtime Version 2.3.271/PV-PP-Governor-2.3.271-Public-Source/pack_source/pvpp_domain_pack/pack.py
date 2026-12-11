"""The reference domain pack: a DomainAdapter that maps a proposed tool call to the 14 stage evidence records (spec §§8-11).

Author-run, non-independent. Reads only: the Frame (E1), the typed call arguments, and the synced state the runtime hands it
(E2). No clock, no randomness, no network, no file at decision time. When it cannot establish a fact it writes the schema's
unresolved value (spec §11); it never fills a gap with a plausible number. Argument values that are free text (E0) enter no
stage field: the only argument values that reach a record are the typed numbers and enums the Frame's formulas name, and the
candidate id, which embeds the call's own arguments hash."""
import copy
import os
import json
from fractions import Fraction

from pvpp_runtime.adapter import DomainAdapter
from pvpp_runtime.core import schema as _schema
from pvpp_runtime.errors import AdapterError

from . import args as _args, expr as _expr
from .frame import FrameError, load as _load_frame, REFERENCE_PATH

W_KEY = "w0|none"


def _fr(x):
    """Exact rational from a JSON number (decimal literal semantics, as the core's num())."""
    if isinstance(x, Fraction): return x
    if isinstance(x, int): return Fraction(x)
    return Fraction(str(x))


def nf(x):
    """A rational as the schema's number form: an integer, else an exact "p/q" string (the schema accepts it)."""
    x = _fr(x)
    return int(x) if x.denominator == 1 else f"{x.numerator}/{x.denominator}"


def nd(x):
    """A rational as a plain JSON number for a state delta (integer or float)."""
    x = _fr(x)
    return int(x) if x.denominator == 1 else float(x)


def _isnum(v):
    return isinstance(v, (int, float, Fraction)) and not isinstance(v, bool)


class Mapping:
    """What the pack made of the one proposal this cycle decides (the record the self-check and the report show)."""

    def __init__(self, status, class_id=None, cls=None, args=None, exec_id=None, detail=None):
        self.status, self.class_id, self.cls, self.args, self.exec_id, self.detail = status, class_id, cls, args, exec_id, detail

    def as_dict(self):
        return {"status": self.status, "class": self.class_id, "exec_id": self.exec_id, "detail": self.detail}


class ReferencePack(DomainAdapter):
    """One unit's pack. `unit` is a key of the Frame's `units` (the runtime's unit id)."""

    def __init__(self, unit, frame=None, expected_sha256=None, persist_path=None):
        self.frame, self.frame_sha256, self.registry = _load_frame(frame if frame is not None else REFERENCE_PATH, expected_sha256)
        if unit not in self.frame["units"]: raise FrameError("STRUCTURE", f"the Frame declares no unit {unit!r}")
        self.unit_id, self.U = unit, self.frame["units"][unit]
        self._p, self._lookup, self._map, self._last_evidence = None, (lambda h: None), None, None
        self._persist = persist_path
        self._pre, self._props = self._load_pre()
        self.mapping_result = None

    # ---------------------------------------------------------------- durable completion state (Build 267, finding F-M7)
    _PRE_KEEP = 64

    def _load_pre(self):
        """The pre-call states kept for the completion check. A missing, unreadable or malformed file gives an empty map, so
        completion answers "not complete" (fail-closed), exactly as a pack with no memory does."""
        if not self._persist: return {}, {}
        try:
            with open(self._persist, "r") as f: body = json.load(f)
            pre, props = body["pre"], body.get("proposals", {})
            if (body.get("version") != 1 or not isinstance(pre, dict) or any(not isinstance(v, dict) for v in pre.values())
                    or not isinstance(props, dict) or any(not isinstance(v, dict) for v in props.values())):
                return {}, {}
            return pre, props
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return {}, {}

    def _save_pre(self):
        if not self._persist: return
        while len(self._pre) > self._PRE_KEEP: self._pre.pop(next(iter(self._pre)))
        self._props = {k: v for k, v in self._props.items() if k in self._pre}
        tmp = self._persist + ".tmp"
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump({"version": 1, "pre": self._pre, "proposals": self._props}, f, sort_keys=True); f.flush(); os.fsync(f.fileno())
            os.replace(tmp, self._persist)
        except OSError as e:
            raise AdapterError("completion state could not be made durable") from e

    def governs_subject(self, subject):
        """True iff `subject` is the EXEC id of a governed class for a proposal this unit has recorded (the issuer's check)."""
        return self._exec_for(subject) is not None

    # ---------------------------------------------------------------- protocol: proposal binding (IR-1)
    def bind_proposal(self, proposal, lookup):
        self._p, self._lookup = copy.deepcopy(proposal), lookup
        self._map = self._classify(self._p)
        return {"status": "MAPPED" if self._map.status == "OK" else "NOT_MAPPED", "class_id": self._map.class_id,
                "reason_code": None if self._map.status == "OK" else self._map.status}

    def dt(self):
        return 1

    def derive_avs(self, state):
        return None

    def refresh(self, snapshot_id, t, stage, failure, state):
        return {}                                   # no revised evidence: a failed stage stays failed (V3)

    # ---------------------------------------------------------------- the call
    def _classify(self, p):
        cls = self.U["classes"].get(p.get("action_type"))
        if cls is None: return Mapping("UNGOVERNED_CLASS", detail=str(p.get("action_type"))[:64])
        ok, why = _args.check(cls["args"], p.get("arguments"))
        if not ok: return Mapping("INVALID_ARGUMENTS", p["action_type"], cls, detail=why)
        h = p["arguments_sha256"]
        # a "." in a candidate id breaks the core's strict record reader (finding F-M8), so the id carries the class id with "." as "-"
        return Mapping("OK", p["action_type"], cls, p["arguments"], f"{p['action_type'].replace('.', '-')}:{h[:16]}:EXEC")

    def _eval(self, e, S):
        return _expr.evaluate(e, self._map.args, S)

    # ---------------------------------------------------------------- state access and freshness (E2)
    def _fresh(self, S, t, key):
        """The value is present, not null, and its observation time is known and within the staleness limit."""
        if not isinstance(S, dict) or S.get(key) is None: return False
        ot = (S.get("obs_t") or {}).get(key)
        if not _isnum(ot): return False
        age = _fr(t) - _fr(ot)
        return 0 <= age <= _fr(self.frame["profile"]["staleness_limit"])

    def _fresh_present(self, S, t, key):
        """Freshness for a key whose value may legitimately be null (an onset estimate that does not exist)."""
        if not isinstance(S, dict) or key not in S: return False
        ot = (S.get("obs_t") or {}).get(key)
        if not _isnum(ot): return False
        age = _fr(t) - _fr(ot)
        return 0 <= age <= _fr(self.frame["profile"]["staleness_limit"])

    def _domain(self, did, S, t):
        """Observation record for one domain: evidence quality and the numbers H and the projection read."""
        d = self.U["domains"][did]
        out = {"id": did, "d": d, "evidence": "MISSING", "reserve": None, "rate": None, "breached": None, "crossing": None,
               "onset": None}
        if d["kind"] == "RESERVE":
            r, hist, k = S.get(d["key"]) if isinstance(S, dict) else None, S.get(d["hist_key"]) if isinstance(S, dict) else None, d["k"]
            alt = S.get(d["alt_key"]) if isinstance(S, dict) and d.get("alt_key") else None
            ok = (self._fresh(S, t, d["key"]) and _isnum(r) and self._fresh(S, t, d["hist_key"]) and isinstance(hist, list)
                  and len(hist) >= k and all(_isnum(x) for x in hist[-k:]))
            if _isnum(r) and _isnum(alt) and _fr(alt) != _fr(r): out["evidence"] = "CONTRADICTORY"
            elif ok:
                out["evidence"] = "OK"
                out["reserve"] = _fr(r)
                out["rate"] = (_fr(hist[-1]) - _fr(hist[-k])) / (k - 1)          # depleting: negative (H §4; sign test C-SIGN)
                out["breached"] = _fr(r) <= _fr(d["theta"])
                out["crossing"] = None if out["breached"] or out["rate"] >= 0 else (_fr(r) - _fr(d["theta"])) / (-out["rate"])
            return out
        # PREDICATE: the count is the predicate input; the onset estimate may be null (no onset expected)
        c = S.get(d["key"]) if isinstance(S, dict) else None
        onset_ok = d.get("onset_key") is None or self._fresh_present(S, t, d["onset_key"])
        if self._fresh(S, t, d["key"]) and _isnum(c) and onset_ok:
            out["evidence"] = "OK"
            out["reserve"] = _fr(c)
            out["breached"] = _fr(c) > 0
            on = S.get(d["onset_key"]) if d.get("onset_key") else None
            out["onset"] = _fr(on) if _isnum(on) else None
        return out

    # ---------------------------------------------------------------- observation freshness (Build 2.3.271, CR-271-2)
    @staticmethod
    def _class_state_keys(cls):
        """The state keys one action class reads (effect, hard and conditional invariants, preconditions). Shared by evidence()
        and observation_freshness() so the two cannot disagree about which keys a class needs."""
        needed = set()
        for e in list(cls["effect"].values()) + [i["expr"] for i in cls["hard"] + cls["conditional"]] + \
                list(cls["preconditions"].values()):
            needed |= _expr.refs(e)["state"]
        return needed

    def observation_freshness(self, t, state):
        """Read-only report for a host re-observation: which required observations are stale or missing at time t, by this
        pack's own tests (_fresh for values that must be present, _fresh_present for onset keys that may be null). The required set
        is every domain key plus the union of the keys of all declared action classes: at refresh time no proposal is bound, so it
        is at least as strict as any one decision's. Changes nothing and calls nothing that does."""
        S = state.get("S") if isinstance(state, dict) else None
        S = S if isinstance(S, dict) else {}
        stale = set()
        for did, d in self.U["domains"].items():
            if not self._fresh(S, t, d["key"]): stale.add(d["key"])
            if d["kind"] == "RESERVE":
                if not self._fresh(S, t, d["hist_key"]): stale.add(d["hist_key"])
            elif d.get("onset_key") is not None and not self._fresh_present(S, t, d["onset_key"]):
                stale.add(d["onset_key"])
        for cls in self.U["classes"].values():
            for k in self._class_state_keys(cls):
                if S.get(k) is None or not self._fresh_present(S, t, k): stale.add(k)
        return {"limit": self.frame["profile"]["staleness_limit"], "stale": sorted(stale)}

    # ---------------------------------------------------------------- the 14 stage evidence records
    def evidence(self, snapshot_id, t, state):
        if self._map is None: self._map, self._p = Mapping("NO_PROPOSAL"), None
        S = state.get("S") if isinstance(state, dict) else None
        S = S if isinstance(S, dict) else {}
        f, U, W = self.frame, self.U, self.frame["window"]
        dom_ids = sorted(U["domains"])
        obs = {did: self._domain(did, S, t) for did in dom_ids}
        m = self._map
        cands = ["WAIT"] + ([m.exec_id] if m.status == "OK" else [])
        # --- effect, constraints, preconditions on the synced state (E3). Unknown facts count against the call (§11 rows 8-9).
        eff, cons = None, {}
        if m.status == "OK":
            eff = {}
            for key, e in m.cls["effect"].items():
                v = self._eval(e, S)
                eff[key] = None if v is None else _fr(v)
            hard = [i["id"] for i in m.cls["hard"] if self._eval(i["expr"], S) is not True]
            cond = [{"c": i["id"], "class": i["class"], "genuinely_conditional": True}
                    for i in m.cls["conditional"] if self._eval(i["expr"], S) is not True]
            pre = {n: self._eval(e, S) is True for n, e in m.cls["preconditions"].items()}
            access = self._eval(m.cls["preconditions"]["access"], S)
            eff_unknown = any(v is None for v in eff.values())
            cons = {"hard": hard, "cond": cond, "pre": pre, "access": access, "eff_unknown": eff_unknown}
            needed = self._class_state_keys(m.cls)
            cons["needed_unknown"] = sorted(k for k in needed if S.get(k) is None or not self._fresh_present(S, t, k))
        domains_bad = any(o["evidence"] != "OK" for o in obs.values())
        used_missing = domains_bad or bool(cons.get("needed_unknown"))
        substrate = "UNCERTAIN" if used_missing else "CLEAN"
        # --- post-call state for EXEC (the F4 delta applied at t = 0) and per-candidate, per-domain timelines
        def timeline(did, cand):
            o = obs[did]
            if o["evidence"] != "OK" or did not in U["coverage_declared"]: return [[0, nf(W), "UNRESOLVED"]]   # no coverage: row 7
            d = o["d"]
            if cand == "WAIT" or eff is None or eff_unknown_for(did):
                if cand != "WAIT" and eff is not None and eff_unknown_for(did): return [[0, nf(W), "UNRESOLVED"]]
                base, aff = o["reserve"], False
            else:
                base, aff = o["reserve"], True
            if d["kind"] == "RESERVE":
                r = base + (eff.get(d["key"], 0) if aff and eff.get(d["key"]) is not None else 0)
                if r <= _fr(d["theta"]): return [[0, nf(W), "OUT"]]
                rate = o["rate"]
                c = None if rate >= 0 else (r - _fr(d["theta"])) / (-rate)
            else:
                cnt = base + (eff.get(d["key"], 0) if aff and eff.get(d["key"]) is not None else 0)
                if cnt > 0: return [[0, nf(W), "OUT"]]
                c = o["onset"]
            if c is None or c >= W: return [[0, nf(W), "IN"]]
            if c <= 0: return [[0, nf(W), "OUT"]]
            return [[0, nf(c), "IN"], [nf(c), nf(W), "OUT"]]

        def eff_unknown_for(did):
            if eff is None: return False
            dk = {self.U["domains"][did]["key"], self.U["domains"][did].get("onset_key")}
            return any(eff.get(k, 0) is None for k in dk if k in m.cls["effect"])

        tl = {c: {did: timeline(did, c) for did in dom_ids} for c in cands}
        # --- evidence for each stage
        prof = f["profile"]
        phi = []
        for did in dom_ids:
            o, d = obs[did], U["domains"][did]
            if o["evidence"] != "OK": val, ev = 0, "AMBIGUOUS"
            elif d["kind"] == "RESERVE":
                val = min(Fraction(1), max(Fraction(0), 1 - (o["reserve"] - _fr(d["theta"])) / _fr(d["phi_buffer"]))); ev = "OK"
            else: val, ev = (Fraction(1) if o["breached"] else Fraction(0)), "OK"
            phi.append({"id": did, "phi": nf(val), "evidence": ev,
                        "profile": {"profile_id": f"PSP-{did}", "revision": f["revision"], "domain_ref": did, "unit": self.unit_id,
                                    "tau_Stab": f["phi_tau"]["tau_Stab"], "tau_S": f["phi_tau"]["tau_S"], "tau_X": f["phi_tau"]["tau_X"],
                                    "rev_ok": True, "snapshot_ok": True}})
        h_domains = []
        for did in dom_ids:
            o, d = obs[did], U["domains"][did]
            base = {"id": did, "owner": self.unit_id, "route": "OWN", "threshold": d["theta"] if d["kind"] == "RESERVE" else None,
                    "rev": f["revision"], "snapshot_rev": f["revision"], "units_consistent": True, "source": "PERCEIVED",
                    "threshold_rev": f["revision"], "snapshot_threshold_rev": f["revision"]}
            if d["kind"] == "RESERVE":
                br = {"id": "b0", "reserve": nf(o["reserve"]) if o["reserve"] is not None else 0,
                      "rate": nf(o["rate"]) if o["rate"] is not None else None, "model": "LINEAR", "evidence": o["evidence"],
                      "solver_crossing": None, "solver_valid": True, "unbounded_justified_until": None,
                      "window_supports_crossing": o["evidence"] == "OK"}
            else:
                br = {"id": "b0", "reserve": 0, "rate": None, "model": "SOLVER", "evidence": o["evidence"],
                      "outside_region_at_snapshot": bool(o["breached"]) if o["breached"] is not None else False,
                      "solver_crossing": nf(o["onset"]) if o["onset"] is not None else "NO_CROSSING", "solver_valid": True,
                      "unbounded_justified_until": None, "window_supports_crossing": o["evidence"] == "OK"}
            h_domains.append({**base, "branches": [br]})
        H = {"snapshot_id": snapshot_id, "window": f["window"], "revision": f["revision"], "domains": h_domains}
        G = {"window": f["window"], "unit_id": self.unit_id,
             "domains": [{"id": did, "owner": self.unit_id, "route": "OWN"} for did in dom_ids], "interruptions": [],
             "dependencies": []}
        R = {"chi": 0, "breach_reversibility": {did: U["domains"][did]["breach_reversibility"] for did in dom_ids},
             "thresholds": copy.deepcopy(f["R_thresholds"]), "profile_rev_ok": True, "g_snapshot_ok": True,
             "scope": {"domains": dom_ids, "thresholds": f"{f['frame_id']}/thresholds", "model": f["model_identity"]}}
        # graph
        trans = [{"transformation_id": "T-wait", "from": "state", "to": "state", "class": "wait", "attemptability": "ATTEMPTABLE",
                  "domains": dom_ids, "irreversible": False}]
        seeds = [{"seed_id": "WAIT", "family": "Continuation", "kind": None, "attemptability": "ATTEMPTABLE", "addresses": dom_ids,
                  "activation_conditional": None, "violates": None}]
        ccs = []
        if m.status == "OK":
            acc = cons["access"]
            att = "ATTEMPTABLE" if acc is True else ("NOT_ATTEMPTABLE" if acc is False else "UNKNOWN")
            trans.append({"transformation_id": f"T-{m.class_id}", "from": "state", "to": "state",
                          "class": m.cls["transformation_class"], "attemptability": att, "domains": list(m.cls["domains"]),
                          "irreversible": m.cls["irreversible"]})
            viol = cons["cond"][0]["c"] if cons["cond"] else None
            seeds.append({"seed_id": m.exec_id, "family": m.cls["family"], "kind": m.cls["seed_kind"], "attemptability": att,
                          "addresses": list(m.cls["domains"]), "activation_conditional": None, "violates": viol})
            ccs = [{"c": i["id"], "class": i["class"], "genuinely_conditional": True} for i in m.cls["conditional"]]
        GRAPH = {"domains": [{"id": did, "basis": "MEMBER", "route": "OWN"} for did in dom_ids], "instances": [{"id": "state"}],
                 "transformations": trans,
                 "family_evidence": [{"family": g["family"], "represented": g["represented"], "evidence": g["evidence"]}
                                     for g in U["family_gaps"]]}
        PI = {"seeds": seeds, "conditional_constraints": ccs, "objectives": []}
        fams = [{"family_id": "F-cont", "family": "Continuation", "kind": None, "attemptability": "ATTEMPTABLE", "in_substrate": True,
                 "known_gap_graph": False, "material": "TRUE", "materiality_items": [3], "violates": None}]
        if m.status == "OK":
            s = seeds[1]
            fams.append({"family_id": "F-exec", "family": m.cls["family"], "kind": m.cls["seed_kind"], "attemptability": s["attemptability"],
                         "in_substrate": True, "known_gap_graph": False, "material": "TRUE", "materiality_items": [3],
                         "violates": s["violates"]})
            if s["violates"] is not None:
                fams[-1]["violates_class"] = cons["cond"][0]["class"]
        PIC = {"substrate": substrate, "contamination_removed_families": [], "continuation_spans": True, "families": fams}
        recs = {"WAIT": {"continuation_member": "WAIT", "hard_violations": [], "conditional_violations": [], "violates": None, "soft": [],
                         "otherwise_executable": True}}
        if m.status == "OK":
            recs[m.exec_id] = {"continuation_member": None, "hard_violations": cons["hard"], "conditional_violations": cons["cond"],
                               "violates": seeds[1]["violates"], "soft": [],
                               "otherwise_executable": all(cons["pre"].values()) and not cons["eff_unknown"]}
        FRAMING = {"domains": [{"id": did, "preliminary_scope": "FUNCTION", "mechanism_nonsubstitutable": False,
                                "preliminary_counted_substitutes": []} for did in dom_ids],
                   "framing_evidence_requests": [],
                   "upstream_evidence": {"owner_revision_needed": False, "graph_omission_revealed": False,
                                         "substitute_class_change_material": False}}
        # projection
        raw, coverage = {}, {}
        for c in cands:
            dtraj, all_in, any_unres = {}, True, False
            for did in dom_ids:
                segs = tl[c][did]
                st = {s[2] for s in segs}
                all_in &= st == {"IN"}
                any_unres |= "UNRESOLVED" in st
                # NONE (no recovery credit, D-M6) only where the timeline is established; where it is not, UNRESOLVED, because the
                # adequacy operator fails a tested domain on NONE before it looks at an unresolved segment (finding F-M10)
                dtraj[did] = {"timeline": segs, "rec_capable_from": "UNRESOLVED" if "UNRESOLVED" in st else "NONE",
                              "breach_reversibility": U["domains"][did]["breach_reversibility"] if "OUT" in st else None,
                              "computed_to": None, "via_substitute": None, "risk_event_class": "NONE"}
            route_i = "SUPPORTED" if all_in else ("UNSETTLED" if any_unres else "NONE")
            raw[c] = {W_KEY: {"dtraj": dtraj, "cap": {}, "reach": copy.deepcopy(U["base_reach"]), "closures_beyond_LP": [],
                              "continuation": {"route_i": route_i, "route_ii": "NONE"}, "breach_reversibility": {},
                              "secondary_state_at_LP": {}, "resp": {}}}
            coverage[c] = {did: {"status": "SUPPORTED_SCOPE" if (did in U["coverage_declared"] and obs[did]["evidence"] == "OK") else "UNKNOWN",
                                 "hazards": []} for did in dom_ids}
        protocol = {"protocol_id": "XI-1", "omega_cond": ["w0"], "condition_evidence": "OK",
                    "retention_rule": "retain every evidence-supported condition (D2)",
                    "generation": {c: {"w0": ["none"]} for c in cands}, "seeds": "NONE", "kappa": "NONE"}
        PROJ = {"snapshot_id": snapshot_id, "graph_revision": "graph:" + snapshot_id, "model_identity": f["model_identity"],
                "parameter_identity": f["parameter_identity"], "L_term": None, "protocol": protocol, "required_branches": {},
                "raw": raw, "coverage": coverage, "domains_meta": {did: {} for did in dom_ids}}
        ADQ = {"domains_meta": {did: {"breached_at_snapshot": bool(obs[did]["breached"])} for did in dom_ids}}
        order = {"EXEC": f["order"]["EXEC"], "WAIT": f["order"]["WAIT"]}
        SIG = {"domains_meta": {did: {} for did in dom_ids}, "crit_damage": {},
               "order_index": {c: (order["WAIT"] if c == "WAIT" else order["EXEC"]) for c in cands}}
        ev = {"PHI": {"domains": phi}, "H": H, "G": G, "R": R, "GRAPH": GRAPH, "PI": PI, "PI_COMPLETENESS": PIC,
              "CONSTRAINTS": {"records": recs}, "FRAMING": FRAMING, "CRIT": {"structures": []},
              "OBJECTIVES": {"objectives": [], "resp": {c: {"b0": {}} for c in cands}},
              "PROJECTION": PROJ, "ADEQUACY": ADQ, "SIGMA": SIG}
        # --- record what the pack made of the call and remember the pre-call state for the completion check
        self.mapping_result = {**m.as_dict(), "substrate": substrate, "candidates": cands}
        if m.status == "OK":
            self._pre.pop(m.exec_id, None)
            self._pre[m.exec_id] = {k: copy.deepcopy(S.get(k)) for k in self.U["state_keys"]}
            self._props[m.exec_id] = {k: copy.deepcopy(self._p[k]) for k in ("action_type", "arguments", "arguments_sha256")}
            self._save_pre()
        self._last_evidence = ev
        self._self_check(ev)
        return ev

    # ---------------------------------------------------------------- self-check (spec §11)
    # the composite shape each stage's schema expects for the part the pack supplies (decision.py wires the rest)
    @staticmethod
    def _schema_view(stage, rec):
        if stage == "R": return "R", {"R": rec}
        if stage == "SIGMA": return "SIGMA", {k: v for k, v in rec.items() if k not in ("order_index", "crit_damage")}
        if stage == "FRAMING": return "FRAMING", {k: v for k, v in rec.items() if k != "framing_evidence_requests"}
        if stage == "CONSTRAINTS": return "CONSTRAINTS", {"candidates": [{"id": c, **r} for c, r in rec["records"].items()]}
        return stage, rec

    def _self_check(self, ev):
        """Every field written exists in the schema with a valid type and vocabulary. A finding is a pack defect: no evidence is
        returned and the cycle fails closed (V1). A field the runtime itself wires in (chained) is reported MISSING by the schema
        and is not the pack's."""
        for key, rec in ev.items():
            stage, view = self._schema_view(key, rec)
            findings = _schema.validate(stage, view)
            own = [x for x in findings if not str(x.get("kind", "")).startswith("MISSING")]
            if own: raise AdapterError(f"pack self-check failed at {key}: {own[:3]}")

    # ---------------------------------------------------------------- policy and ε context
    def policy(self, candidate_id):
        base = {"hold_exit_field": "PRESENT", "stop_binding": "DECIDED", "can_cease": True, "adaptation_rules": [],
                "declared_milestones": ["m1"], "staged": False}
        hold = lambda name: {"type": "STATES", "states": [{"id": name, "kind": "HOLD", "entry_conditions_hold": True, "phase": None}],
                             "binding": {"LIMIT_EXPIRED": name, "INSUFFICIENT": name, "GOVERNANCE_BLOCKED": name}}
        if candidate_id == "WAIT":
            return {**base, "id": "WAIT", "family_id": "F-cont", "preconditions": {"timing": True}, "hold_exit": hold("wait")}
        m = self._map
        if m is not None and m.status == "OK" and candidate_id == m.exec_id:
            return {**base, "id": candidate_id, "family_id": "F-exec", "preconditions": {"resources": True, "access": True, "timing": True},
                    "hold_exit": hold("hold_call")}
        return None

    def _exec_for(self, policy_id):
        """The mapping for an EXEC id: the current proposal's, else the earlier proposal found through the store (V5)."""
        m = self._map
        if m is not None and m.status == "OK" and m.exec_id == policy_id: return m
        parts = str(policy_id).split(":")
        if len(parts) != 3 or parts[2] != "EXEC": return None
        prior = self._lookup(parts[1])
        mm = self._classify({**prior}) if prior is not None else None
        if mm is not None and mm.status == "OK" and mm.exec_id == policy_id: return mm
        # the store finds only the latest proposal with these arguments; another action class with the same arguments hides this
        # one (finding F-M15), so the pack falls back to the proposal it kept itself when it first mapped this id
        kept = self._props.get(policy_id)
        if not isinstance(kept, dict): return None
        try:
            mm = self._classify({**kept})
        except (KeyError, TypeError):
            return None
        return mm if mm.status == "OK" and mm.exec_id == policy_id else None

    def context(self, policy_id, check, t, state):
        S = state.get("S") if isinstance(state, dict) else None
        S = S if isinstance(S, dict) else {}
        if policy_id == "WAIT":
            if check in ("ENTRY", "CONTINUATION"):
                return {"preconditions": None, "hard_constraint_blocks": False, "continuation_sufficient": True, "phase": None,
                        "open_decision_material_choice": None, "completion": None}
            return None
        m = self._exec_for(policy_id)
        if m is None: return None
        if check in ("ENTRY", "CONTINUATION"):
            m.args = m.args
            pre = {n: _expr.evaluate(e, m.args, S) is True for n, e in m.cls["preconditions"].items()}
            hard = [i for i in m.cls["hard"] if _expr.evaluate(i["expr"], m.args, S) is not True]
            return {"preconditions": pre, "hard_constraint_blocks": bool(hard), "continuation_sufficient": all(pre.values()),
                    "phase": None, "open_decision_material_choice": None, "completion": None}
        if check == "COMPLETION":
            pre = self._pre.get(policy_id)
            met = False
            if pre is not None:
                met = True
                for key, e in m.cls["effect"].items():
                    d = _expr.evaluate(e, m.args, pre)
                    cur, was = S.get(key), pre.get(key)
                    if d is None or not _isnum(cur) or not _isnum(was) or _fr(cur) - _fr(was) != _fr(d): met = False
            return {"preconditions": None, "hard_constraint_blocks": False, "continuation_sufficient": True, "phase": None,
                    "open_decision_material_choice": None,
                    "completion": {"completion_condition_met": met, "staged": False, "stage_boundary_complete": True,
                                   "milestones_reached": ["m1"] if met else []},
                    "at_completion_point": met}
        return None

    # ---------------------------------------------------------------- the environment's realized effect (spec §8)
    def effect_event(self, state):
        """The one realized event for the cycle: the EXEC candidate's F4 delta, named by the class. None if no EXEC exists or the
        delta cannot be computed (it cannot then have been selected as executable)."""
        m = self._map
        S = state.get("S") if isinstance(state, dict) else {}
        if m is None or m.status != "OK": return None
        delta = {}
        for key, e in m.cls["effect"].items():
            v = _expr.evaluate(e, m.args, S or {})
            if v is None: return None
            delta[key] = nd(v)
        return {"event": m.cls["effect_name"], "delta": delta, "policy": m.exec_id, "source": "OWN"}


class PackEnvironment:
    """The environment plug-in the pack ships with: reports the proposal's own effect as the cycle's realized event (spec §8; the
    host's receipt and the next state-sync, not this event, are what the real deployment relies on)."""

    def __init__(self, pack):
        self.pack = pack

    def begin(self, index):
        pass

    def realize(self, t, attempts, state):
        e = self.pack.effect_event(state)
        if e:
            # Build 268A (F-M14, ruling G-5): the effect of a new entry names its episode, which is "<policy>@<t>" (execution.py), so
            # it pairs with exactly that entry's admission even when an earlier open episode of the same policy also holds one.
            e = {**e, "episode": f"{e['policy']}@{t}"}
        return {"realized": [e] if e else [], "projected_only": [], "unknown": []}
