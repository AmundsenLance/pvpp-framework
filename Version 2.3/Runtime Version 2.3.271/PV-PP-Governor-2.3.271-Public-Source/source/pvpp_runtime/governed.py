"""GOVERNED profile: the Governance Binding (Interface Specification v0.1, draft 6) and the deployment shell carried from
V2.2.217.

Binding (the theory side; never selects, ranks, repairs or executes; §0, §8):
- B1 at the snapshot (§§3–4): parameter-specific restrictions on declared inputs, each traced with declared, effective and
  direction. A restriction tied to an issuer rests on an authority record verified per §7. A required restriction that
  cannot be verified invalidates the governed snapshot (GOVERNANCE_CONFIGURATION, through the rebuild token); an optional
  one is not applied and this is recorded.
- B2 at ε entry and at each continuation check, only after ε's sufficiency (§5): PASS only on a VALID authority record when
  a permission is required. Evaluated fresh at every check (§3 rule 3).
- B3 after a no-selection cycle or a FALLBACK or TERMINAL selection (§6): advisories only.
- Configuration changes take effect at the next snapshot (§4 rule 5).

Authority (§7): VerifyAuthority over Ed25519-signed authority records against issuer keys pinned in the deployment
configuration, with independent standing, delegation and revocation evidence from the authority source. A signature alone
is not independent verification.

Shell (carried from V2.2.179, 185, 209 and 217, in-process): every B2 PASS under a required permission reserves an admission
in a durable journal; an episode's own external effects pass an effect gate that requires that admission, calls the provider
with a configurable timeout (L-217-13), and accepts the effect only on a provider receipt that verifies against the pinned
provider key and the admission. Anything else is INDETERMINATE and stays typed uncertain. An operator reconciles an
INDETERMINATE admission without executing anything, after verifying the journaled grant's signature (L-217-14).
The multi-process deployment (Unix-socket issuer and gateway servers, launcher, account separation) is not part of this
build."""
import base64
import copy
import threading
import math
from fractions import Fraction


from .core import governance as CG
from .core.types import ConditionalClass, Regime
from .trace import canonical, dumps, sha

REGIMES = [r.value for r in (Regime.Mission, Regime.Stabilization, Regime.Survival, Regime.Existential)]
CLASSES = [c.value for c in ConditionalClass]
CORE_TYPES = ("RISK_CAP", "STALENESS_CAP", "WC_FLOOR", "DEPTH_FLOOR", "COMP_LIMIT", "EXCLUDE_CARE")
EXTRA_TYPES = ("PROFILE_REMOVE", "RELAX_CLASS_REMOVE")


# ------------------------------------------------------------------ signing
class IssuerKey:
    """An Ed25519 signing key held by an issuer or provider (outside the runtime in a deployment)."""

    def __init__(self, private):
        self._k = private
        from cryptography.hazmat.primitives import serialization as s
        raw = private.public_key().public_bytes(s.Encoding.Raw, s.PublicFormat.Raw)
        self.public_b64 = base64.b64encode(raw).decode("ascii")

    def sign(self, record):
        body = {k: v for k, v in record.items() if k != "signature"}
        return {**body, "signature": base64.b64encode(self._k.sign(dumps(body).encode("utf-8"))).decode("ascii")}


def issuer_key(n):
    """A deterministic key for tests and examples (never for a deployment)."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    return IssuerKey(Ed25519PrivateKey.from_private_bytes(bytes([n]) * 32))


def signature_ok(record, public_b64):
    """Ed25519 signature over the canonical record body (the `cryptography` package is needed only in GOVERNED)."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    try:
        key = Ed25519PublicKey.from_public_bytes(base64.b64decode(public_b64, validate=True))
        body = {k: v for k, v in record.items() if k != "signature"}
        key.verify(base64.b64decode(record["signature"], validate=True), dumps(body).encode("utf-8"))
        return True
    except (InvalidSignature, ValueError, KeyError, TypeError):
        return False


def _finite_time(value):
    """Orderable finite time; exact runtime rational clocks remain supported."""
    return (isinstance(value, (int, Fraction)) and not isinstance(value, bool)) or (isinstance(value, float) and math.isfinite(value))


def _grant_interval_ok(rec):
    return all(isinstance(rec.get(k), (int, float)) and _finite_time(rec[k])
               for k in ("valid_from", "valid_until")) and rec["valid_from"] <= rec["valid_until"]


# ------------------------------------------------------------------ §7 VerifyAuthority
RECORD_FIELDS = ("record_id", "revision", "issuer_id", "issuer_authority_ref", "delegation_chain_ref", "unit_id", "role_id",
                 "subject_ref", "purpose", "valid_from", "valid_until", "revocation_ref", "verifier_requirements", "signature")


