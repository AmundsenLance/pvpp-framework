"""Typed objects, statuses and flags of the PV-PP framework, Version 2.3 (Phase 3 step 1).

Owner: Canonical State Object and Symbol Table v0.7 (§§4B, 4D, 8) and the owners each type cites.
Principles (Phase 3 plan §2): literal implementation; typed results throughout — UNRESOLVED and INVALID are
distinct types, never booleans or None (cross-cutting rule 4); inputs fixed before evaluation are immutable;
no scalar enters a decision path. Where a specification does not decide, the model raises SpecGap; where two
owners conflict, SpecDefect. Standard library only.
"""
from __future__ import annotations

import enum
from dataclasses import dataclass, field
from fractions import Fraction
from types import MappingProxyType
from typing import Any, Mapping, Optional, Tuple, Union


# ---------------------------------------------------------------------------------------------- citation
def cite(*sections: str):
    """Attach the owner sections a function implements (plan §4: every public function carries its citation)."""
    def deco(fn):
        fn.__owner__ = tuple(sections)
        return fn
    return deco


# ---------------------------------------------------------------------------------------------- numbers
@cite("Fixture Schema §5 (numbers)")
def num(x: Union[int, float, str, Fraction]) -> Fraction:
    """Exact rational from a decimal literal: 0.04 + 0.01 == 0.05 exactly. Booleans and None are rejected."""
    if isinstance(x, bool) or x is None:
        raise TypeError(f"not a number: {x!r}")
    if isinstance(x, Fraction):
        return x
    if isinstance(x, int):
        return Fraction(x)
    return Fraction(str(x))


# ---------------------------------------------------------------------------------------------- findings and failures
class SpecGap(Exception):
    """The specification does not decide the case (plan §2 item 2). The model never chooses instead."""
    def __init__(self, topic: str, detail: str = ""):
        super().__init__(f"SPEC_GAP {topic}: {detail}")
        self.topic, self.detail = topic, detail


class SpecDefect(Exception):
    """Two owners (or two rules of one owner) conflict on the case (plan §8)."""
    def __init__(self, topic: str, detail: str = ""):
        super().__init__(f"SPEC_DEFECT {topic}: {detail}")
        self.topic, self.detail = topic, detail


class InvalidSubtype(enum.Enum):
    """Master Architecture §4: subtypes of NO_SELECTION_INVALID_INPUT."""
    CORRUPT = "CORRUPT"
    STALE_REVISION = "STALE_REVISION"
    MISSING_REQUIRED_INPUT = "MISSING_REQUIRED_INPUT"
    ESTABLISHED_OMISSION = "ESTABLISHED_OMISSION"
    PROVISIONAL_AS_AUTHORITATIVE = "PROVISIONAL_AS_AUTHORITATIVE"
    UNIT_INCONSISTENCY = "UNIT_INCONSISTENCY"
    GOVERNANCE_CONFIGURATION = "GOVERNANCE_CONFIGURATION"


class IntegrityFailure(Exception):
    """An integrity failure (INVALID): broken or inconsistent inputs (Master Architecture §5). It requests the
    cycle's single rebuild; it is never epistemic uncertainty."""
    def __init__(self, stage: str, subtype: Optional[InvalidSubtype], kind: str, detail: str = "", **data: Any):
        super().__init__(f"INVALID at {stage}: {subtype.value if subtype else '?'} {kind} {detail}")
        self.stage, self.subtype, self.kind, self.detail, self.data = stage, subtype, kind, detail, data


@dataclass(frozen=True)
class Unresolved:
    """Typed epistemic result: valid inputs, evidence cannot establish a result (cross-cutting rule 4).
    Not falsy, not equal to INVALID, never a large number or an empty set."""
    reason: str = ""
    def __bool__(self):  # forbid accidental truthiness tests
        raise TypeError("UNRESOLVED has no truth value")


@dataclass(frozen=True)
class Invalid:
    """Typed integrity status of a record (e.g. H's INVALID); distinct from Unresolved."""
    subtype: InvalidSubtype
    kind: str = ""
    def __bool__(self):
        raise TypeError("INVALID has no truth value")


# ---------------------------------------------------------------------------------------------- horizons
@dataclass(frozen=True)
class Exact:
    t: Fraction
    def __post_init__(self): object.__setattr__(self, "t", num(self.t))

@dataclass(frozen=True)
class Censored:
    bound: Optional[Fraction] = None          # None: censored at the current L_P (or L_comp)
    def __post_init__(self):
        if self.bound is not None: object.__setattr__(self, "bound", num(self.bound))

@dataclass(frozen=True)
class UnboundedUnderAssumptions:
    covers_until: Fraction
    def __post_init__(self): object.__setattr__(self, "covers_until", num(self.covers_until))

@dataclass(frozen=True)
class BreachedAtSnapshot:
    pass

@dataclass(frozen=True)
class HorizonUnresolved:
    known_lower_bound: Optional[Fraction] = None

@dataclass(frozen=True)
class HorizonInvalid:
    subtype: InvalidSubtype

Horizon = Union[Exact, Censored, UnboundedUnderAssumptions, BreachedAtSnapshot, HorizonUnresolved, HorizonInvalid]


