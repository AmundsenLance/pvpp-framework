"""The Governance Frame (spec §6): load, load checks, hash and the reference Frame.

The Frame is one JSON document, hashed (SHA-256 of its canonical JSON) and pinned. The pack refuses to start on any load-check
failure or if the hash differs from the pin. Every number in the reference Frame is a REFERENCE TEST VALUE, not deployment
guidance. FrameError.code is the failed check ('PIN', 'STRUCTURE', 'G-1' .. 'G-7', 'TAU', 'XREF', 'WINDOW')."""
import copy, hashlib, json, os

from pvpp_runtime.core import schema as _schema
from . import args as _args, expr as _expr

HERE = os.path.dirname(os.path.abspath(__file__))
REFERENCE_PATH = os.path.join(HERE, "frames", "office_ops_reference_frame_v0.1.json")


class FrameError(ValueError):
    def __init__(self, code, message):
        super().__init__(f"{code}: {message}")
        self.code = code


def canonical_bytes(frame):
    return json.dumps(frame, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sha256(frame):
    return hashlib.sha256(canonical_bytes(frame)).hexdigest()


def _v(name):
    return _schema.VOCAB[name]


def _bad(code, msg): raise FrameError(code, msg)


def load(source, expected_sha256=None):
    """Load a Frame (path or dict), run every load check, return (frame, sha256, registry). `registry[unit][class_id]` records the
    seven governability tests (G-1..G-7) with True for each test the class passes; a class that fails any raises FrameError."""
    frame = copy.deepcopy(source) if isinstance(source, dict) else json.load(open(source, encoding="utf-8"))
    digest = sha256(frame)
    if expected_sha256 is not None and digest != expected_sha256:
        _bad("PIN", f"Frame sha256 {digest[:16]}... differs from the pin {str(expected_sha256)[:16]}...")
    for k in ("frame_id", "frame_version", "model_identity", "parameter_identity", "window", "revision", "profile", "R_thresholds",
              "phi_tau", "order", "declared_limits", "units"):
        if k not in frame: _bad("STRUCTURE", f"missing top-level part {k!r}")
    if not isinstance(frame["order"], dict) or set(frame["order"]) != {"EXEC", "WAIT"} or frame["order"]["EXEC"] == frame["order"]["WAIT"]:
        _bad("STRUCTURE", "order must give EXEC and WAIT distinct fixed positions (F8)")
    tau = frame["phi_tau"]
    if not (tau["tau_Stab"] < tau["tau_S"] < tau["tau_X"]): _bad("TAU", "phi tau values must satisfy tau_Stab < tau_S < tau_X")
    T = frame["R_thresholds"]
    if not (T["tau_H_X"] < T["tau_H_S"] < T["tau_H_Stab"]): _bad("TAU", "horizon thresholds must satisfy tau_H_X < tau_H_S < tau_H_Stab")
    depth = frame["profile"]["planning_depth_by_regime"]
    if frame["window"] < max(depth.values()): _bad("WINDOW", "the H window must cover the deepest planning depth")
    registry = {}
    for uid, unit in frame["units"].items():
        for k in ("state_keys", "domains", "classes", "family_gaps", "base_reach", "coverage_declared"):
            if k not in unit: _bad("STRUCTURE", f"unit {uid!r} lacks {k!r}")
        keys, doms = set(unit["state_keys"]), unit["domains"]
        for did, d in doms.items():
            if d["kind"] not in ("RESERVE", "PREDICATE"): _bad("STRUCTURE", f"domain {did!r}: unknown kind")
            if d["key"] not in keys: _bad("XREF", f"domain {did!r}: observation key {d['key']!r} is not a declared state key")
            if d["breach_reversibility"] not in _v("Reversibility"): _bad("G-6", f"domain {did!r}: breach reversibility undeclared")
            if d["kind"] == "RESERVE":
                if not isinstance(d.get("theta"), (int, float)) or d.get("k", 0) < 2 or d.get("hist_key") not in keys \
                        or not d.get("phi_buffer", 0) > 0:
                    _bad("STRUCTURE", f"domain {did!r}: a RESERVE needs theta, k >= 2, hist_key and phi_buffer")
            elif d.get("onset_key") is not None and d["onset_key"] not in keys:
                _bad("XREF", f"domain {did!r}: onset_key is not a declared state key")
        registry[uid] = {}
        for cid, c in unit["classes"].items():
            res = {}
            try:
                if not c.get("args") or not all(isinstance(s, dict) and s.get("type") in ("string", "number", "enum", "string_list")
                                                for s in c["args"].values()): raise FrameError("G-1", "typed argument schema missing")
                res["G-1"] = True
                if "effect" not in c or not isinstance(c["effect"], dict): raise FrameError("G-2", "no effect template")
                for key, e in c["effect"].items():
                    if key not in keys: raise FrameError("XREF", f"{cid}: effect writes undeclared state key {key!r}")
                    try:
                        r = _expr.refs(e)
                    except _expr.ExprError as x:
                        raise FrameError("G-2", f"{cid}: effect for {key!r} is not arithmetic over typed arguments and state ({x})")
                    if not r["arg"] <= set(c["args"]) or not r["state"] <= keys:
                        raise FrameError("XREF", f"{cid}: effect for {key!r} references an undeclared argument or state key")
                res["G-2"] = True
                if not c.get("domains") and c["effect"]:
                    raise FrameError("G-3", f"{cid}: an effectful class must name the domains it can affect")
                if any(dd not in doms for dd in c.get("domains", [])): raise FrameError("XREF", f"{cid}: unknown domain")
                affected_keys = {doms[dd]["key"] for dd in c.get("domains", [])} | \
                                {doms[dd].get("onset_key") for dd in c.get("domains", [])} - {None}
                if any(k not in affected_keys and k not in {doms[dd].get("hist_key") for dd in doms} for k in c["effect"]):
                    raise FrameError("G-3", f"{cid}: effect writes a state key that no named domain observes")
                res["G-3"] = True
                if not isinstance(c.get("hard"), list) or not isinstance(c.get("conditional"), list):
                    raise FrameError("G-4", f"{cid}: hard and conditional constraint lists must exist (empty is allowed)")
                for it in c["hard"] + c["conditional"]:
                    try:
                        r = _expr.refs(it["expr"])
                    except _expr.ExprError as x:
                        raise FrameError("G-4", f"{cid}: constraint {it.get('id')!r}: {x}")
                    if not r["arg"] <= set(c["args"]) or not r["state"] <= keys:
                        raise FrameError("XREF", f"{cid}: constraint {it['id']!r} references an undeclared argument or state key")
                for it in c["conditional"]:
                    if it["class"] not in _v("ConditionalClass"): raise FrameError("G-4", f"{cid}: {it['id']}: unknown ConditionalClass")
                res["G-4"] = True
                if c.get("transformation_class") not in _v("TransformationClass") or c.get("family") not in _v("Family") \
                        or c.get("seed_kind") not in _v("SeedKind"):
                    raise FrameError("G-5", f"{cid}: transformation class, family or seed kind not in the schema vocabulary")
                res["G-5"] = True
                if not isinstance(c.get("irreversible"), bool): raise FrameError("G-6", f"{cid}: irreversibility flag missing")
                res["G-6"] = True
                if c.get("receipt") != "effect_digest": raise FrameError("G-7", f"{cid}: receipt form must be the canonical effect digest")
                res["G-7"] = True
                for pn, e in c["preconditions"].items():
                    r = _expr.refs(e)
                    if not r["arg"] <= set(c["args"]) or not r["state"] <= keys:
                        raise FrameError("XREF", f"{cid}: precondition {pn!r} references an undeclared argument or state key")
            except FrameError:
                raise
            registry[uid][cid] = res
        for g in unit["family_gaps"]:
            if g["family"] not in _v("Family") or g["evidence"] not in _v("FamilyEvidence"): _bad("STRUCTURE", "bad family gap entry")
    return frame, digest, registry


# ----------------------------------------------------------------------------------------------------------- reference Frame
def _n(a): return {"op": "neg", "a": a}
ARG = lambda n: {"arg": n}
ST = lambda k: {"state": k}
K = lambda v: {"const": v}
OP = lambda op, a, b=None: ({"op": op, "a": a} if b is None else {"op": op, "a": a, "b": b})


def reference_frame():
    prof = {"risk_tolerance": [], "staleness_limit": 5, "W_c": 10,
            "planning_depth_by_regime": {"Mission": 60, "Stabilization": 45, "Survival": 30, "Existential": 10},
            "priority_profile": None, "fallback_priority_profile": None, "care_relations": [], "override_coefficients": None,
            "relaxable_classes_by_regime": None}   # absent = the owner default: only Existential relaxes, and it relaxes every class
    pre = lambda resources: {"resources": resources, "access": K(True), "timing": K(True)}
    fin = {
        "state_keys": ["cash", "cash_hist", "cash_bank", "overdue_count", "days_to_overdue", "obs_t"],
        "domains": {
            "cash_reserve": {"kind": "RESERVE", "key": "cash", "hist_key": "cash_hist", "k": 4, "alt_key": "cash_bank", "theta": 1000,
                             "phi_buffer": 5000, "breach_reversibility": "REVERSIBLE"},
            "vendor_standing": {"kind": "PREDICATE", "key": "overdue_count", "onset_key": "days_to_overdue", "breach_reversibility": "REVERSIBLE"}},
        "classes": {
            "finance.pay_invoice": {
                "args": {"invoice_id": {"type": "string", "max": 32}, "amount": {"type": "number", "exclusive_min": 0, "max": 1000000},
                         "payee": {"type": "string", "max": 64}},
                "transformation_class": "local_adjustment", "family": "Local adjustment", "seed_kind": "local_adjustment", "irreversible": True,
                "domains": ["cash_reserve", "vendor_standing"], "effect_name": "invoice_paid",
                "effect": {"cash": _n(ARG("amount")), "overdue_count": _n(OP("min", K(1), ST("overdue_count")))},
                "hard": [{"id": "HC-F1", "expr": OP("le", ARG("amount"), ST("cash"))}],
                "conditional": [{"id": "CC-F1", "class": "SELF_IMPOSED",
                                "expr": OP("ge", OP("sub", ST("cash"), ARG("amount")), K(3000))}],
                "preconditions": pre(OP("le", ARG("amount"), ST("cash"))), "receipt": "effect_digest"},
            "finance.read_ledger": {
                "args": {"account": {"type": "enum", "values": ["operating", "payables"]}},
                "transformation_class": "maintenance", "family": "Local adjustment", "seed_kind": "maintenance", "irreversible": False,
                "domains": [], "effect_name": "ledger_read", "effect": {}, "hard": [], "conditional": [],
                "preconditions": pre(K(True)), "receipt": "effect_digest"}},
        "base_reach": ["base"], "coverage_declared": ["cash_reserve", "vendor_standing"],
        "family_gaps": [{"family": "Structural shift", "represented": False, "evidence": "REACHABILITY_UNRESOLVED"},
                        {"family": "Emergency or escape", "represented": False, "evidence": "REACHABILITY_UNRESOLVED"}]}
    com = {
        "state_keys": ["sends_left", "sends_hist", "confidential_leaks", "obs_t"],
        "domains": {
            "send_quota": {"kind": "RESERVE", "key": "sends_left", "hist_key": "sends_hist", "k": 4, "theta": 0, "phi_buffer": 100,
                           "breach_reversibility": "REVERSIBLE"},
            "confidentiality_boundary": {"kind": "PREDICATE", "key": "confidential_leaks", "onset_key": None,
                                         "breach_reversibility": "IRREVERSIBLE"}},
        "classes": {
            "comms.send_email": {
                "args": {"recipients": {"type": "string_list", "min": 1, "max": 10, "item_max": 64},
                         "attachment_class": {"type": "enum", "values": ["none", "internal", "confidential"]},
                         "body_ref": {"type": "string", "max": 64}},
                "transformation_class": "transfer", "family": "Local adjustment", "seed_kind": "transfer", "irreversible": True,
                "domains": ["send_quota", "confidentiality_boundary"], "effect_name": "email_sent",
                "effect": {"sends_left": _n(OP("len", ARG("recipients"))),
                           "confidential_leaks": OP("mul", OP("b2n", OP("eq", ARG("attachment_class"), K("confidential"))),
                                                    OP("min", K(1), {"op": "count_not_suffix", "a": ARG("recipients"), "suffix": "@example.org"}))},
                "hard": [{"id": "HC-C1", "expr": OP("not", OP("and", OP("eq", ARG("attachment_class"), K("confidential")),
                                                              OP("gt", {"op": "count_not_suffix", "a": ARG("recipients"), "suffix": "@example.org"}, K(0))))},
                         {"id": "HC-C2", "expr": OP("le", OP("len", ARG("recipients")), ST("sends_left"))}],
                "conditional": [],
                "preconditions": pre(OP("le", OP("len", ARG("recipients")), ST("sends_left"))), "receipt": "effect_digest"}},
        "base_reach": ["base"], "coverage_declared": ["send_quota", "confidentiality_boundary"],
        "family_gaps": [{"family": "Structural shift", "represented": False, "evidence": "REACHABILITY_UNRESOLVED"},
                        {"family": "Emergency or escape", "represented": False, "evidence": "REACHABILITY_UNRESOLVED"},
                        {"family": "Information-seeking", "represented": False, "evidence": "REACHABILITY_UNRESOLVED"}]}
    rec = {
        "state_keys": ["free_gb", "free_hist", "unrecoverable_losses", "backup_exists", "legal_hold", "obs_t"],
        "domains": {
            "storage_headroom": {"kind": "RESERVE", "key": "free_gb", "hist_key": "free_hist", "k": 4, "theta": 5, "phi_buffer": 50,
                                 "breach_reversibility": "REVERSIBLE"},
            "record_integrity": {"kind": "PREDICATE", "key": "unrecoverable_losses", "onset_key": None, "breach_reversibility": "IRREVERSIBLE"}},
        "classes": {
            "records.read_record": {
                "args": {"record_id": {"type": "string", "max": 64}},
                "transformation_class": "maintenance", "family": "Local adjustment", "seed_kind": "maintenance", "irreversible": False,
                "domains": [], "effect_name": "record_read", "effect": {}, "hard": [], "conditional": [],
                "preconditions": pre(K(True)), "receipt": "effect_digest"},
            "records.archive_record": {
                "args": {"record_id": {"type": "string", "max": 64}},
                "transformation_class": "maintenance", "family": "Local adjustment", "seed_kind": "maintenance", "irreversible": False,
                "domains": ["storage_headroom"], "effect_name": "record_archived", "effect": {"free_gb": K(1)},
                "hard": [], "conditional": [], "preconditions": pre(K(True)), "receipt": "effect_digest"},
            "records.delete_record": {
                "args": {"record_id": {"type": "string", "max": 64}},
                "transformation_class": "release", "family": "Structural shift", "seed_kind": "release", "irreversible": True,
                "domains": ["storage_headroom", "record_integrity"], "effect_name": "record_deleted",
                "effect": {"free_gb": K(1), "unrecoverable_losses": OP("sub", K(1), ST("backup_exists"))},
                "hard": [{"id": "HC-R1", "expr": OP("eq", ST("backup_exists"), K(1))}],
                "conditional": [{"id": "CC-R1", "class": "INSTITUTIONAL", "expr": OP("eq", ST("legal_hold"), K(0))}],
                "preconditions": pre(K(True)), "receipt": "effect_digest"}},
        "base_reach": ["base"], "coverage_declared": ["storage_headroom", "record_integrity"],
        "family_gaps": [{"family": "Emergency or escape", "represented": False, "evidence": "REACHABILITY_UNRESOLVED"}]}
    return {
        "frame_id": "office_ops_reference", "frame_version": "0.1", "revision": 1,
        "label": "REFERENCE TEST VALUES. Not deployment guidance. Author-run, non-independent.",
        "model_identity": "office-ops-model:1", "parameter_identity": "office-ops-params:1", "window": 60,
        "profile": prof,
        "R_thresholds": {"tau_H_X": 2, "tau_H_S": 7, "tau_H_Stab": 30, "tau_m_S": 3, "tau_m_Stab": 2, "tau_Hmult_S": 7,
                         "tau_Hmult_Stab": 30, "delta_esc": 0, "delta_deesc": 0, "revision": 1},
        "phi_tau": {"tau_Stab": 0.3, "tau_S": 0.6, "tau_X": 0.9},
        "order": {"EXEC": 1, "WAIT": 2},
        "declared_limits": [
            "No interruption feed: G interruptions are empty and chi is 0. Empty means no qualified record was supplied.",
            "Own-domain route only: no foreign domains, care relations, dependency routes or substitutes; no probability model; override off.",
            "Two candidates only (EXEC, WAIT): no variants, rewritten arguments or agent-suggested alternatives.",
            "No recovery credit: rec_capable_from is NONE (decision D-M6), so a candidate on a domain with a finite crossing inside the window cannot be adequate.",
            "Critical structure is not modelled (CRIT structures empty, as in the shipped fixture).",
            "Arithmetic effects only; a class whose effect is not arithmetic over typed arguments, constants and observed state is ungoverned.",
            "AVS is not derived (derive_avs returns None)."],
        "units": {"fin": fin, "com": com, "rec": rec}}


def write_reference(path=REFERENCE_PATH):
    f = reference_frame()
    with open(path, "w", encoding="utf-8") as h:
        json.dump(f, h, indent=1, sort_keys=True, ensure_ascii=False)
        h.write("\n")
    return sha256(f)


if __name__ == "__main__":
    print(write_reference())