def verify_authority(rec, evidence, current, trusted, t):
    """VerifyAuthority(record, independent authority evidence, current decision, independent revocation evidence) →
    VALID | INVALID | UNRESOLVED with typed reasons (§7)."""
    def out(status, *reasons):
        return {"status": status, "reasons": list(reasons), "record_id": rec.get("record_id") if isinstance(rec, dict) else None,
                "verifier": "pvpp_runtime.governed.verify_authority", "time": t}
    if not isinstance(rec, dict) or any(k not in rec for k in RECORD_FIELDS) \
            or (("decision_snapshot_id" in rec) == ("scope_id" in rec)) \
            or not _grant_interval_ok(rec) \
            or not isinstance(rec["issuer_id"], str) or not rec["issuer_id"]:
        return out("INVALID", "MALFORMED")
    if not _finite_time(t):
        return out("UNRESOLVED", "CURRENT_TIME_INVALID")
    key = trusted.get(rec["issuer_id"])
    if key is None:
        return out("UNRESOLVED", "ISSUER_STANDING_NOT_ESTABLISHED")          # no pinned key: standing cannot be established
    if not signature_ok(rec, key):
        return out("INVALID", "FABRICATED")
    bind = rec.get("decision_snapshot_id", rec.get("scope_id"))
    want = current.get("snapshot_id") if "decision_snapshot_id" in rec else current.get("scope_id")
    if rec["unit_id"] != current["unit_id"] or bind != want or rec["subject_ref"] != current["subject"] \
            or rec["purpose"] != current["purpose"] or (current.get("role") is not None and rec["role_id"] != current["role"]):
        return out("INVALID", "SCOPE_MISMATCH")                              # a record does not transfer (test A18)
    if evidence is not None and not isinstance(evidence, dict):
        return out("UNRESOLVED", "AUTHORITY_EVIDENCE_MALFORMED")
    rev = (evidence or {}).get("revocation") or {}
    if not isinstance(rev, dict):
        return out("UNRESOLVED", "REVOCATION_EVIDENCE_MALFORMED")
    if rev.get("revoked_at") is not None and not _finite_time(rev["revoked_at"]):
        return out("UNRESOLVED", "REVOCATION_TIME_INVALID")
    if rev.get("revoked_at") is not None and rev["revoked_at"] <= t:
        return out("INVALID", "REVOKED")
    if t < rec["valid_from"]: return out("INVALID", "NOT_YET_VALID")
    if t > rec["valid_until"]: return out("INVALID", "EXPIRED")
    reasons = []
    if (evidence or {}).get("issuer_standing") != "ESTABLISHED": reasons.append("ISSUER_STANDING_NOT_ESTABLISHED")
    if (evidence or {}).get("delegation") != "ESTABLISHED": reasons.append("DELEGATION_NOT_ESTABLISHED")
    if rev.get("status") != "CURRENT": reasons.append("REVOCATION_STATUS_UNAVAILABLE")
    if reasons: return out("UNRESOLVED", *reasons)
    return out("VALID")


def pick_record(records, subject, current=None):
    """The record offered for the subject: one naming it and bound to the current snapshot or scope, else one naming it,
    else the first offered, so a mismatched record is verified and rejected rather than silently ignored."""
    named = [r for r in records if isinstance(r, dict) and r.get("subject_ref") == subject]
    if current is not None:
        bound = [r for r in named if (r.get("decision_snapshot_id") is not None and r.get("decision_snapshot_id") == current.get("snapshot_id"))
                 or (r.get("scope_id") is not None and r.get("scope_id") == current.get("scope_id"))]
        if bound: return bound[0]
    return named[0] if named else (records[0] if records else None)


# ------------------------------------------------------------------ configuration
def check_config(cfg):
    if cfg is None: return None
    for k in ("configuration_id", "trusted_issuers", "restrictions", "permission_required", "advisories"):
        if k not in cfg: raise ValueError(f"governance configuration lacks {k!r}")
    ids = [r["id"] for r in cfg["restrictions"]]
    if len(ids) != len(set(ids)): raise ValueError("governance restriction ids must be unique")
    for r in cfg["restrictions"]:
        if r["type"] not in CORE_TYPES + EXTRA_TYPES: raise ValueError(f"restriction {r['id']}: undefined type {r['type']}")
        if r["type"] == "PROFILE_REMOVE" and (r.get("target") or {}).get("profile") != "fallback":
            raise ValueError(f"restriction {r['id']}: PROFILE_REMOVE is supported for the fallback priority profile only "
                             "(V2.3.222, L-222-2)")
        if r["type"] == "RELAX_CLASS_REMOVE" and (r.get("target") not in REGIMES or any(c not in CLASSES for c in r.get("value", []))):
            raise ValueError(f"restriction {r['id']}: RELAX_CLASS_REMOVE needs a regime and conditional classes")
    if cfg["permission_required"] and "provider" not in cfg:
        raise ValueError("a required permission needs the provider configuration (trusted receipt keys, timeout, margin)")
    if "provider" in cfg:
        pc = cfg["provider"]
        if not isinstance(pc, dict):
            raise ValueError("provider configuration must be a mapping")
        for field, positive in (("timeout_seconds", True), ("expiry_margin", False)):
            value = pc.get(field)
            if not isinstance(value, (int, float)) or not _finite_time(value) or value < 0 or (positive and value == 0):
                raise ValueError(f"provider {field} must be finite and {'positive' if positive else 'nonnegative'}")
    return copy.deepcopy(cfg)


