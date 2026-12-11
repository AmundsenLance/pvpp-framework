"""Input value discipline (P3E5-05 and its same class): every token-, boolean- or identifier-valued field an operator reads
is checked against its owner vocabulary when it is read. An undefined token, a non-boolean where a boolean is required, or a
null where null has no owner meaning is CORRUPT input (kind INVALID_FIELD_VALUE) attributed to the consuming operator. It is
never read as a favourable class, never collapsed into another state and never reaches an enum constructor as an exception.

Scope (stated, not claimed beyond): string, boolean and structured-token fields. Numeric fields are not type-checked here;
the owner-authored STAGE_FIELD_SCHEMA (A2 item 10) is the completeness mechanism for every field and type.

Patterns are matched segment by segment against the field path inside the operator's input: '*' is exactly one key, and a
'[]' suffix marks a list element. A field with no pattern is not checked here; test_every_token_read_is_typed requires every
str/bool field read in the frozen-register run to match a pattern."""
from fractions import Fraction
from .types import (ConditionalClass, LABELS, Reversibility, Segment, RouteEvidence, Coverage, ProbStructure, Universe, Severity, Regime, Route,
                    EvidenceStatus, DependencyKind, Attemptability, Family, Substrate, FramingReply, Resp, Crit, HStatus,
                    TerminalBoundaryStatus, Flag, GBasis, D1Dim, Disposition, AdequacyClass)

def _vals(e): return frozenset(x.value for x in e) if isinstance(e, type) else frozenset(e)
def _isnum(v): return isinstance(v, (int, float, Fraction)) and not isinstance(v, bool)
def _isstr(v): return isinstance(v, str) and v != ""


class Spec:
    def __init__(self, name, check): self.name, self.check = name, check
    def __repr__(self): return self.name

def ENUM(e, null=False):
    vs = _vals(e)
    return Spec(f"ENUM{sorted(vs)}{'|null' if null else ''}", lambda v: (null and v is None) or (isinstance(v, str) and v in vs))
def LIST_OF(e):
    vs = _vals(e)
    return Spec(f"LIST_OF{sorted(vs)}", lambda v: isinstance(v, list) and all(isinstance(x, str) and x in vs for x in v))

BOOL = Spec("BOOL", lambda v: isinstance(v, bool))
IDENT = Spec("IDENT", _isstr)
IDENT_N = Spec("IDENT|null", lambda v: v is None or _isstr(v))
IDENTS = Spec("IDENTS", lambda v: isinstance(v, list) and all(_isstr(x) for x in v))
IDENTS_N = Spec("IDENTS|null", lambda v: v is None or (isinstance(v, list) and all(_isstr(x) for x in v)))
TEXT = Spec("TEXT", lambda v: isinstance(v, str))
TEXT_N = Spec("TEXT|null", lambda v: v is None or isinstance(v, str))
CAL_ELEMENT = Spec("text|number|null", lambda v: v is None or isinstance(v, str) or _isnum(v))
# Fixture Schema §5 encodings
TIMELINE = Spec("TIMELINE(non-empty)", lambda v: isinstance(v, list) and len(v) > 0 and all(
    isinstance(s, list) and len(s) == 3 and _isnum(s[0]) and _isnum(s[1]) and s[2] in _vals(Segment) for s in v))
_HTAGS = {"EXACT": 2, "CENSORED": (1, 2), "UNBOUNDED": 2, "UNRESOLVED": (1, 2), "BREACHED": 1, "INVALID": 2}
def _horizon(v):
    if not isinstance(v, list) or not v or v[0] not in _HTAGS: return False
    n = _HTAGS[v[0]]
    return len(v) in (n if isinstance(n, tuple) else (n,))
HORIZON = Spec("HORIZON", _horizon)
REC_FROM = Spec("REC_FROM(time|NONE|UNRESOLVED)", lambda v: _isnum(v) or v in ("NONE", "UNRESOLVED"))
CAP = Spec("CAP(UNRESOLVED|{k: number|UNRESOLVED})", lambda v: v == "UNRESOLVED" or (isinstance(v, dict) and all(
    _isnum(x) or x == "UNRESOLVED" for x in dict.values(v))))
CAP_COMPONENT = Spec("number|UNRESOLVED", lambda v: _isnum(v) or v == "UNRESOLVED")
REACH = Spec("REACH(UNRESOLVED|ids)", lambda v: v == "UNRESOLVED" or (isinstance(v, list) and all(_isstr(x) for x in v)))
ROUTE_I = ENUM(RouteEvidence)
ROUTE_II = Spec("ROUTE_II(NONE|{viable_for: number, after: FAILS|UNKNOWN})", lambda v: v == "NONE" or (
    isinstance(v, dict) and set(dict.keys(v)) == {"viable_for", "after"} and _isnum(dict.__getitem__(v, "viable_for"))
    and dict.__getitem__(v, "after") in ("FAILS", "UNKNOWN")))