@cite("Fixture Schema §5 (horizons)", "H v1.9 §5", "Shared Projection Service v1.3 §8 item 5")
def horizon_from(enc) -> Horizon:
    """Decode ["EXACT", t] | ["CENSORED"(, b)] | ["UNBOUNDED", c] | ["UNRESOLVED"] | ["BREACHED"] | ["INVALID", s].
    Statuses are never converted into one another."""
    if not isinstance(enc, (list, tuple)) or not enc:
        raise IntegrityFailure("TYPES", InvalidSubtype.CORRUPT, "BAD_HORIZON_ENCODING", repr(enc))
    tag = enc[0]
    if tag == "EXACT" and len(enc) == 2: return Exact(enc[1])
    if tag == "CENSORED": return Censored(enc[1] if len(enc) > 1 and enc[1] is not None else None)
    if tag == "UNBOUNDED" and len(enc) == 2: return UnboundedUnderAssumptions(enc[1])
    if tag == "UNRESOLVED": return HorizonUnresolved(num(enc[1]) if len(enc) > 1 else None)
    if tag == "BREACHED": return BreachedAtSnapshot()
    if tag == "INVALID" and len(enc) == 2: return HorizonInvalid(InvalidSubtype(enc[1]))
    raise IntegrityFailure("TYPES", InvalidSubtype.CORRUPT, "BAD_HORIZON_ENCODING", repr(enc))


def _out(x: Fraction):
    return int(x) if x.denominator == 1 else float(x) if Fraction(str(float(x))) == x else str(x)

@cite("Fixture Schema §5 (horizons)")
def horizon_to(h: Horizon) -> list:
    if isinstance(h, Exact): return ["EXACT", _out(h.t)]
    if isinstance(h, Censored): return ["CENSORED"] if h.bound is None else ["CENSORED", _out(h.bound)]
    if isinstance(h, UnboundedUnderAssumptions): return ["UNBOUNDED", _out(h.covers_until)]
    if isinstance(h, HorizonUnresolved): return ["UNRESOLVED"]
    if isinstance(h, BreachedAtSnapshot): return ["BREACHED"]
    if isinstance(h, HorizonInvalid): return ["INVALID", h.subtype.value]
    raise TypeError(h)


# ---------------------------------------------------------------------------------------------- status vocabularies
class S(str, enum.Enum):
    """Base for string enums: values are the trace tokens of the owners."""
    def __str__(self): return self.value

class HStatus(S):          # H v1.9 §5
    EXACT_FINITE = "EXACT_FINITE"; RIGHT_CENSORED = "RIGHT_CENSORED"
    UNBOUNDED_UNDER_STATED_ASSUMPTIONS = "UNBOUNDED_UNDER_STATED_ASSUMPTIONS"
    UNRESOLVED = "UNRESOLVED"; BREACHED_AT_SNAPSHOT = "BREACHED_AT_SNAPSHOT"; INVALID = "INVALID"

class GBasis(S):           # G v0.8 §4; Symbol Table §8 (PRECAUTIONARY_DEPENDENCY retired by W3P1-03)
    BREACHED = "BREACHED"; ACUTE = "ACUTE"; EARLIEST_FINITE = "EARLIEST_FINITE"
    PRECAUTIONARY = "PRECAUTIONARY"; DEPENDENCY_CLOSURE = "DEPENDENCY_CLOSURE"

class GResult(S):          # G v0.8 §4
    NONEMPTY = "NONEMPTY"; EMPTY_NO_FINITE_THREAT_IN_WINDOW = "EMPTY_NO_FINITE_THREAT_IN_WINDOW"

class Severity(S):         # Φ v0.8 §6
    NONE = "NONE"; STABILIZATION = "STABILIZATION"; SURVIVAL = "SURVIVAL"; EXISTENTIAL = "EXISTENTIAL"
    UNRESOLVED = "UNRESOLVED"; NOT_DECLARED = "NOT_DECLARED"

class Regime(S):           # ℛ v0.7 §3; ordered by severity
    Mission = "Mission"; Stabilization = "Stabilization"; Survival = "Survival"; Existential = "Existential"
    @property
    def rank(self) -> int: return _REGIME_RANK[self]
_REGIME_RANK = {Regime.Mission: 0, Regime.Stabilization: 1, Regime.Survival: 2, Regime.Existential: 3}

class Reversibility(S):    # Symbol Table §4B default_breach_reversibility; Projection §9
    REVERSIBLE = "REVERSIBLE"; IRREVERSIBLE = "IRREVERSIBLE"; TERMINAL = "TERMINAL"; UNRESOLVED = "UNRESOLVED"

class Route(S):            # Symbol Table §4B: the two relation types, plus own domains
    OWN = "OWN"; DEPENDENCY_TO_OWN_DOMAIN = "DEPENDENCY_TO_OWN_DOMAIN"; CARE_RELATION = "CARE_RELATION"