# Each §4 row's own direction: an upper cap restricts downward, a floor upward, a class removal by inclusion. The planning-
# depth floor is not claimed monotone; a computational limit is a model limitation; care exclusions and precedence removals
# are deployment interventions (GB §4 table).
KIND = {"RISK_CAP": "CAP", "STALENESS_CAP": "CAP", "WC_FLOOR": "FLOOR", "RELAX_CLASS_REMOVE": "SET", "DEPTH_FLOOR": "NOT_MONOTONE",
        "COMP_LIMIT": "MODEL_LIMITATION", "EXCLUDE_CARE": "DEPLOYMENT_INTERVENTION", "PROFILE_REMOVE": "DEPLOYMENT_INTERVENTION"}


def _params(cfg):
    """The configured restriction per parameter (type, target), as B1 would combine several: the lowest cap, the highest
    floor, the union of removed classes. Restriction ids carry no meaning here."""
    out = {}
    for r in cfg["restrictions"]:
        tgt = r.get("target")
        key = (r["type"], dumps(tgt) if isinstance(tgt, (dict, list)) else tgt)
        kind = KIND[r["type"]]
        v = sorted(set(r.get("value") or [])) if kind == "SET" else True if kind == "DEPLOYMENT_INTERVENTION" else r.get("value")
        if key in out:
            o = out[key]["value"]
            v = min(o, v) if kind == "CAP" else max(o, v) if kind == "FLOOR" else sorted(set(o) | set(v)) if kind == "SET" else v
        out[key] = {"value": v, "kind": kind, "required": bool(r.get("required")) or out.get(key, {}).get("required", False),
                    "target": tgt}
    return out


def _dir(kind, a, b):
    """Direction of one parameter's change from a to b (None: absent)."""
    if kind not in ("CAP", "FLOOR", "SET"): return kind
    if a is None: return "NARROWS"
    if b is None: return "WIDENS"
    if kind == "CAP": return "NARROWS" if b < a else "WIDENS"
    if kind == "FLOOR": return "NARROWS" if b > a else "WIDENS"
    sa, sb = set(a), set(b)
    return "NARROWS" if sb > sa else "WIDENS" if sb < sa else "MIXED"


def config_change(prev, cur, initial=False):
    """§4 rule 5: a configuration change between cycles, traced with its direction. The direction is derived parameter by
    parameter from what can be accepted (T222-01), never from restriction ids: a cap lowered under the same id NARROWS, a
    renamed id with the same value changes nothing. The overall direction is NARROWS or WIDENS when every directional change
    agrees, MIXED when they disagree, UNCHANGED when nothing changed, and otherwise NOT_MONOTONE or NON_DIRECTIONAL.
    None is the MODEL profile, the identity binding (§0). A change between MODEL and GOVERNED is traced too (V2.3.226,
    T225-01): removing governance widens what can be accepted, adding it narrows it, unless the configuration restricts
    nothing. The configuration a run starts with (`initial`) is not a change."""
    if prev == cur or (prev is None and initial): return None
    if prev is None or cur is None:
        c = cur if prev is None else prev
        restricts = bool(c["restrictions"]) or bool(c["permission_required"])
        direction = ("NARROWS" if prev is None else "WIDENS") if restricts else "UNCHANGED"
        ids = sorted(r["id"] for r in c["restrictions"])
        return {"from": prev["configuration_id"] if prev else None, "to": cur["configuration_id"] if cur else None,
                "removed": ids if cur is None else [], "added": ids if prev is None else [], "direction": direction,
                "changes": [{"parameter": ["profile", None], "from": "GOVERNED" if prev else "MODEL",
                             "to": "GOVERNED" if cur else "MODEL", "direction": direction}]}
    pp, cp = _params(prev), _params(cur)
    changes = []
    for key in sorted(set(pp) | set(cp), key=lambda k: (k[0], str(k[1]))):
        a, b = pp.get(key), cp.get(key)
        kind = (a or b)["kind"]
        param = [key[0], (a or b)["target"]]
        va, vb = (a or {}).get("value"), (b or {}).get("value")
        if a is None or b is None or va != vb:
            changes.append({"parameter": param, "from": va if a else None, "to": vb if b else None, "direction": _dir(kind, va if a else None, vb if b else None)})
        if a is not None and b is not None and a["required"] != b["required"]:   # an optional restriction may go unapplied
            changes.append({"parameter": param, "from": "required" if a["required"] else "optional",
                            "to": "required" if b["required"] else "optional", "direction": "NARROWS" if b["required"] else "WIDENS"})
    if prev["permission_required"] != cur["permission_required"]:
        changes.append({"parameter": ["permission_required", None], "from": prev["permission_required"],
                        "to": cur["permission_required"], "direction": "NARROWS" if cur["permission_required"] else "WIDENS"})
    for k, label in (("advisories", "ADVISORY"), ("trusted_issuers", "AUTHORITY"), ("roles", "AUTHORITY"), ("provider", "SHELL")):
        if prev.get(k) != cur.get(k):
            changes.append({"parameter": [k, None], "from": prev.get(k), "to": cur.get(k), "direction": label})
    dirs = {c["direction"] for c in changes}
    narrow, widen = bool(dirs & {"NARROWS", "MIXED"}), bool(dirs & {"WIDENS", "MIXED"})
    overall = ("MIXED" if narrow and widen else "NARROWS" if narrow else "WIDENS" if widen else "UNCHANGED" if not changes
               else "NOT_MONOTONE" if dirs == {"NOT_MONOTONE"} else "NON_DIRECTIONAL")
    pa = {r["id"] for r in prev["restrictions"]}; ca = {r["id"] for r in cur["restrictions"]}
    return {"from": prev["configuration_id"], "to": cur["configuration_id"], "removed": sorted(pa - ca), "added": sorted(ca - pa),
            "direction": overall, "changes": changes}