SOLVER_CROSSING = Spec("number|NO_CROSSING|null", lambda v: v is None or v == "NO_CROSSING" or _isnum(v))
CHI = Spec("CHI(0|1)", lambda v: _isnum(v) and v in (0, 1))
PAIRS = Spec("PAIRS([[id, id], …])", lambda v: isinstance(v, list) and all(isinstance(p, list) and len(p) == 2 and all(_isstr(x) for x in p) for p in v))
D1P_ORDER = Spec("D1P_ORDER", lambda v: isinstance(v, list) and all(isinstance(t, list) and all(x in _vals(D1Dim) for x in t) for t in v))
KAPPA = Spec("KAPPA(NONE|{class: [[candidate, response], …]}); null deferred to IDENTITY_INCOMPLETE", lambda v: v is None or v == "NONE" or (
    isinstance(v, dict) and all(_isstr(k) and PAIRS.check(m) for k, m in dict.items(v))))
GEN = Spec("GENERATION(NO_CREDIBLE_RESPONSE|[responses])", lambda v: v == "NO_CREDIBLE_RESPONSE" or (isinstance(v, list) and all(_isstr(x) for x in v)))

AT_USE = Spec("checked at use by the owner's own integrity kind", lambda v: True)
# Owner-kind precedence (P3E6-05): a field whose absence the owner types with its own integrity kind (K_proj identity:
# IDENTITY_INCOMPLETE; Framing request: FRAMING_REQUEST_FIELDS_MISSING) defers null and empty to that check; only a present,
# malformed value is INVALID_FIELD_VALUE here. A field whose every invalid value the operator types (an undefined status or
# class) is AT_USE.
def DEFER_EMPTY(spec): return Spec(spec.name + " (null/empty deferred to the owner kind)", lambda v: v is None or v == "" or spec.check(v))
IDENTITY = Spec("K_proj identity component: absence IDENTITY_INCOMPLETE, malformation IDENTITY_CONFLICT (projection.identity_check, run on entry)", lambda v: True)
COND_CLASS = ENUM(ConditionalClass)
RELAXABLE = Spec("{Regime: [ConditionalClass, …]}|null", lambda v: v is None or (isinstance(v, dict) and all(
    k in _vals(Regime) and isinstance(m, list) and all(x in _vals(ConditionalClass) for x in m) for k, m in dict.items(v))))
SEEDS = Spec("NONE|[int, …]", lambda v: v is None or v == "NONE" or (isinstance(v, list) and len(v) > 0 and all(isinstance(x, int) and not isinstance(x, bool) for x in v)))
# Π seed / Π Completeness family kind: the Graph v0.6 §7 item 6 class labels, plus two fixture labels the frozen vectors use
# (emergency_acquisition, violating_variant) pending STAGE_FIELD_SCHEMA confirmation; the model consumes only "development"
from .construction_classes import CLASS_LABELS
KIND_N = ENUM(CLASS_LABELS | {"emergency_acquisition", "violating_variant"}, null=True)
REGIME_BASIS = LIST_OF(LABELS["regime_basis"] | {"HYSTERESIS_HOLD"})
REV = ENUM(Reversibility)
REV_N = ENUM(Reversibility, null=True)
EVIDENCE_H = ENUM(("OK", "MISSING", "CONTRADICTORY"))
FLAGS = LIST_OF(Flag)
# Domain Framing v0.7 §11 REBUILD_REQUESTED: revision of a domain's owner, function, predicate or threshold applicability,
# of a care relation's applicability, or of a recovery-dependency record
REVISION_KINDS = ("OWNER", "FUNCTION", "PREDICATE", "THRESHOLD_APPLICABILITY", "CARE_RELATION_APPLICABILITY", "RECOVERY_DEPENDENCY")

# Pipeline stages (Master Architecture v1.6 §§4–6) and the stages the harness may run (Fixture Schema §4)
PIPELINE = ("PHI", "H", "G", "R", "GRAPH", "PI", "PI_COMPLETENESS", "CONSTRAINTS", "FRAMING", "CRIT", "OBJECTIVES", "PROJECTION",
            "ADEQUACY", "SIGMA")
HARNESSABLE = PIPELINE + ("G_LATE_DEPENDENCY", "G_R", "H_G", "H_G_R", "PHI_G_R", "G_R_PI", "PROJECTION_ADEQUACY_SIGMA", "ADEQUACY_SIGMA")
S_SYM = "Symbol Table §4B"; S_FX = "Fixture Schema §5"; S_FX4 = "Fixture Schema §4.1"