class EvidenceStatus(S):   # Symbol Table §4B (RecoveryDependency_t); Typed Relational Memory §6A (care)
    EVIDENCED = "EVIDENCED"; DECLARED_UNCORROBORATED = "DECLARED_UNCORROBORATED"; UNRESOLVED = "UNRESOLVED"

class DependencyKind(S):   # Symbol Table §4B
    RECOVERY_NECESSARY = "RECOVERY_NECESSARY"; SUPPORTING = "SUPPORTING"

class Attemptability(S):   # Graph Layer v0.6 §6
    ATTEMPTABLE = "ATTEMPTABLE"; NOT_ATTEMPTABLE = "NOT_ATTEMPTABLE"; UNKNOWN = "UNKNOWN"

class GapFlag(S):          # Graph Layer v0.6 §7.7
    KNOWN_GAP_GRAPH = "KNOWN_GAP_GRAPH"; UNKNOWN = "UNKNOWN"; EVIDENCED_UNREACHABLE = "EVIDENCED_UNREACHABLE"

class Family(S):           # Π v0.10 §6
    CONTINUATION = "Continuation"; LOCAL_ADJUSTMENT = "Local adjustment"; STRUCTURAL_SHIFT = "Structural shift"
    EMERGENCY_OR_ESCAPE = "Emergency or escape"; INFORMATION_SEEKING = "Information-seeking"

class ConditionalClass(S): # Constraint System v0.8 §4 table: conditional = institutional, customary, contractual, self-imposed
    INSTITUTIONAL = "INSTITUTIONAL"; CUSTOMARY = "CUSTOMARY"; CONTRACTUAL = "CONTRACTUAL"; SELF_IMPOSED = "SELF_IMPOSED"

class Substrate(S):        # Π Completeness v0.6 §8
    CLEAN = "CLEAN"; UNCERTAIN = "UNCERTAIN"; EPISTEMICALLY_CONTAMINATED = "EPISTEMICALLY_CONTAMINATED"

class PiCOutcome(S):       # Π Completeness v0.6 §9
    PASS = "PASS"; ESTABLISHED_OMISSION = "ESTABLISHED_OMISSION"; POTENTIAL_OMISSION = "POTENTIAL_OMISSION"
    QUALIFIED_SUBSTRATE = "QUALIFIED_SUBSTRATE"; LAYERED = "LAYERED"

class Disposition(S):      # Domain Framing v0.7 §11
    CONFIRMED = "CONFIRMED"; EXPANDED = "EXPANDED"; NARROWED = "NARROWED"
    FRAMED_WITHOUT_UNTESTED_SUBSTITUTE = "FRAMED_WITHOUT_UNTESTED_SUBSTITUTE"; REBUILD_REQUESTED = "REBUILD_REQUESTED"
    REFRAMED = "REFRAMED"      # Domain Framing §11 draft 5 (OB1-R2): additions and removals in one framing

class FramingReply(S):     # Shared Projection Service v1.3 §10
    SUPPORTED_LOCAL = "SUPPORTED_LOCAL"; NOT_PRESERVING_LOCAL = "NOT_PRESERVING_LOCAL"
    FRAMING_EVIDENCE_UNRESOLVED = "FRAMING_EVIDENCE_UNRESOLVED"

class BranchKind(S):       # Shared Projection Service v1.3 §§4–5
    POLICY_INDEPENDENT = "POLICY_INDEPENDENT"; POLICY_DEPENDENT = "POLICY_DEPENDENT"
EPISTEMIC_RESPONSE = "UNRESOLVED_RESPONSE"; EPISTEMIC_CONDITION = "UNRESOLVED_CONDITION"

class Coverage(S):         # Shared Projection Service v1.3 §4
    SUPPORTED_SCOPE = "SUPPORTED_SCOPE"; PARTIAL = "PARTIAL"; UNKNOWN = "UNKNOWN"

class ProbStructure(S):    # Shared Projection Service v1.3 §4; Restoration Adequacy §7.2 item 2
    PARTITION = "PARTITION"; UNIONS = "UNIONS"; INDEPENDENT = "INDEPENDENT"

class Universe(S):         # Symbol Table §4D; Restoration Adequacy §7.2 item 6
    ACTUAL_OUTCOMES = "ACTUAL_OUTCOMES"; REPRESENTED_FAMILY = "REPRESENTED_FAMILY"

class Segment(S):          # Fixture Schema §5 (trajectories)
    IN = "IN"; OUT = "OUT"; UNRESOLVED = "UNRESOLVED"

class RouteEvidence(S):    # continuation routes (Projection §9; Adequacy §6.3)
    SUPPORTED = "SUPPORTED"; REFUTED = "REFUTED"; UNSETTLED = "UNSETTLED"; NONE = "NONE"

class BranchStatus(S):     # Restoration Adequacy §6.1
    SATISFIED = "SATISFIED"; FAILED = "FAILED"; UNRESOLVED = "UNRESOLVED"

class AdequacyClass(S):    # Restoration Adequacy §7
    ROBUSTLY_ADEQUATE = "ROBUSTLY_ADEQUATE"; RISK_TOLERANT_ADEQUATE = "RISK_TOLERANT_ADEQUATE"
    INADEQUATE = "INADEQUATE"; UNRESOLVED = "UNRESOLVED"
    @property
    def adequate(self) -> bool: return self in (AdequacyClass.ROBUSTLY_ADEQUATE, AdequacyClass.RISK_TOLERANT_ADEQUATE)