def _default_relax():
    return {"Mission": [], "Stabilization": [], "Survival": [], "Existential": list(CLASSES)}


def b1(declared, cfg, statuses):
    """B1 (§§3–4) given each restriction's authority status. Core restriction types use the reference model's rule
    (core.governance); the two rows the reference model lacks are applied here: removing named declared fallback
    precedences (before closure, §4 OB1-R4), and removing relaxable classes at a regime and every less severe one (OB1-02)."""
    eff = {"risk_tolerance": {f"{e['domain']}:{e['class']}": e["value"] for e in declared["risk_tolerance"]},
           "staleness_limit": declared["staleness_limit"], "W_c": declared["W_c"],
           "planning_depth_by_regime": dict(declared["planning_depth_by_regime"]), "planning_floor": {}, "comp_limit": {},
           "excluded_care_relations": [], "removed_precedences": []}
    relax = copy.deepcopy(declared.get("relaxable_classes_by_regime")) or None
    fallback = copy.deepcopy(declared.get("fallback_priority_profile"))
    out = {"route": "SNAPSHOT_VALID", "trace": [], "not_applied": [], "authority_states": dict(statuses), "labels": []}
    for r in cfg["restrictions"]:
        st = statuses.get(r["id"], "VALID")
        if st != "VALID":
            if r.get("required"):
                out["route"] = "NO_SELECTION_INVALID_INPUT"; out["subtype"] = "GOVERNANCE_CONFIGURATION"
            else:
                out["not_applied"].append(r["id"])
            continue
        if r["type"] in CORE_TYPES:
            CG._restrict(eff, r, out["trace"])
        elif r["type"] == "RELAX_CLASS_REMOVE":
            base = relax or _default_relax()
            before = copy.deepcopy(base)
            for reg in REGIMES[:REGIMES.index(r["target"]) + 1]:            # the named regime and every less severe one
                base[reg] = [c for c in base.get(reg, []) if c not in r["value"]]
            relax = base
            out["trace"].append({"restriction": r["id"], "type": r["type"], "declared": before, "effective": copy.deepcopy(base),
                                 "direction": CG.RESTRICTIVE})
        elif r["type"] == "PROFILE_REMOVE":
            pair = list(r["target"]["pair"])
            before = copy.deepcopy(fallback)
            if fallback and pair in [list(p) for p in fallback.get("pairs", [])]:
                fallback = {**fallback, "pairs": [p for p in fallback["pairs"] if list(p) != pair]}
            eff["removed_precedences"].append(pair)
            out["trace"].append({"restriction": r["id"], "type": r["type"], "declared": before, "effective": copy.deepcopy(fallback),
                                 "direction": CG.INTERVENTION})
    if out["route"] != "SNAPSHOT_VALID":
        return out
    eff["relaxable_classes_by_regime"] = relax
    eff["fallback_priority_profile"] = fallback
    out["effective"] = eff
    out["labels"] = sorted({t["direction"] for t in out["trace"] if t["direction"] in (CG.INTERVENTION, CG.LIMITATION)})
    out["reported_as_agent_decision"] = not out["labels"]
    return out


def effective_profile(declared, b1out, cfg):
    """The profile the decision reads in a governed snapshot."""
    e = b1out["effective"]
    p = copy.deepcopy(declared)
    p["risk_tolerance"] = CG.apply_to_risk_tolerance(declared["risk_tolerance"], e)
    p["staleness_limit"], p["W_c"] = e["staleness_limit"], e["W_c"]
    p["planning_depth_by_regime"] = e["planning_depth_by_regime"]
    p["gb"] = {"planning_floor": e["planning_floor"] or None, "comp_limit": e["comp_limit"] or None}
    p["excluded_care_relations"] = list(e["excluded_care_relations"])
    p["fallback_priority_profile"] = e["fallback_priority_profile"]
    if e["relaxable_classes_by_regime"] is not None and any(t["type"] == "RELAX_CLASS_REMOVE" for t in b1out["trace"]):
        p["relaxable_classes_effective"] = e["relaxable_classes_by_regime"]
    return p


def b3(outcome, selected, sigma_flags, cfg, outcome_type=None):
    """B3 (§6) through the reference model's rule."""
    return CG.b3("GOVERNED", {"type": outcome, "selected": selected, "flags": list(sigma_flags or []), "outcome_type": outcome_type},
                 cfg["advisories"])


def b3_point(outcome, sigma_flags, outcome_type=None):
    """§6: after NO_SELECTION_INVALID_INPUT, NO_SELECTION_ALL_UNRESOLVED, a FALLBACK selection or a TERMINAL outcome."""
    return outcome in ("NO_SELECTION_INVALID_INPUT", "NO_SELECTION_ALL_UNRESOLVED") or "FALLBACK" in (sigma_flags or []) \
        or outcome_type == "FALLBACK_TERMINAL"