FIELD_SPECS = {
    "H": {
        "snapshot_id": (IDENT, S_FX4), "domains[].id": (IDENT, S_FX4), "domains[].owner": (IDENT, S_SYM),
        "domains[].route": (ENUM(Route), S_SYM), "domains[].source": (ENUM(("PERCEIVED", "ACTUAL")), "H v1.9 §9; " + S_FX4),
        "domains[].units_consistent": (BOOL, "H v1.9 §9"), "domains[].requalification.requested": (BOOL, "H v1.9 §5"),
        "domains[].requalification.new_observation": (BOOL, "H v1.9 §5"),
        "domains[].branches[].id": (IDENT, S_FX4), "domains[].branches[].model": (ENUM(("LINEAR", "SOLVER", "NONE")), "H v1.9 §4; " + S_FX4),
        "domains[].branches[].evidence": (EVIDENCE_H, "H v1.9 §5; " + S_FX4), "domains[].branches[].solver_valid": (BOOL, "H v1.9 §9"),
        "domains[].branches[].solver_crossing": (SOLVER_CROSSING, "H v1.9 §4"),
        "domains[].branches[].window_supports_crossing": (BOOL, "H v1.9 §4 (P3E2-16)"),
    },
    "PHI": {
        "domains[].id": (IDENT, S_FX4), "domains[].evidence": (ENUM(("OK", "AMBIGUOUS")), "Φ v0.8 §4; " + S_FX4),
        "domains[].profile.profile_id": (IDENT, "Symbol Table §4D"), "domains[].profile.domain_ref": (AT_USE, "Φ v0.8 §2: any value other than the domain id is PROFILE_BINDING at use"),
        "domains[].profile.unit": (IDENT, "Φ v0.8 §2"), "domains[].profile.rev_ok": (BOOL, "Φ v0.8 §2"),
        "domains[].profile.snapshot_ok": (BOOL, "Φ v0.8 §2"),
    },
    "G": {
        "domains[].id": (IDENT, S_SYM), "domains[].owner": (IDENT, S_SYM), "domains[].route": (ENUM(Route), S_SYM),
        "domains[].care_status": (ENUM(EvidenceStatus), "Typed Relational Memory §6A"), "domains[].care_relation": (IDENT, "Typed Relational Memory §6A"),
        "domains[].dependency_id": (IDENT, S_SYM), "dependencies[].id": (IDENT, S_SYM), "dependencies[].dependent": (IDENT, S_SYM),
        "dependencies[].supporting": (IDENT, S_SYM), "dependencies[].kind": (ENUM(DependencyKind), S_SYM),
        "dependencies[].evidence_status": (ENUM(EvidenceStatus), S_SYM), "gb_excluded_care_relations": (IDENTS, "Governance Binding v0.1 §4"),
        "eligible_universe": (IDENTS_N, "G v0.8 §2"), "agent_defined_thresholds": (Spec("{domain: threshold record}", lambda v: isinstance(v, dict)), "G v0.8 §8"),
        "h.*.status": (AT_USE, "H v1.9 §5; G v0.8 §2: an undefined status is UNDEFINED_ENVELOPE_STATUS at use (P3E6-05)"), "h.*.rev_ok": (BOOL, "G v0.8 §8"), "h.*.snapshot_ok": (BOOL, "G v0.8 §8"),
        "h.*.unresolved_branch_could_cross_earlier": (BOOL, "H v1.9 §7"), "severity.*": (ENUM(Severity), "Φ v0.8 §6"),
        "interruptions[].qualified": (BOOL, "G v0.8 §5.2; ℛ v0.7 §6.4"), "interruptions[].names": (IDENTS, "G v0.8 §5.2"),
        "discovered[].contradicts_snapshot_record": (IDENT_N, "G v0.8 §5.3 item 4"), "discovered[].decision_material": (BOOL, "G v0.8 §5.3 item 4"),
        "discovered[].record.id": (IDENT, S_SYM), "G.*": (None, "G_LATE_DEPENDENCY: the embedded G input is re-read by G"),
    },
    "R": {
        "G.members.*": (LIST_OF(GBasis), "G v0.8 §4"), "G.domain_bounds.*": (Spec("[HStatus, value?]", lambda v: isinstance(v, list) and 1 <= len(v) <= 2 and v[0] in _vals(HStatus)), "G v0.8 §4 (domain_bounds encoding)"),
        "G.interruptions[].qualified": (BOOL, "ℛ v0.7 §6.4"), "G.interruptions[].names": (IDENTS, "ℛ v0.7 §6.4"),
        "severity.*": (ENUM(Severity), "Φ v0.8 §6"), "R.breach_reversibility.*": (REV, S_SYM + "; ℛ v0.7 §5"),
        "R.chi": (CHI, "ℛ v0.7 §5 (χ ∈ {0,1})"), "R.profile_rev_ok": (BOOL, "ℛ v0.7 §8"), "R.g_snapshot_ok": (BOOL, "ℛ v0.7 §8"),
        "R.rpers.prior_regime": (ENUM(Regime, null=True), "ℛ v0.7 §7 (no prior regime: null)"), "R.rpers.scope_id": (IDENT, "ℛ v0.7 §7"),
        "R.scope_id": (IDENT, "ℛ v0.7 §7"),
    },
    "GRAPH": {
        "transformations[].transformation_id": (IDENT, "Graph v0.6 §6"), "transformations[].attemptability": (ENUM(Attemptability), "Graph v0.6 §6"),
        "transformations[].class": (AT_USE, "Graph v0.6 §7 item 6: any value outside the class table is UNDEFINED_TRANSFORMATION_CLASS at use"),
        "family_evidence[].family": (IDENT, "Graph v0.6 §7.7"), "family_evidence[].represented": (BOOL, "Graph v0.6 §7.7"),
        "family_evidence[].evidence": (ENUM(("POSITIVE_REACHABLE_ATTEMPTABLE", "REACHABILITY_UNRESOLVED", "SHOWN_UNAVAILABLE")), "Graph v0.6 §7.7"),
        "regime": (ENUM(Regime), "ℛ v0.7 §3"),
    },
    "PI": {
        "regime": (ENUM(Regime), "ℛ v0.7 §3"), "G.members.*": (LIST_OF(GBasis), "G v0.8 §4"), "G.unresolved_dependencies": (IDENTS, "G v0.8 §5.3"),
        "R_basis": (REGIME_BASIS, "ℛ v0.7 §§3, 6–7 (condition labels; HYSTERESIS_HOLD §7)"), "prior_triggers[].type":
            (ENUM(("PRIOR_FALLBACK_SELECTION", "PRIOR_ALL_INADEQUATE", "PRIOR_REPEATED_FAILURE", "INFO_SEEKING")), "Π v0.10 §8"),
        "prior_triggers[].target": (IDENT_N, "Π v0.10 §8"), "prior_triggers[].source": (IDENT, "Π v0.10 §8"),
        "conditional_constraints[].c": (IDENT, "Π v0.10 §6A"), "conditional_constraints[].class": (COND_CLASS, "Constraint System v0.8 §4 (P3E6-01)"),
        "seeds[].seed_id": (IDENT, "Π v0.10 §2"), "seeds[].family": (ENUM(Family), "Π v0.10 §6"),
        "seeds[].kind": (KIND_N, "Graph v0.6 §7 item 6 (null: no transformation class stated)"), "seeds[].attemptability": (ENUM(Attemptability), "Graph v0.6 §6"),
        "seeds[].addresses": (IDENTS, "Π v0.10 §2"), "seeds[].activation_conditional": (ENUM(("GOVERNING_CONDITION",), null=True), "Π v0.10 §7"),
        "seeds[].violates": (IDENT_N, "Π v0.10 §6A"),
    },
    "PI_COMPLETENESS": {
        "regime": (ENUM(Regime), "ℛ v0.7 §3"), "substrate": (ENUM(Substrate), "Π Completeness v0.6 §8"),
        "contamination_removed_families": (IDENTS, "Π Completeness v0.6 §8"), "candidates[].id": (IDENT, S_FX4),
        "candidates[].family_id": (IDENT, S_FX4), "candidates[].family": (ENUM(Family), "Π v0.10 §6"),
        "candidates[].stop_binding": (ENUM(("DECIDED", "UNDECIDED")), "Π v0.10 §9"),
        "candidates[].hold_exit_field": (ENUM(("PRESENT", "MISSING")), "Active Policy State v0.3 §4"),
        "families[].family_id": (IDENT, S_FX4), "families[].violates": (IDENT_N, "Π v0.10 §6A"),
        "families[].violates_class": (COND_CLASS, "Constraint System v0.8 §4 (P3E6-01)"), "families[].material": (ENUM(("TRUE", "FALSE", "UNRESOLVED")), "Π Completeness v0.6 §5"),
        "families[].in_substrate": (BOOL, "Π Completeness v0.6 §4"), "families[].known_gap_graph": (BOOL, "Graph v0.6 §7.7"),
        "families[].attemptability": (ENUM(Attemptability), "Graph v0.6 §6"), "families[].kind": (KIND_N, "Graph v0.6 §7 item 6"),
        "families[].family": (ENUM(Family), "Π v0.10 §6"),
    },
    "CONSTRAINTS": {
        "regime": (ENUM(Regime), "ℛ v0.7 §3"), "candidates[].id": (IDENT, S_FX4), "candidates[].otherwise_executable": (BOOL, "Constraint System v0.8 §4"),
        "candidates[].hard_violations": (IDENTS, "Constraint System v0.8 §3"), "relaxable_classes": (RELAXABLE, "Constraint System v0.8 §§4, 8 (null: no declaration; P3E6-03)"),
        "candidates[].conditional_violations[].c": (IDENT, "Constraint System v0.8 §8"),
        "candidates[].conditional_violations[].class": (COND_CLASS, "Constraint System v0.8 §4 (P3E6-01)"),
        "candidates[].conditional_violations[].genuinely_conditional": (BOOL, "Constraint System v0.8 §8"),
    },
    "FRAMING": {
        "snapshot_ok": (BOOL, "Domain Framing v0.7 §12"), "token_available": (BOOL, "Master Architecture v1.6 §6"),
        "domains[].id": (IDENT, S_FX4), "domains[].mechanism_nonsubstitutable": (BOOL, "Domain Framing v0.7 §5"),
        "domains[].preliminary_counted_substitutes": (IDENTS, "Domain Framing v0.7 §5"),
        "substitutes[].id": (IDENT, S_FX4), "substitutes[].domain": (IDENT, S_FX4),
        "substitutes[].reply": (ENUM(FramingReply), "Shared Projection Service v1.3 §10"),
        "substitutes[].threshold_preservation": (BOOL, "Domain Framing v0.7 §5"), "substitutes[].reachability": (BOOL, "Domain Framing v0.7 §5"),
        "substitutes[].sustainability": (BOOL, "Domain Framing v0.7 §5"), "substitutes[].no_hidden_collapse": (BOOL, "Domain Framing v0.7 §5"),
        # Shared Projection Service v1.3 §10 item 1 request fields; absence and null are FRAMING_REQUEST_FIELDS_MISSING (§10 item 4)
        "framing_requests[].purpose": (DEFER_EMPTY(ENUM(("FRAMING_EVIDENCE_ONLY",))), "Shared Projection Service v1.3 §10 item 1"),
        "framing_requests[].request_id": (DEFER_EMPTY(IDENT), "Shared Projection Service v1.3 §10 item 1"),
        "framing_requests[].snapshot_id": (DEFER_EMPTY(IDENT), "Shared Projection Service v1.3 §10 item 1"),
        "framing_requests[].unit": (DEFER_EMPTY(IDENT), "Shared Projection Service v1.3 §10 item 1"),
        "framing_requests[].policy": (DEFER_EMPTY(IDENT), "Shared Projection Service v1.3 §10 item 1"),
        "framing_requests[].feasible_set_id": (DEFER_EMPTY(IDENT), "Shared Projection Service v1.3 §10 item 1"),
        "framing_requests[].preliminary_domain": (DEFER_EMPTY(Spec("{id, function, predicate, revision}", lambda v: isinstance(v, dict) and {"id", "function", "predicate", "revision"} <= set(dict.keys(v)))), "Shared Projection Service v1.3 §10 item 1"),
        "framing_requests[].lineage": (DEFER_EMPTY(Spec("{G, Graph, Pi, Constraints}", lambda v: isinstance(v, dict) and {"G", "Graph", "Pi", "Constraints"} <= set(dict.keys(v)))), "Shared Projection Service v1.3 §10 item 1"),
        "framing_requests[].conditioning": (DEFER_EMPTY(Spec("text|record", lambda v: isinstance(v, (str, dict)))), "Shared Projection Service v1.3 §10 item 1"),
        "framing_requests[].model": (DEFER_EMPTY(IDENT), "Shared Projection Service v1.3 §10 item 1"),
        "framing_requests[].L_P": (DEFER_EMPTY(Spec("finite number > 0", lambda v: _isnum(v) and v > 0)), "Shared Projection Service v1.3 §10 item 1 (finite L_P)"),
        "framing_requests[].evidence_method": (DEFER_EMPTY(TEXT), "Shared Projection Service v1.3 §10 item 1"),
        "upstream_evidence.owner_revision_needed": (BOOL, "Domain Framing v0.7 §9"),
        "upstream_evidence.graph_omission_revealed": (BOOL, "Domain Framing v0.7 §9"),
        "upstream_evidence.substitute_class_change_material": (BOOL, "Domain Framing v0.7 §9"),
        "upstream_evidence.revision_kind": (ENUM(REVISION_KINDS, null=True), "Domain Framing v0.7 §11 (null only when no owner revision is needed)"),
    },
    "CRIT": {
        "G_empty": (BOOL, "GovCritical v0.6 §4"), "frame_locked": (BOOL, "GovCritical v0.6 §6"), "pi_completeness_passed": (BOOL, "GovCritical v0.6 §6"),
        "members.*": (Spec("GBasis|[GBasis, …]", lambda v: (isinstance(v, str) and v in _vals(GBasis)) or LIST_OF(GBasis).check(v)), "G v0.8 §4"), "structures[].id": (IDENT, S_FX4),
        "structures[].branches.*.evidence": (ENUM(("OK", "UNRESOLVED", "MISSING", "CONTRADICTORY")), "GovCritical v0.6 §5 step 6 (valid evidence cannot settle: UNRESOLVED); Fixture Schema §4.1"),
        "structures[].branches.*.bypass": (ENUM(("NONE", "PRESENT", "UNRESOLVED")), "GovCritical v0.6 §5 step 6"),
        "structures[].branches.*.direct_governance": (IDENTS, "GovCritical v0.6 §5"),
        "structures[].branches.*.recovery_necessity": (IDENTS, "GovCritical v0.6 §5"),
        "structures[].branches.*.near_term_indispensability": (IDENTS, "GovCritical v0.6 §5"),
    },
    "OBJECTIVES": {
        "objectives[].id": (IDENT, "Objective Interface v0.3 §7A"), "objectives[].active": (BOOL, "Objective Interface v0.3 §7A"),
        "resp.*.*.*": (ENUM(Resp), "Objective Interface v0.3 §7A"),
    },
    "PROJECTION": {
        "snapshot_id": (IDENTITY, "Projection v1.3 §11"),
        "graph_revision": (IDENTITY, "Projection v1.3 §11"),
        "model_identity": (IDENTITY, "Projection v1.3 §11"),
        "parameter_identity": (IDENTITY, "Projection v1.3 §11"),
        "regime": (ENUM(Regime), "ℛ v0.7 §3"), "eligible": (IDENTS, "G v0.8 §4"), "acute_members": (IDENTS, "Projection v1.3 §12"),
        "possible_closure_records": (Spec("LIST", lambda v: isinstance(v, list)), "Projection v1.3 §9 (a credible closure is a branch, never a record)"),
        "L_term.status": (AT_USE, "System State Dynamics v0.8 §18: checked at use by terminal_boundary_from (UNDEFINED_TERMINAL_STATUS)"),
        "L_term.candidate_independent": (BOOL, "System State Dynamics v0.8 §18"),
        "protocol.protocol_id": (IDENTITY, "Projection v1.3 §11"), "protocol.omega_cond": (IDENTS, "Projection v1.3 §5"),
        "protocol.condition_evidence": (ENUM(("OK", "NO_CREDIBLE_CONDITION")), "Projection v1.3 §5"),
        "protocol.retention_rule": (IDENTITY, "Projection v1.3 §11"), "protocol.seeds": (IDENTITY, "Projection v1.3 §11"),
        "protocol.kappa": (IDENTITY, "Projection v1.3 §§5, 11"), "protocol.generation.*.*": (IDENTITY, "Projection v1.3 §§5, 11"),
        "required_branches.*": (IDENTS, "Projection v1.3 §6 item 4"), "matched_earlier_reach": (IDENTS_N, "Opportunity Closure §§2, 12"),
        "compressed.*": (Spec("COMPRESSION_DECLARATION{method, drop_branches}", lambda v: isinstance(v, dict) and set(dict.keys(v)) == {"method", "drop_branches"} and _isstr(dict.__getitem__(v, "method")) and IDENTS.check(dict.__getitem__(v, "drop_branches"))), "Projection v1.3 §12"),
        "compressed.*.method": (IDENT, "Projection v1.3 §12"), "compressed.*.drop_branches": (IDENTS, "Projection v1.3 §12"), "coverage.*.*.status": (ENUM(Coverage), "Projection v1.3 §4"),
        "coverage.*.*.hazards[].id": (IDENT, "Projection v1.3 §4"), "coverage.*.*.hazards[].domains": (IDENTS, "Projection v1.3 §4"),
        "coverage.*.*.note": (TEXT, "Projection v1.3 §4 (free text)"), "protocol.kappa.*": (IDENTITY, "Projection v1.3 §§5 item 5, 11"),
        "probabilities.*.calibrated": (BOOL, "Measurement §2C"), "probabilities.*.calibration_record.*": (CAL_ELEMENT, "Measurement §2C"),
        "probabilities.*.structure": (ENUM(ProbStructure), "Projection v1.3 §4"), "probabilities.*.universe": (ENUM(Universe, null=True), "Symbol Table §4D"),
        "domains_meta.*.default_breach_reversibility": (REV_N, S_SYM + " (optional attribute; null states it undeclared; four-token form only, a rule reference is outside the model)"),
        "domains_meta.*.irreversibility_invariant_in_scope": (Spec("BOOL|null", lambda v: v is None or isinstance(v, bool)), S_SYM + " (optional; null states it undeclared)"),
        "raw.*.*.dtraj.*.timeline": (TIMELINE, S_FX), "raw.*.*.dtraj.*.rec_capable_from": (REC_FROM, S_FX),
        "raw.*.*.dtraj.*.breach_reversibility": (REV_N, "Projection v1.3 §9 (null: no evidence on the trajectory)"),
        "raw.*.*.dtraj.*.via_substitute": (IDENT_N, "Domain Framing v0.7 §11"),
        "raw.*.*.breach_reversibility.*": (REV, "Projection v1.3 §9"), "raw.*.*.cap": (CAP, "Projection v1.3 §4"),
        "raw.*.*.cap.*": (CAP_COMPONENT, "Projection v1.3 §4"), "raw.*.*.reach": (REACH, "Projection v1.3 §4"),
        "raw.*.*.continuation.from": (ENUM(("L_P", "L_comp")), S_FX), "raw.*.*.continuation.route_i": (ROUTE_I, S_FX),
        "raw.*.*.continuation.route_ii": (ROUTE_II, S_FX), "raw.*.*.continuation.route_ii.after": (ENUM(("FAILS", "UNKNOWN")), S_FX),
        "raw.*.*.depends_on_compression_omission": (BOOL, "Projection v1.3 §12"), "raw.*.*.hazards_excluded": (IDENTS, "Projection v1.3 §4"),
        "raw.*.*.closures_beyond_LP[].domain": (IDENT, "Projection v1.3 §9"),
        "raw.*.*.closures_beyond_LP[].established": (BOOL, "Projection v1.3 §9"),
        "raw.*.*.closures_beyond_LP[].removes_route_needed_for_continuation": (BOOL, "Adequacy v0.10 §5.3"),
        "base.*": (None, "PROJECTION_REPEAT: the base input is re-read by PROJECTION"),
    },
    "ADEQUACY": {
        "G_members": (IDENTS, "G v0.8 §4"), "G_empty": (BOOL, "G v0.8 §4"), "eligible": (IDENTS, "G v0.8 §4"),
        "domains_meta.*.breached_at_snapshot": (BOOL, "Adequacy v0.10 §5.1"),
        "frame.*.disposition": (ENUM(Disposition), "Domain Framing v0.7 §11"), "frame.*.untested": (IDENTS, "Domain Framing v0.7 §11"),
        "risk_tolerance[].domain": (IDENT, "Adequacy v0.10 §7.2"), "risk_tolerance[].class": (REV, "Adequacy v0.10 §7.2 item 1 (R-A1 pending)"),
        "risk_tolerance[].universe": (ENUM(Universe), "Symbol Table §4D; Adequacy v0.10 §7.2 item 6"),
        "candidates[].id": (IDENT, S_FX4), "candidates[].violates": (IDENT_N, "Π v0.10 §6A"), "candidates[].flags": (FLAGS, "Symbol Table §8"),
        "candidates[].coverage.*.status": (ENUM(Coverage), "Projection v1.3 §4"),
        "candidates[].coverage.*.hazards[].id": (IDENT, "Projection v1.3 §4"), "candidates[].coverage.*.hazards[].domains": (IDENTS, "Projection v1.3 §4"),
        "candidates[].prob_model.calibrated": (BOOL, "Measurement §2C"), "candidates[].prob_model.calibration_record.*": (CAL_ELEMENT, "Measurement §2C"),
        "candidates[].prob_model.structure": (ENUM(ProbStructure), "Projection v1.3 §4"),
        "candidates[].prob_model.universe": (ENUM(Universe, null=True), "Symbol Table §4D"),
        "candidates[].prob_model.status": (ENUM(("CALIBRATED", "UNCALIBRATED")), "Projection record (model-built)"),
        "candidates[].branches.*.dtraj.*.timeline": (TIMELINE, S_FX), "candidates[].branches.*.dtraj.*.rec_capable_from": (REC_FROM, S_FX),
        "candidates[].branches.*.dtraj.*.breach_reversibility": (REV_N, "Projection v1.3 §9"),
        "candidates[].branches.*.dtraj.*.via_substitute": (IDENT_N, "Domain Framing v0.7 §11"),
        "candidates[].branches.*.continuation.route_i": (ROUTE_I, S_FX), "candidates[].branches.*.continuation.route_ii": (ROUTE_II, S_FX),
        "candidates[].branches.*.continuation.route_ii.after": (ENUM(("FAILS", "UNKNOWN")), S_FX),
        "candidates[].branches.*.bridge_from_Lcomp.route_i": (ROUTE_I, S_FX), "candidates[].branches.*.bridge_from_Lcomp.route_ii": (ROUTE_II, S_FX),
        "candidates[].branches.*.bridge_from_Lcomp.route_ii.after": (ENUM(("FAILS", "UNKNOWN")), S_FX),
        "candidates[].branches.*.closures_beyond_LP[].domain": (IDENT, "Projection v1.3 §9"),
        "candidates[].branches.*.closures_beyond_LP[].established": (BOOL, "Projection v1.3 §9"),
        "candidates[].branches.*.closures_beyond_LP[].removes_route_needed_for_continuation": (BOOL, "Adequacy v0.10 §5.3"),
        "candidates[].branches.*.depends_on_compression_omission": (BOOL, "Projection v1.3 §12"),
        "candidates[].branches.*.hazards_excluded": (IDENTS, "Projection v1.3 §4"),
        "candidate_facts.*.violates": (IDENT_N, "Π v0.10 §6A"),
    },
    "SIGMA": {
        "snapshot_id": (IDENT, "Σ v1.16 §2"), "G_members": (IDENTS, "G v0.8 §4"), "eligible": (IDENTS, "G v0.8 §4"),
        "candidates[].id": (IDENT, S_FX4), "candidates[].snapshot_id": (AT_USE, "Σ v1.16 §2: any value other than the snapshot is SNAPSHOT_RECORD_WRONG at use"),
        "candidates[].class": (AT_USE, "Adequacy v0.10 §7: any value outside the partition is CANDIDATE_MISSING_FROM_ADEQUACY_PARTITION at use"), "candidates[].flags": (FLAGS, "Symbol Table §8"),
        "candidates[].violates": (IDENT_N, "Π v0.10 §6A"), "candidates[].violation_regime_permitted": (Spec("BOOL|null", lambda v: v is None or isinstance(v, bool)), "Σ v1.16 §3 (null only for a non-violating candidate)"),
        "candidates[].CS": (IDENTS_N, "Objective Interface v0.3 §7A"), "candidates[].US": (IDENTS_N, "Objective Interface v0.3 §7A"),
        "candidates[].tested": (IDENTS_N, "Adequacy v0.10 §4 (null: not stated; refused where read)"),
        "candidates[].accepted": (IDENTS, "Adequacy v0.10 §7.2"),
        "candidates[].branches.*.omega": (IDENT_N, "Projection v1.3 §5"), "candidates[].branches.*.r": (IDENT_N, "Projection v1.3 §5"),
        "candidates[].branches.*.corr_class": (IDENT_N, S_FX), "candidates[].branches.*.T.*": (HORIZON, S_FX),
        "candidates[].branches.*.breach_reversibility.*": (REV, "Projection v1.3 §9"),
        "candidates[].branches.*.cap": (CAP, "Projection v1.3 §4"), "candidates[].branches.*.cap.*": (CAP_COMPONENT, "Projection v1.3 §4"),
        "candidates[].branches.*.reach": (REACH, "Projection v1.3 §4"),
        "candidates[].branches.*.closures_beyond_LP[].domain": (IDENT, "Projection v1.3 §9"),
        "candidates[].branches.*.closures_beyond_LP[].established": (BOOL, "Projection v1.3 §9"),
        "candidates[].branches.*.closures_beyond_LP[].removes_route_needed_for_continuation": (BOOL, "Adequacy v0.10 §5.3"),
        "candidates[].branches.*.dtraj.*.timeline": (TIMELINE, S_FX), "candidates[].branches.*.dtraj.*.breach_reversibility": (REV_N, "Projection v1.3 §9"),
        "candidates[].branches.*.secondary_state_at_LP.*": (Spec("number|UNRESOLVED|token", lambda v: _isnum(v) or isinstance(v, str)), "Σ v1.16 §8 step 5"),
        "domains_meta.*.margin_order_ref": (IDENT_N, "Σ v1.16 §8 step 5"), "domains_meta.*.order": (ENUM(("TOTAL", "PARTIAL")), "Σ v1.16 §8 step 5"),
        "domains_meta.*.direction": (ENUM(("LOWER_IS_FARTHER", "HIGHER_IS_FARTHER")), "Σ v1.16 §8 step 5"),
        "domains_meta.*.pairs": (PAIRS, "Σ v1.16 §8 step 5"),
        "d1p_profile.order": (D1P_ORDER, "Σ v1.16 §7.1"), "fallback_profile.pairs": (PAIRS, "Σ v1.16 §8 step 6"),
        "fallback_profile.coarse": (TEXT_N, "Σ v1.16 §8 step 6 (a coarse entry is not a profile entry)"),
        "crit_records.*.status": (ENUM(("FINAL", "PROVISIONAL")), "Σ v1.16 §8.1"), "crit_records.*.classification": (ENUM(Crit), "GovCritical v0.6 §4"),
        "crit_records.*.computed_before_lock": (BOOL, "Σ v1.16 §8.1"),
        "override_coefficients.structure_class.*": (IDENT, "Σ v1.16 §8.1"),
        "objective_support.*.CS": (IDENTS, "Objective Interface v0.3 §7A"), "objective_support.*.US": (IDENTS, "Objective Interface v0.3 §7A"),
        "frame_locked": (BOOL, "Σ v1.16 §2"),
    },
    "REBUILD_HARNESS": {
        "stage": (ENUM(HARNESSABLE), "Fixture Schema §4 (a registered unit or composite stage)"), "token_available": (BOOL, "Master Architecture v1.6 §6"),
        "rebuild_from": (ENUM(PIPELINE), "Master Architecture v1.6 §6 (a pipeline stage)"),
    },
}