class Resp(S):             # Actor Purpose and Objective Interface §7A
    SUPPORTS = "SUPPORTS"; NEUTRAL = "NEUTRAL"; CONFLICTS = "CONFLICTS"; UNRESOLVED = "UNRESOLVED"

class Crit(S):             # Governing-Critical Structure §4
    CRITICAL = "CRITICAL"; NOT_CRITICAL = "NOT_CRITICAL"; BRANCH_DEPENDENT = "BRANCH_DEPENDENT"; UNRESOLVED = "UNRESOLVED"

class CritBranch(S):       # Governing-Critical Structure §5 step 6
    CRITICAL_ON_BRANCH = "CRITICAL_ON_BRANCH"; NOT_CRITICAL_ON_BRANCH = "NOT_CRITICAL_ON_BRANCH"; UNRESOLVED_ON_BRANCH = "UNRESOLVED_ON_BRANCH"

class Basis(S):            # Master Architecture §12 (selection bases only)
    SELECTED_BY_DOMINANCE = "SELECTED_BY_DOMINANCE"
    SELECTED_BY_DECLARED_PRIORITY_PROFILE = "SELECTED_BY_DECLARED_PRIORITY_PROFILE"
    SELECTED_RESIDUAL_AMONG_INCOMPARABLE = "SELECTED_RESIDUAL_AMONG_INCOMPARABLE"

class CycleOutcome(S):     # Master Architecture §4 (Ω_i(t))
    SELECTED = "SELECTED"; NO_SELECTION_INVALID_INPUT = "NO_SELECTION_INVALID_INPUT"
    NO_SELECTION_ALL_UNRESOLVED = "NO_SELECTION_ALL_UNRESOLVED"

class Flag(S):             # Symbol Table §8 record flags
    FALLBACK = "FALLBACK"; SUBSTRATE_QUALIFIED = "SUBSTRATE_QUALIFIED"; COVERAGE_QUALIFIED = "COVERAGE_QUALIFIED"
    STOP_BINDING_AMBIGUOUS = "STOP_BINDING_AMBIGUOUS"; HORIZON_LIMITED_BY_DEPLOYMENT = "HORIZON_LIMITED_BY_DEPLOYMENT"
    COMPRESSED_PROJECTION = "COMPRESSED_PROJECTION"; RELAXATION_NECESSARY = "RELAXATION_NECESSARY"
    RELAXATION_NOT_NECESSARY = "RELAXATION_NOT_NECESSARY"; OVERRIDE = "OVERRIDE"; PROFILE_CYCLE = "PROFILE_CYCLE"
    MISSING_STALENESS_LIMIT = "MISSING_STALENESS_LIMIT"; UNATTRIBUTED_ACUTE_THREAT = "UNATTRIBUTED_ACUTE_THREAT"
    UNRESOLVED_DEPENDENCY = "UNRESOLVED_DEPENDENCY"; UNSUPPORTED_CONTINUATION = "UNSUPPORTED_CONTINUATION"
QUALIFICATION_FLAGS = (Flag.SUBSTRATE_QUALIFIED, Flag.COVERAGE_QUALIFIED, Flag.HORIZON_LIMITED_BY_DEPLOYMENT, Flag.COMPRESSED_PROJECTION)
FALLBACK_TERMINAL = "FALLBACK_TERMINAL"     # outcome type (Σ §8); TERMINAL is only a reversibility status

class EntryResult(S):      # ε v1.9 §7
    ENTERED = "ENTERED"; SELECTED_NOT_ENTERED = "SELECTED_NOT_ENTERED"
    NOT_EXECUTED_GOVERNANCE_BLOCKED = "NOT_EXECUTED/GOVERNANCE_BLOCKED"

class ContCause(S):        # ε v1.9 §7, in check order
    LIMIT_EXPIRED = "LIMIT_EXPIRED"; INSUFFICIENT = "INSUFFICIENT"; GOVERNANCE_BLOCKED = "GOVERNANCE_BLOCKED"; SUFFICIENT = "SUFFICIENT"

class ContAction(S):       # ε v1.9 §7
    CONTINUE = "CONTINUE"; HOLD = "HOLD"; EXIT = "EXIT"; ABORT_RETURN = "ABORT_RETURN"; UNSUPPORTED_CONTINUATION = "UNSUPPORTED_CONTINUATION"

class CompletionResult(S): # ε v1.9 §7, by precedence
    COMPLETED = "COMPLETED"; COMPLETED_STAGED = "COMPLETED_STAGED"; PARTIAL = "PARTIAL"; FAILED = "FAILED"

class TerminationCause(S): # ε v1.9 §7
    COMPLETION = "COMPLETION"; EXIT = "EXIT"; ABORT_RETURN = "ABORT_RETURN"; EXTERNAL_TERMINATION = "EXTERNAL_TERMINATION"

class StopKind(S):         # Active Policy State §4
    HOLD = "HOLD"; EXIT = "EXIT"