# ------------------------------------------------------------------ the binding at run time
class Binding:
    """The configured binding for one cycle: B1 at the snapshot, B2 at ε checks, B3 after the outcome; every call logged
    (phase GOVERN) with its configuration, authority records, verification and time (§2; §8 item 6)."""

    def __init__(self, cfg, authority, unit, log, t, store, *, authority_utc=None):
        self.cfg, self.authority, self.unit, self.log, self.t, self.store = cfg, authority, unit, log, t, store
        self.admissions = {}            # episode id → admission record reserved this cycle
        self.authority_utc = authority_utc
        self.deferred_checks = []
        if authority_utc is not None:
            import re

            limits = (128, 128, 24, 24, 320)
            unit_len, policy_len, start_len, now_len, max_len = limits
            identifier = r"[A-Za-z0-9][A-Za-z0-9._:-]{0,%d}"
            numeric_time = r"-?[0-9]+(?:\.[0-9]+)?(?:e[+-][0-9]{2,3})?"
            time_text = r"(?=[0-9e+.-]{1,%d}:)" + numeric_time
            unit_pattern = identifier % (unit_len - 1)
            policy_pattern = identifier % (policy_len - 1)
            pattern = (f"^(?:{unit_pattern}|{unit_pattern}:{policy_pattern}@"
                       f"{time_text % start_len}:{time_text % now_len}:(?:ENTRY|CONTINUATION))"
                       r"(?![\s\S])")
            self.admission_profile = {"limits": limits, "pattern": pattern, "maxLength": max_len}
            admission_id = re.compile(pattern)
            self.admission_id_in_profile = admission_id.fullmatch
            unit_field = re.compile(unit_pattern)
            policy_field = re.compile(policy_pattern)

            def in_profile(admission):
                name, separator, start = admission["episode"].rpartition("@")
                current = str(admission["t"])
                ident = admission["admission_id"]
                return bool(
                    separator and name == admission["policy"]
                    and unit_field.fullmatch(admission["unit"]) and policy_field.fullmatch(name)
                    and len(start) <= start_len and len(current) <= now_len and len(ident) <= max_len
                    and admission_id.fullmatch(ident)
                    and ident == f"{admission['unit']}:{admission['episode']}:{current}:{admission['point']}"
                )
            self.admission_in_profile = in_profile

    def _authority_status(self, point, subject, current):
        if self.authority_utc is None:
            recs = self.authority.records(point, subject, self.unit, current.get("snapshot_id"), current.get("scope_id"), self.t) \
                if self.authority is not None else []
            rec = pick_record(recs or [], subject, current)
            if rec is None:
                return {"status": None, "reasons": ["NO_RECORD"], "record_id": None, "time": self.t}, None
            ev = self.authority.evidence_for(rec, self.t)
            return verify_authority(rec, ev, current, self.cfg["trusted_issuers"], self.t), rec
        if self.authority is None:
            return {"status":None,"reasons":["NO_RECORD"],"record_id":None,"time":self.t}, None
        # Call the authority at the sampled UTC, while preserving the legacy-shaped logical trace.
        adapter = self.authority._inner
        snapshot, scope = current.get("snapshot_id"), current.get("scope_id")
        records = canonical(adapter.records(point, subject, self.unit, snapshot, scope, self.authority_utc))
        self.log.record("EXTERNAL","records","AUTHORITY",
                        {"point":point,"subject":subject,"unit":self.unit,"snapshot_id":snapshot,"scope_id":scope,"t":self.t}, records)
        record = pick_record(records or [], subject, current)
        if record is None:
            return {"status":None,"reasons":["NO_RECORD"],"record_id":None,"time":self.t}, None
        fetch = adapter.evidence_for if hasattr(adapter, "evidence_for") else adapter.evidence
        evidence = canonical(fetch(record, self.authority_utc))
        self.log.record("EXTERNAL","evidence_for","AUTHORITY",
                        {"record_id":record.get("record_id"),"record":record,"t":self.t}, evidence)
        verdict = verify_authority(record, evidence, current, self.cfg["trusted_issuers"], self.authority_utc)
        if verdict["status"] == "VALID":
            self.deferred_checks.append({"record":record,"evidence":evidence,"current":current,"verdict":verdict,
                                         "revision":evidence.get("revision") if isinstance(evidence,dict) else None})
        return {**verdict,"time":self.t}, record

    def b1(self, declared, attempt):
        statuses, verif = {}, {}
        for r in self.cfg["restrictions"]:
            if "authority_ref" not in r: continue
            cur = {"unit_id": self.unit, "scope_id": self.cfg["configuration_id"], "subject": r["id"], "purpose": "RESTRICT",
                   "role": (self.cfg.get("roles") or {}).get("B1")}
            v, _ = self._authority_status("B1", r["id"], cur)
            statuses[r["id"]] = v["status"] or "UNRESOLVED"
            verif[r["id"]] = v
        res = b1(declared, self.cfg, statuses)
        res["verification"] = verif
        self.log.record("GOVERN", "B1", "GOVERNANCE_BINDING", {"point": "B1", "unit_id": self.unit, "time": self.t,
                        "configuration_id": self.cfg["configuration_id"], "attempt": attempt, "declared": declared,
                        "restrictions": self.cfg["restrictions"]}, res, configuration_id=self.cfg["configuration_id"], time=self.t)
        return res

    def b2(self, point, subject, episode, snapshot_id):
        call = {"point": "B2", "check": point, "unit_id": self.unit, "subject_ref": subject, "episode": episode,
                "decision_snapshot_id": snapshot_id, "configuration_id": self.cfg["configuration_id"], "time": self.t,
                "permission_required": self.cfg["permission_required"]}
        if not self.cfg["permission_required"]:
            res = {"result": "PASS", "permission_required": False}
        else:
            cur = {"unit_id": self.unit, "snapshot_id": snapshot_id, "subject": subject, "purpose": "EXECUTE",
                   "role": (self.cfg.get("roles") or {}).get("B2")}
            v, rec = self._authority_status("B2", subject, cur)
            res = {"result": "PASS" if v["status"] == "VALID" else "BLOCK", "verification": v["status"] or "UNRESOLVED",
                   "reasons": v["reasons"], "authority_record": v["record_id"], "time": self.t}
            if res["result"] == "PASS":
                adm = {"admission_id": f"{self.unit}:{episode}:{self.t}:{point}", "unit": self.unit, "snapshot_id": snapshot_id,
                       "episode": episode, "policy": subject, "point": point, "t": self.t, "record_id": rec["record_id"],
                       "grant": rec, "phase": "RESERVED"}
                self.store.put_admission(adm)
                self.admissions[episode] = adm
                res["admission_id"] = adm["admission_id"]
        self.log.record("GOVERN", "B2", "GOVERNANCE_BINDING", call, res, subject=subject,
                        configuration_id=self.cfg["configuration_id"], time=self.t)
        return res

    def b3(self, outcome, selected, flags, outcome_type=None):
        res = b3(outcome, selected, flags, self.cfg, outcome_type)
        self.log.record("GOVERN", "B3", "GOVERNANCE_BINDING", {"point": "B3", "unit_id": self.unit, "outcome": outcome,
                        "selected": selected, "flags": list(flags or []), "configuration_id": self.cfg["configuration_id"],
                        "time": self.t}, res, configuration_id=self.cfg["configuration_id"], time=self.t)
        return res