def _segs(p): return p.split(".")

_COMPILED = {s: [(_segs(p), spec, cite) for p, (spec, cite) in d.items()] for s, d in FIELD_SPECS.items()}
_CACHE = {}

def match(stage, path):
    """(spec, cite, pattern) of the pattern matching path segment by segment, or None. A pattern whose spec is None
    marks a section re-read by another operator (no check here)."""
    k = (stage, path)
    if k in _CACHE: return _CACHE[k]
    ps = _segs(path); res = None
    for pat, spec, cite in _COMPILED.get(stage, []):
        if len(pat) == len(ps) and all(a == "*" or a == b for a, b in zip(pat, ps)):
            res = (spec, cite, ".".join(pat)); break
        if pat[-1] == "*" and spec is None and len(ps) >= len(pat) and all(a == "*" or a == b for a, b in zip(pat[:-1], ps)):
            res = (None, cite, ".".join(pat)); break
    _CACHE[k] = res
    return res


def check(stage, path, value):
    """Raise CORRUPT INVALID_FIELD_VALUE if value violates the field's owner vocabulary."""
    m = match(stage, path)
    if m is None or m[0] is None: return
    if not m[0].check(value):
        from .types import IntegrityFailure, InvalidSubtype
        raise IntegrityFailure(stage, InvalidSubtype.CORRUPT, "INVALID_FIELD_VALUE", field=path, value=repr(value)[:80],
                               expected=m[0].name)