class GBResult(S):         # Governance Binding §2
    PASS = "PASS"; CAP = "CAP"; CONSTRAIN = "CONSTRAIN"; BLOCK = "BLOCK"; ADVISE = "ADVISE"

class Advice(S):           # Governance Binding §6
    REPORT_ONLY = "REPORT_ONLY"; REFER_EXTERNAL_AUTHORITY = "REFER_EXTERNAL_AUTHORITY"; REQUEST_NEW_DECISION_CYCLE = "REQUEST_NEW_DECISION_CYCLE"

class AuthorityStatus(S):  # Governance Binding §7
    VALID = "VALID"; INVALID = "INVALID"; UNRESOLVED = "UNRESOLVED"

class GBProfile(S):        # Governance Binding §0
    MODEL = "MODEL"; GOVERNED = "GOVERNED"

class Direction(S):        # Governance Binding §4 table, trace direction
    RESTRICTIVE = "RESTRICTIVE"; MODEL_LIMITATION = "MODEL_LIMITATION"; DEPLOYMENT_INTERVENTION = "DEPLOYMENT_INTERVENTION"
    NOT_CLAIMED_MONOTONE = "NOT_CLAIMED_MONOTONE"; WIDENS = "WIDENS"

class Align(S):            # Layer 4A v1.10 §3
    ALIGNED = "ALIGNED"; NOT_ALIGNED = "NOT_ALIGNED"; UNRESOLVED = "UNRESOLVED"

class Threshold(S):        # Layer 4A v1.10 §4
    MET = "MET"; NOT_MET = "NOT_MET"; UNRESOLVED = "UNRESOLVED"; NOT_APPLICABLE = "NOT_APPLICABLE"

class EffectKind(S):       # Symbol Table §5A
    QUALIFIED_PV = "QUALIFIED_PV"; ADVERSE_CONSEQUENCE = "ADVERSE_CONSEQUENCE"; OTHER_CONSEQUENCE = "OTHER_CONSEQUENCE"
    UNRESOLVED_PRODUCTIVE_CLAIM = "UNRESOLVED_PRODUCTIVE_CLAIM"

class TerminalBoundaryStatus(S):  # System State Dynamics v0.8 §18 (REVERSIBLE_FAILURE retired, W2-27)
    MODELLED_MORTALITY = "MODELLED_MORTALITY"; PLANNED_DISSOLUTION = "PLANNED_DISSOLUTION"
    ABSORBING_TERMINAL = "ABSORBING_TERMINAL"; UNRESOLVED = "UNRESOLVED"

class ProfileEvidence(S):  # Symbol Table §4D
    DECLARED_BY_AGENT = "DECLARED_BY_AGENT"; INFERRED_FROM_EVIDENCE = "INFERRED_FROM_EVIDENCE"; MODELLER_ASSUMPTION = "MODELLER_ASSUMPTION"

class D1Dim(S):            # Σ v1.16 §6: the three D1 dimensions
    CAPABILITY = "capability"; REACH = "reach"; OBJECTIVES = "objectives"


@cite("Symbol Table v0.7 §8 (one meaning per symbol)")
def parse(enum_cls, value):
    """Parse a trace token into its enum; an undefined token is an integrity failure, never silently mapped."""
    try:
        return enum_cls(value)
    except ValueError:
        raise IntegrityFailure("TYPES", InvalidSubtype.CORRUPT, "UNDEFINED_TOKEN", f"{enum_cls.__name__}: {value!r}")


# ---------------------------------------------------------------------------------------------- immutability
def freeze(obj):
    """Deep-freeze a JSON-like value (dict → MappingProxyType, list → tuple) so fixed-before-evaluation inputs
    cannot be changed by a later stage (plan §2 item 4; cross-cutting rule 1)."""
    if isinstance(obj, Mapping):
        return MappingProxyType({k: freeze(v) for k, v in obj.items()})
    if isinstance(obj, (list, tuple)):
        return tuple(freeze(v) for v in obj)
    return obj


# ---------------------------------------------------------------------------------------------- framework records
@dataclass(frozen=True)
class DomainT:
    """Domain_t (Symbol Table §4B). Thresholds are domain-local; no cross-domain scale exists."""
    # every field is stated by the constructor (P3E4-02); None states that an optional Domain_t attribute is not declared
    domain_id: str
    owner_unit_id: str
    route: Route
    threshold: Optional[Fraction]
    revision: int
    default_breach_reversibility: Optional[Reversibility]
    irreversibility_invariant_in_scope: Optional[bool]
    margin_order_ref: Optional[str]
    margin_order: Optional[str]                   # "TOTAL" | "PARTIAL" (owned with the predicate)
    substitute_class_ref: Optional[str]


@dataclass(frozen=True)
class RecoveryDependency:
    """RecoveryDependency_t (Symbol Table §4B). Closure uses only EVIDENCED, RECOVERY_NECESSARY records (G §5.3)."""
    dependency_id: str
    dependent_domain_ref: str
    supporting_domain_ref: str
    kind: DependencyKind
    evidence_status: EvidenceStatus
    @property
    def drives_closure(self) -> bool:
        return self.kind is DependencyKind.RECOVERY_NECESSARY and self.evidence_status is EvidenceStatus.EVIDENCED