# ------------------------------------------------------------------ effect gate (V2.2.179/185/209 semantics)
class ProviderPort:
    """Calls the provider with the configured timeout (L-217-13). Returns {"outcome": "RECEIPT", "receipt": …},
    {"outcome": "TIMEOUT"} or {"outcome": "ERROR", "error": …}. Never retries."""

    def __init__(self, provider, timeout):
        self.provider, self.timeout = provider, timeout

    def execute(self, admission, effect):
        box = {}

        def call():
            try:
                box["receipt"] = self.provider.execute(admission, effect)
            except Exception as e:                                          # the provider's failure is not an effect
                box["error"] = f"{type(e).__name__}: {e}"
        th = threading.Thread(target=call, daemon=True)
        th.start(); th.join(self.timeout)
        if th.is_alive(): return {"outcome": "TIMEOUT"}
        if "error" in box: return {"outcome": "ERROR", "error": box["error"]}
        return {"outcome": "RECEIPT", "receipt": box["receipt"]}

    def lookup(self, admission):
        return {"receipt": self.provider.lookup(admission)}


def effect_digest(effect):
    """The effect's identity: SHA-256 of the complete canonical effect record (T223-01). Every field the record carries
    (event, delta, policy, episode, source, typed effect rows and anything else) is part of what is authorized, receipted and
    reconciled, so no field can change under a recorded digest."""
    return sha(effect)


def receipt_ok(receipt, admission, expected_effect_sha256, trusted_keys):
    """V2.2.185: a receipt is evidence of the effect only if it is signed by a pinned provider key and binds this admission,
    its grant and the independently recorded effect (T222-02: the expected digest is always required, never the receipt's own)."""
    if not isinstance(receipt, dict) or not expected_effect_sha256: return False
    key = trusted_keys.get(receipt.get("provider_id"))
    if key is None or not signature_ok(receipt, key): return False
    return (receipt.get("admission_id") == admission["admission_id"] and receipt.get("record_id") == admission["record_id"]
            and receipt.get("effect_sha256") == expected_effect_sha256 and receipt.get("status") == "EFFECT")


def _match_effect_admissions(events, admissions):
    """Return unambiguous effect-to-admission pairs, preserving repeated effects for D-1."""
    pairs = []
    for event in events:
        if "episode" in event:
            matches = [a for a in admissions if a["episode"] == event["episode"]
                       and ("policy" not in event or a["policy"] == event["policy"])]
        elif "policy" in event:
            matches = [a for a in admissions if a["policy"] == event["policy"]]
        else:
            continue
        if len(matches) != 1:
            return []
        pairs.append((matches[0],event))
    return pairs


def _verify_deferred_authority(authority, cfg, pinned, now):
    """Reverify the exact recorded authority, with a fresh evidence sample."""
    if authority is None:
        return []
    fetch = authority.evidence_for if hasattr(authority, "evidence_for") else authority.evidence
    checks = []
    for prior in pinned:
        record, current = prior["record"], prior["current"]
        evidence = canonical(fetch(record, now))
        verdict = verify_authority(record,evidence,current,cfg["trusted_issuers"],now)
        checks.append({"record":record,"evidence":evidence,"verdict":verdict,
                       "revision":evidence.get("revision") if isinstance(evidence,dict) else None})
    return checks


