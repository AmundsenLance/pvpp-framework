"""Domain adapter: the plug-in that supplies a domain's typed evidence to the decision stack and its execution context to ε.

The operators consume typed evidence records, not raw world state. A domain adapter is where perception, the domain model
and the projection service of a particular domain live (Runtime spec §4 steps 2–3). The orchestrator wires every field that
an upstream operator produces (H's envelopes into G, ℛ's regime into Π, Π's candidates into Π Completeness, and so on); the
adapter supplies only what the owners leave to the domain, keyed to the upstream records it is given.

Protocol (duck-typed):

    evidence(snapshot_id, t, state) -> {stage: evidence}         the snapshot's stage evidence (step 2)
    refresh(snapshot_id, t, stage, failure, state) -> {stage: evidence}
                                                                 revised evidence for a rebuild from `stage` (MA §6)
    policy(candidate_id) -> record                               the policy record Π populates (Active Policy State §4)
    framing_evidence(request, substitute) -> reply              the projection service's reply to a FRAMING_EVIDENCE_ONLY
                                                                 request (Shared Projection Service §10), echoing request_id,
                                                                 purpose, tested_policy and substitute
    context(policy_id, check, t, state) -> record | None         ε's current execution context (ε §§4–8). ENTRY and
                                                                 CONTINUATION are required. COMPLETION carries the completion
                                                                 facts and at_completion_point; it is required whenever a stop
                                                                 ends an episode
    derive_avs(state) -> record | None                           AVS derivation after the transition (spec §4 step 6)
"""
import copy

SNAPSHOT = "$SNAPSHOT"


def _bind(o, snapshot_id):
    if isinstance(o, dict):
        return {k: _bind(v, snapshot_id) for k, v in o.items()}
    if isinstance(o, list):
        return [_bind(v, snapshot_id) for v in o]
    if o == SNAPSHOT:
        return snapshot_id
    if isinstance(o, str) and SNAPSHOT in o:
        return o.replace(SNAPSHOT, snapshot_id)
    return o


class DomainAdapter:
    """Base class with the protocol's optional hooks."""

    def refresh(self, snapshot_id, t, stage, failure, state):
        return {}

    def context(self, policy_id, check, t, state):
        return None

    def framing_evidence(self, request, substitute):
        from .errors import AdapterError
        raise AdapterError(f"no projection service for framing evidence (request {request['request_id']})")

    def derive_avs(self, state):
        return None


class FixtureAdapter(DomainAdapter):
    """Serves a scenario's per-cycle evidence. The placeholder "$SNAPSHOT" is bound to the runtime's snapshot identity, so the
    adapter's records are bound to the snapshot the runtime fixed (Σ §2; ε §10)."""

    def __init__(self, scenario):
        self.cycles = scenario["cycles"]
        self.i = None
        self._policies = None
        self._replies = None

    def _cycle(self):
        return self.cycles[self.i]

    def begin(self, index):
        if index >= len(self.cycles):
            raise IndexError(f"scenario has {len(self.cycles)} cycles; cycle {index} requested")
        self.i = index
        self._policies = None
        self._replies = None

    def dt(self):
        return self._cycle().get("dt", 1)

    def evidence(self, snapshot_id, t, state):
        return _bind(copy.deepcopy(self._cycle()["evidence"]), snapshot_id)

    def refresh(self, snapshot_id, t, stage, failure, state):
        """A scenario's "rebuild" entry: revised stage evidence, and optionally revised policy records ("policies") and
        framing-evidence replies ("framing_replies")."""
        rb = _bind(copy.deepcopy(self._cycle().get("rebuild", {})), snapshot_id)
        self._policies = rb.pop("policies", None)
        self._replies = rb.pop("framing_replies", None)
        return rb

    def framing_evidence(self, request, substitute):
        """The fixture's projection service: the scenario's reply for the substitute ("framing_replies"), echoing the
        request's binding fields as a projection service does."""
        replies = self._replies if self._replies is not None else self._cycle().get("framing_replies", {})
        r = copy.deepcopy(replies.get(substitute["id"], {}))
        return {"request_id": request["request_id"], "purpose": request["purpose"], "tested_policy": request["policy"],
                "substitute": substitute, **r}

    def policy(self, candidate_id):
        pols = self._policies if self._policies is not None else self._cycle()["policies"]
        return copy.deepcopy(pols[candidate_id]) if candidate_id in pols else None

    def context(self, policy_id, check, t, state):
        """A scenario states only the contexts that differ from the fixture default: entry and continuation sufficient, no
        hard-constraint block, no phase, no open choice, no completion point. This is the fixture's statement of the
        domain's facts, not a runtime default (the runtime requires a context record from every adapter)."""
        c = self._cycle().get("context", {}).get(policy_id, {}).get(check)
        if c is not None: return copy.deepcopy(c)
        if check in ("ENTRY", "CONTINUATION"):
            return {"preconditions": None, "hard_constraint_blocks": False, "continuation_sufficient": True, "phase": None,
                    "open_decision_material_choice": None, "completion": None}
        return None