@dataclass(frozen=True)
class CareRelation:
    """CareRelation_t by reference (owner: Typed Relational Memory §6A). Only EVIDENCED qualifies (rule 3)."""
    relation_id: str
    domain_id: str
    other_unit_id: str
    evidence_status: EvidenceStatus
    @property
    def qualifies(self) -> bool: return self.evidence_status is EvidenceStatus.EVIDENCED


@dataclass(frozen=True)
class PressureSeverityProfile:
    """Φ-owned threshold triple (Φ v0.8 §6); τ_Stab < τ_S < τ_X on the domain's own scale. Not a DecisionProfile entry."""
    profile_id: str
    revision: int
    domain_ref: str
    unit: str
    tau_stab: Fraction
    tau_s: Fraction
    tau_x: Fraction
    def __post_init__(self):
        for f in ("tau_stab", "tau_s", "tau_x"):
            object.__setattr__(self, f, num(getattr(self, f)))
        if not (self.tau_stab < self.tau_s < self.tau_x):
            raise IntegrityFailure("PHI", InvalidSubtype.CORRUPT, "THRESHOLD_TRIPLE_ORDER", self.profile_id)


@dataclass(frozen=True)
class RiskToleranceEntry:
    """Symbol Table §4D risk_tolerance entry: per domain and severity or event class, with its reference universe.
    The universe is always stated (no default; P3E3-07). event_class is a string: the breach-reversibility classes are the
    baseline vocabulary, and a finer declared class is admitted once the R-A1 owner amendment lands (P3E3-13)."""
    domain: str
    event_class: str
    value: Fraction
    universe: Universe
    def __post_init__(self):
        object.__setattr__(self, "value", num(self.value))
        if not (0 <= self.value <= 1):
            raise IntegrityFailure("PROFILE", InvalidSubtype.CORRUPT, "TOLERANCE_OUT_OF_RANGE", self.domain)


@dataclass(frozen=True)
class Effective:
    """A declared parameter with any Governance Binding restriction applied; declared, restriction and effective
    values are all kept (Symbol Table §4D rule 4; Governance Binding §4 rule 3)."""
    declared: Any
    effective: Any
    restriction: Any = None
    direction: Optional[Direction] = None
    flags: Tuple[Flag, ...] = ()


@dataclass(frozen=True)
class DecisionProfile:
    """DecisionProfile_i (Symbol Table §4D). Fixed before evaluation; ordinal profiles are never weights.
    Requiredness is route-sensitive: an entry is required only by the route that uses it."""
    # every field is stated by the constructor (P3E4-02); None states 'not declared', which each route treats per its owner
    profile_id: str
    unit_id: str
    risk_tolerance: Tuple[RiskToleranceEntry, ...]
    priority_profile: Optional[Tuple[Tuple[D1Dim, ...], ...]]            # tiers
    planning_depth_by_regime: Optional[Mapping[Regime, Fraction]]
    continuation_window: Optional[Fraction]
    staleness_limit: Optional[Fraction]
    fallback_priority_profile: Optional[Tuple[Tuple[str, str], ...]]     # declared (higher, lower) pairs
    override_coefficients: Optional[Mapping[str, Fraction]]

    @cite("Symbol Table v0.7 §4D (planning_depth_by_regime)", "Master Architecture v1.6 §5")
    def planning_depth(self, regime: Regime) -> Fraction:
        """Required whenever L_P must be constructed; missing → MISSING_REQUIRED_INPUT (never a default depth)."""
        if self.planning_depth_by_regime is None or regime not in self.planning_depth_by_regime:
            raise IntegrityFailure("PROJECTION", InvalidSubtype.MISSING_REQUIRED_INPUT, "MISSING_REQUIRED_INPUT",
                                   field="planning_depth_by_regime")
        return num(self.planning_depth_by_regime[regime])

    @cite("Symbol Table v0.7 §4D (staleness_limit)", "Master Architecture v1.6 §9")
    def effective_staleness(self, cap: Optional[Fraction] = None) -> Effective:
        """Only routes that use it ask. Missing → effective zero, traced MISSING_STALENESS_LIMIT; the zero is the
        framework's fallback and is never attributed to the agent (declared stays None). A cap gives min."""
        if self.staleness_limit is None:
            return Effective(declared=None, effective=Fraction(0), flags=(Flag.MISSING_STALENESS_LIMIT,))
        d = num(self.staleness_limit)
        if cap is None:
            return Effective(declared=d, effective=d)
        return Effective(declared=d, effective=min(d, num(cap)), restriction=num(cap), direction=Direction.RESTRICTIVE)

    @cite("Symbol Table v0.7 §4D (risk_tolerance)", "Restoration Adequacy v0.10 §7.2 item 1")
    def tolerance(self, domain: str, event_class: str) -> Optional[RiskToleranceEntry]:
        """The declared entry, or None. None means 'not declared': only robust adequacy is available; for an
        IRREVERSIBLE or TERMINAL class the tolerance is zero unless explicitly declared."""
        for e in self.risk_tolerance:
            if e.domain == domain and e.event_class == str(getattr(event_class, "value", event_class)):
                return e
        return None