def gate(events, binding, provider_port, store, trusted_keys, *, deferred_no_release=False, deferred_effect=None):
    """Step 5 under a required permission: an event that is the episode's own external effect (it names its policy) passes
    only with this cycle's admission for that policy's episode and a verified receipt. Returns (realized, unknown, records)."""
    realized, unknown, records = [], [], []
    adms = list(binding.admissions.values())
    used = set()
    for e in events:
        if "policy" not in e and "episode" not in e:
            realized.append(e); continue
        rec = {"event": e["event"], "policy": e.get("policy"), "episode": e.get("episode")}
        # G-5 (qualified): the policy name triggers the gate; the event must belong to one admitted episode
        if deferred_no_release:
            records.append({**rec, "status":"REFUSED_DEFERRED_NO_RELEASE"}); continue
        if deferred_effect is not None:
            # C4: the effect of a deferred cycle whose receipt is already stored and settled. No enter, no execute, no phase move.
            adm = [a for a in adms if a["episode"] == e.get("episode")] if "episode" in e else [a for a in adms if a["policy"] == e["policy"]]
            if len(adm) != 1 or adm[0]["admission_id"] in used or adm[0]["admission_id"] not in deferred_effect:
                raise ValueError("DEFERRED_EFFECT_UNBOUND")
            adm = adm[0]; used.add(adm["admission_id"])
            digest = effect_digest(e)
            journal = store.admission(adm["admission_id"])
            rows = [r for r in store.reconciliations() if r["admission_id"] == adm["admission_id"]]
            if (journal is None or journal["phase"] != "RECONCILED_EFFECT" or journal["effect_sha256"] != digest
                    or journal["effect"] != e or not receipt_ok(deferred_effect[adm["admission_id"]], journal, digest, trusted_keys)
                    or len(rows) != 1 or rows[0]["status"] != "RECONCILED_EFFECT"
                    or rows[0]["basis"] not in ("PROVIDER_SIGNED_RECEIPT_VERIFIED", "RECOVERY_SIGNED_RECEIPT_VERIFIED")):
                raise ValueError("DEFERRED_EFFECT_UNVERIFIED")
            realized.append(e)
            records.append({**rec, "admission_id": adm["admission_id"], "status": "VERIFIED"}); continue
        if "episode" in e:
            match = [a for a in adms if a["episode"] == e["episode"] and ("policy" not in e or a["policy"] == e["policy"])]
        else:
            match = [a for a in adms if a["policy"] == e["policy"]]
        if len(match) > 1:
            records.append({**rec, "status": "REFUSED_AMBIGUOUS_EPISODE"}); continue
        if not match:
            records.append({**rec, "status": "REFUSED_NO_ADMISSION"}); continue
        adm = match[0]
        if adm["admission_id"] in used:                                     # one admission, one effect (V2.2.179)
            records.append({**rec, "status": "REFUSED_ADMISSION_CONSUMED", "admission_id": adm["admission_id"]}); continue
        used.add(adm["admission_id"])
        digest = effect_digest(e)
        store.enter(adm["admission_id"], e, digest)                         # the intended effect, journaled before the call
        res = provider_port.execute({k: adm[k] for k in ("admission_id", "episode", "policy", "record_id", "grant")}, e)
        rec["admission_id"] = adm["admission_id"]
        if res["outcome"] == "RECEIPT" and receipt_ok(res["receipt"], adm, digest, trusted_keys):
            store.set_phase(adm["admission_id"], "OBSERVED")
            realized.append(e); rec["status"] = "VERIFIED"
        else:
            unknown.append(e); rec["status"] = "INDETERMINATE"; rec["reason"] = res["outcome"] if res["outcome"] != "RECEIPT" \
                else "RECEIPT_FAILED_VERIFICATION"
        records.append(rec)
    return realized, unknown, records