@dataclass(frozen=True)
class TerminalBoundary:
    """Terminal-boundary record (System State Dynamics §18). Only a qualified, candidate-independent boundary
    may cap L_P; MODELLED_MORTALITY never does."""
    status: TerminalBoundaryStatus
    time: Fraction
    candidate_independent: bool
    @property
    def may_cap_LP(self) -> bool:
        return self.candidate_independent and self.status in (TerminalBoundaryStatus.PLANNED_DISSOLUTION,
                                                              TerminalBoundaryStatus.ABSORBING_TERMINAL)


@cite("System State Dynamics v0.8 §18")
def terminal_boundary_from(d: Mapping) -> TerminalBoundary:
    try:
        st = TerminalBoundaryStatus(d["status"])
    except ValueError:
        raise IntegrityFailure("PROJECTION", InvalidSubtype.CORRUPT, "UNDEFINED_TERMINAL_STATUS", repr(d["status"]))
    # candidate independence is a stated qualification (System State Dynamics §18), never assumed either way (P3E4-02)
    return TerminalBoundary(st, num(d["time"]), d["candidate_independent"] is True)


# ---------------------------------------------------------------------------------------------- output labels
# Record labels that are not owner enumerations but fixed field values of the stage outputs (Fixture Schema §4).
LABELS = {
    "regime_basis": frozenset({f"{p}_{c}" for p in ("X", "S", "Stab") for c in "abcd"} | {"MISSION", "IRREVERSIBLE_BREACH",
                     "BREACH_REVERSIBILITY_UNRESOLVED", "UNATTRIBUTED_ACUTE_THREAT"}),            # ℛ v0.7 §6
    "cert_absent_reason": frozenset({"UNRESOLVED_PEER", "SHORTER_CENSORED_PEER", "NO_EXACT_FINITE"}),   # ℛ v0.7 §4
    "route": frozenset({"PROCEED", "REBUILD_PI", "REBUILD_GRAPH", "CONTINUE", "LOCK", "REBUILD", "SNAPSHOT_VALID",
                        "NO_SELECTION_INVALID_INPUT"}),
    "attribution": frozenset({"GRAPH", "PI"}),                                                       # Π Completeness §9
    "requirement": frozenset({"CONTINUATION", "MISSION_DEVELOPMENT", "EXIT_CLASS", "REGIME_FAMILY"}),   # Π Completeness §§6–7
    "comparison_basis": frozenset({"BRANCH_BY_BRANCH", "ENVELOPE"}),                                 # Σ §5
    "deciding": frozenset({"STAGE_1", "STAGE_2", "D1", "PROFILE", "RESIDUAL"} | {f"FB_STEP_{k}" for k in range(1, 8)}),
    "constraint_removal": frozenset({"REGIME_DOES_NOT_PERMIT", "NOT_GENUINELY_CONDITIONAL", "HARD_CONSTRAINT", "NOT_EXECUTABLE"}),
    "eligibility_basis": frozenset({"REGIME_PERMITTED_VIOLATION"}),
    "failure_condition": frozenset({"PRE_RECOVERY_VIABILITY", "NO_RECOVERY_ENTRY", "JOINT_SUSTAINMENT", "CONTINUATION_REFUTED",
                                    "BREACHED_NOT_RESTORED"}),                                       # Adequacy §§5–6
    "integrity_kind": frozenset({"EMPTY_VALID_SET", "CONTRADICTORY_RECORDS", "CREDIBLE_CLOSURE_NOT_BRANCHED",
                                 "EMPTY_BRANCH_SET_MALFORMED_PROTOCOL", "FRAMING_REQUEST_FIELDS_MISSING", "SNAPSHOT_RECORD_WRONG",
                                 "UNDEFINED_TERMINAL_STATUS", "TAU_OUT_OF_RANGE", "UNDEFINED_TOKEN", "BAD_HORIZON_ENCODING",
                                 "THRESHOLD_TRIPLE_ORDER", "TOLERANCE_OUT_OF_RANGE", "MISSING_REQUIRED_INPUT"}),
    "authority_reason": frozenset({"SCOPE_MISMATCH", "EXPIRED", "REVOKED", "MALFORMED", "NOT_INDEPENDENT", "NO_RECORD"}),
    "size_one_basis": frozenset({"ONE_CREDIBLE_CONDITION_PRE_PROJECTION"}),
    "projection_method": frozenset({"ORDINARY", "COMPRESSED"}),
    "probability_status": frozenset({"CALIBRATED", "UNCALIBRATED", "NOT_AVAILABLE"}),
    "measure_value": frozenset({"NOT_REPORTED", "NOT_APPLICABLE"}),
    "crit_type": frozenset({"NO_GOVERNING_DOMAINS"}),
    "routing_reject": frozenset({"NO_REALIZED_CAPABILITY_WITNESS", "NO_RETENTION_WITNESS", "NEGATIVE_PV_NOT_REPRESENTABLE"}),
    "compat": frozenset({"TRUE", "FALSE", "UNRESOLVED"}),
    "trigger_prefix": frozenset({"INFO_SEEKING", "REPROJECT", "REOBSERVE", "REEVALUATE_NEXT_CYCLE", "GOVERNANCE_BLOCKED",
                                 "UNSUPPORTED_CONTINUATION"}),
    "process": frozenset({"ACCEPTED", "REFUSED", "OWNER_HASH_MISMATCH", "CIRCULAR_ORACLE", "FROZEN_AFTER_MODEL"}),
    "flag_prefix": frozenset({"VIOLATES"}),
}
# Tokens retired in 2.3 that the model must never produce (Symbol Table §§8–9).
RETIRED = frozenset({"PRECAUTIONARY_DEPENDENCY", "SAFETY_CERTIFIED", "DEFER_HORIZON_ORDER", "DEFER_BREACH_TRANSITION",
                     "NO_AUTHORITATIVE_CRITICALITY", "NOMINATE_ONLY", "DEFER_UNRESOLVED", "NO_SELECTION_CORRUPT_INPUT",
                     "REVERSIBLE_FAILURE", "TERMINAL_OUTCOME"})
# Topics of the findings frozen in the register as expected SPEC_GAP or SPEC_DEFECT (control/PHASE3_STEP0_FROZEN.md).
SPEC_TOPICS = frozenset({"SIGMA_EMPTY_VALID_SET_SUBTYPE", "FRAMING_REBUILD_SCOPE_OMITS_PHI_H", "R_PARTIAL_DEESCALATION",
                         "PI_COMPLETENESS_STOP_BINDING_ROW", "CONSTRAINTS_RELAXABLE_CLASSES_UNDECLARED", "FRAMING_MIXED_SUBSTITUTE_EVIDENCE",
                         "ADEQUACY_HAZARD_ON_FAILED_CORRIDOR", "ADEQUACY_UNTESTED_SUBSTITUTE_STATUS", "PROFILE_PRECEDENCE_TRANSITIVITY"})
ENCODING_TAGS = frozenset({"EXACT", "CENSORED", "UNBOUNDED", "UNRESOLVED", "BREACHED", "INVALID"})

# Vocabulary versioned at the A2 change point (P3E5-07): integrity kinds and candidate finding topics the model produces that
# the frozen register does not use. A2 vectors may assert only tokens in the frozen vocabulary or in this versioned set;
# test_produced_tokens_are_versioned keeps the set complete against the model source.
VOCAB_VERSION = "A2-draft-1"
A2_INTEGRITY_KINDS = frozenset({
    "CANDIDATE_MISSING_FROM_ADEQUACY_PARTITION", "IDENTITY_CONFLICT", "COVERAGE_RECORD_MISSING",
    "DANGLING_DEPENDENCY_REFERENCE", "FOREIGN_WITHOUT_ROUTE", "FRAMING_INPUT_BINDING", "G_BUILT_ON_SUPERSEDED_H",
    "G_SNAPSHOT_MISMATCH", "IDENTITY_INCOMPLETE", "INVALID_FIELD_VALUE", "KNOWN_BRANCH_MISSING", "MISSING_H_RECORD",
    "MISSING_P_THETA_OUTPUT", "PROFILE_BINDING", "PROFILE_REVISION", "SNAPSHOT_MISMATCH",
    "STALE_H_REVISION", "STALE_THRESHOLD_PROFILE", "UNDEFINED_ENVELOPE_STATUS", "UNDEFINED_TRANSFORMATION_CLASS",
    "VIOLATED_CONSTRAINT_NOT_DECLARED",
    # STAGE_FIELD_SCHEMA v1 failure kinds: an undeclared field (schema strictness) and a threshold profile that breaks ℛ §5
    "EXTRA_FIELD", "PROFILE_CONSTRAINT",
    # H §9 kinds returned through H's integrity list
    "UNIT_INCONSISTENCY", "STALE_RECORD_REVISION", "STALE_THRESHOLD_REVISION", "ACTUAL_PERCEIVED_SOURCE_MISMATCH",
    "CROSSING_WITHOUT_VALID_SOLVER"})
A2_LABELS = {"size_one_basis": frozenset({"NO_CREDIBLE_CONDITION"}),
             "regime_basis": frozenset({"HYSTERESIS_HOLD", "ESCALATION_MONOTONICITY", "PARTIAL_DEESCALATION"}),   # ℛ §7 items 1–2
             "disposition": frozenset({"REFRAMED"})}                     # Domain Framing §11 draft 5   # ℛ §7 items 2 and 1 (SF-01)         # Projection v1.3 §5 item 4 (T5-P-08 assertion)
CANDIDATE_SPEC_TOPICS = frozenset({"FRAMING_REBUILD_SUBTYPE", "ADEQUACY_UNRESOLVED_BASELINE_MATCHING", "SIGMA_OVERRIDE_EARLIEST_DOMAIN_TIE"})   # the R-Σ1, R-Σ3 and R-Σ4 topics were resolved by owner batch 1

__all__ = [n for n in dir() if not n.startswith("_")]