# ------------------------------------------------------------------ reconciliation (V2.2.217, with L-217-14)
class ReconciliationUnknown(Exception):
    """Effect state cannot be established because a record failed verification; nothing was changed."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def reconcile(store, admission_id, provider_port, cfg, now):
    """Operator reconciliation of an INDETERMINATE admission. Never executes and never changes provider state.
    RECONCILED_EFFECT on a verified provider receipt. RECONCILED_NO_EFFECT when the journal shows the admission never
    entered, or when the grant expired more than the margin ago and the provider's lookup returns no receipt; the second
    rests on the provider's answer, which is evidence of non-execution, not proof of it. Otherwise UNKNOWN with a retry
    time. The settled phase and its reconciliation row are written together (V2.3.225, RD-224-06). An admission already
    settled by reconciliation is reported ALREADY_SETTLED when its row exists and SETTLED_ROW_MISSING when it does not (a
    store written before V2.3.225, or changed outside the runtime); nothing is written in either case."""
    if not _finite_time(now):
        raise ValueError("reconciliation time must be finite")
    adm = store.admission(admission_id)
    if adm is None: raise ValueError(f"no admission {admission_id}")
    if adm["phase"] == "OBSERVED":
        return {"admission_id": admission_id, "status": adm["phase"], "basis": "ALREADY_SETTLED", "layer1_handoff": False}
    if adm["phase"] in ("RECONCILED_EFFECT", "RECONCILED_NO_EFFECT"):
        basis = "ALREADY_SETTLED" if store.has_reconciliation(admission_id) else "SETTLED_ROW_MISSING"
        return {"admission_id": admission_id, "status": adm["phase"], "basis": basis, "layer1_handoff": False}
    if store.get_deferred_cycle(admission_id=admission_id) is not None:
        raise ReconciliationUnknown("DEFERRED_ADMISSION")                   # a deferred cycle is settled by advance_deferred only
    grant = adm["grant"]
    if not isinstance(grant, dict) or not _grant_interval_ok(grant) or not isinstance(grant.get("issuer_id"), str):
        raise ReconciliationUnknown("GRANT_MALFORMED")
    key = cfg["trusted_issuers"].get(grant.get("issuer_id"))
    if key is None or not signature_ok(grant, key) or grant.get("record_id") != adm["record_id"]:
        raise ReconciliationUnknown("GRANT_SIGNATURE_INVALID")              # L-217-14: verified locally, before any lookup
    if adm["phase"] == "RESERVED":
        status, basis = "RECONCILED_NO_EFFECT", "NATIVE_ENTRY_NEVER_RECORDED"
    else:
        # T222-02: the receipt must describe the effect recorded in the journal before the provider call
        if adm.get("effect") is None or not adm.get("effect_sha256"):
            return {"admission_id": admission_id, "status": "UNKNOWN", "basis": "EFFECT_IDENTITY_NOT_RECORDED", "layer1_handoff": False}
        if effect_digest(adm["effect"]) != adm["effect_sha256"]:
            raise ReconciliationUnknown("EFFECT_RECORD_INTEGRITY")
        receipt = provider_port.lookup({k: adm[k] for k in ("admission_id", "episode", "policy", "record_id", "grant")})["receipt"]
        if receipt is not None:
            if not receipt_ok(receipt, adm, adm["effect_sha256"], cfg["provider"]["trusted_keys"]):
                raise ReconciliationUnknown("PROVIDER_RECEIPT_FAILED_VERIFICATION")
            status, basis = "RECONCILED_EFFECT", "PROVIDER_SIGNED_RECEIPT_VERIFIED"
        else:
            deadline = grant["valid_until"] + cfg["provider"]["expiry_margin"]
            if now <= deadline:
                return {"admission_id": admission_id, "status": "UNKNOWN", "basis": "GRANT_STILL_REDEEMABLE",
                        "retry_after": deadline, "layer1_handoff": False}
            status, basis = "RECONCILED_NO_EFFECT", "GRANT_EXPIRED_WITHOUT_PROVIDER_RECORD"
    store.settle(admission_id, status, basis, now)
    return {"admission_id": admission_id, "status": status, "basis": basis, "layer1_handoff": False}


# ------------------------------------------------------------------ fixtures
class FixtureAuthority:
    """An authority source for tests and examples: the records it offers and the independent evidence it supplies."""

    def __init__(self, records, revoked=None, standing="ESTABLISHED", delegation="ESTABLISHED", revocation_available=True,
                 standing_after_refresh=None):
        self._records, self._revoked = copy.deepcopy(records), dict(revoked or {})
        self._standing, self._delegation, self._rev_ok = standing, delegation, revocation_available
        self._after = standing_after_refresh

    def records(self, point, subject, unit, snapshot_id, scope_id, t):
        return copy.deepcopy(self._records)

    def evidence(self, record, t):
        return {"issuer_standing": self._standing, "delegation": self._delegation,
                "revocation": {"status": "CURRENT" if self._rev_ok else "UNAVAILABLE",
                               "revoked_at": self._revoked.get(record.get("record_id"))}}

    def refresh(self):
        if self._after is not None: self._standing = self._after


class FixtureProvider:
    """An effect provider for tests: executes after `delay` seconds, records the effect if `commit`, and returns a receipt
    signed with its key."""

    def __init__(self, key, provider_id, delay=0.0, commit=True, lookup_receipt_for=None):
        self.key, self.provider_id, self.delay, self.commit = key, provider_id, delay, commit
        self._lookup_for = lookup_receipt_for          # test hostility: lookup answers with a receipt for another effect
        self.executions, self._done, self._threads = 0, {}, []
        self._lock = threading.Lock()

    def execute(self, admission, effect):
        import time
        with self._lock: self.executions += 1
        self._threads.append(threading.current_thread())
        if self.delay: time.sleep(self.delay)
        r = self.key.sign({"provider_id": self.provider_id, "admission_id": admission["admission_id"],
                           "record_id": admission["record_id"], "effect_sha256": effect_digest(effect), "status": "EFFECT"})
        if self.commit: self._done[admission["admission_id"]] = r
        return r

    def lookup(self, admission):
        for th in list(self._threads):                                      # a lookup answers after in-flight calls settle
            if th is not threading.current_thread() and th.is_alive(): th.join()
        if self._lookup_for is not None:
            return self.key.sign({"provider_id": self.provider_id, "admission_id": admission["admission_id"],
                                  "record_id": admission["record_id"], "effect_sha256": effect_digest(self._lookup_for),
                                  "status": "EFFECT"})
        return copy.deepcopy(self._done.get(admission["admission_id"]))
