"""External-input records, recorded replay and the orchestration check (Runtime spec §6 replay capabilities, §7 trace).

- Recording. Every call the runtime makes to the adapter or the environment is logged in order (phase EXTERNAL) with its
  arguments and result. This is capability 3, the audit record of external inputs, and what capability 1 replays from.
- Recorded replay. RecordedAdapter and RecordedEnvironment serve a stored cycle's external records back in order; a call that
  differs from the record (method or arguments) is a divergence. Re-running the cycle on the stored pre-state over them is
  decision and execution re-execution: it recomputes the wiring, the token, every invocation and the result.
- Orchestration check. check_orchestration verifies the logged sequence against the cycle contract: the stack order with its
  invocation points, the rebuild boundaries, the ε checks owed to the selection and to each episode, and one transition.
  It runs in step 9 of every cycle and again on replay."""
from .decision import ORDER, STAGE_NAME
from .errors import AdapterError
from .trace import canonical, sha

_NOSTATE = object()
ADAPTER_METHODS = ("evidence", "refresh", "policy", "context", "framing_evidence", "derive_avs", "bind_proposal")


class Recorder:
    """Wraps an adapter or environment; logs each protocol call with its complete input. For a state-dependent method the
    state view passed is stored as an immutable content-addressed record and the call's input holds its reference
    ("state"), so the log identifies exactly the state the external result was produced from (T219-01)."""

    def __init__(self, inner, log, kind):
        self._inner, self._log, self._kind = inner, log, kind

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def _call(self, method, args, fn, state=_NOSTATE):
        if state is not _NOSTATE:
            args = {**args, "state": self._log.put(state)}
        out = canonical(fn())
        self._log.record("EXTERNAL", method, self._kind, canonical(args), out)
        return out

    # adapter protocol
    def evidence(self, snapshot_id, t, state):
        return self._call("evidence", {"snapshot_id": snapshot_id, "t": t}, lambda: self._inner.evidence(snapshot_id, t, state),
                          state)

    def refresh(self, snapshot_id, t, stage, failure, state):
        return self._call("refresh", {"snapshot_id": snapshot_id, "t": t, "stage": stage, "failure": failure},
                          lambda: self._inner.refresh(snapshot_id, t, stage, failure, state), state)

    def policy(self, candidate_id):
        return self._call("policy", {"candidate_id": candidate_id}, lambda: self._inner.policy(candidate_id))

    def context(self, policy_id, check, t, state):
        return self._call("context", {"policy_id": policy_id, "check": check, "t": t},
                          lambda: self._inner.context(policy_id, check, t, state), state)

    def framing_evidence(self, request, substitute):
        return self._call("framing_evidence", {"request": request, "substitute": substitute},
                          lambda: self._inner.framing_evidence(request, substitute))

    def derive_avs(self, state):
        if not hasattr(self._inner, "derive_avs"): return None
        return self._call("derive_avs", {}, lambda: self._inner.derive_avs(state), state)

    def bind_proposal(self, proposal, lookup):
        """Optional hook (build 2.3.266, IR-1). Logged with the complete proposal; the read-only lookup is not part of the record."""
        return self._call("bind_proposal", {"proposal": proposal}, lambda: self._inner.bind_proposal(proposal, lookup))

    # environment protocol
    def realize(self, t, attempts, state):
        return self._call("realize", {"t": t, "attempts": attempts}, lambda: self._inner.realize(t, attempts, state), state)

    # authority source (GOVERNED)
    def records(self, point, subject, unit, snapshot_id, scope_id, t):
        a = {"point": point, "subject": subject, "unit": unit, "snapshot_id": snapshot_id, "scope_id": scope_id, "t": t}
        return self._call("records", a, lambda: self._inner.records(point, subject, unit, snapshot_id, scope_id, t))

    def evidence_for(self, record, t):
        fn = getattr(self._inner, "evidence_for", None) or self._inner.evidence
        return self._call("evidence_for", {"record_id": record.get("record_id"), "record": record, "t": t}, lambda: fn(record, t))

    def refresh_authority(self):
        fn = getattr(self._inner, "refresh_authority", None) or getattr(self._inner, "refresh", None)
        return self._call("refresh_authority", {}, lambda: fn() if fn else None)

    # provider port (GOVERNED effect gate)
    def execute(self, admission, effect):
        return self._call("execute", {"admission": admission, "effect": effect}, lambda: self._inner.execute(admission, effect))

    def lookup(self, admission):
        return self._call("lookup", {"admission": admission}, lambda: self._inner.lookup(admission))


class Divergence(AdapterError):
    """Replay asked for an external input the record does not hold."""


class _Recorded:
    def __init__(self, entries, blob, kind):
        self._q = [e for e in entries if e["phase"] == "EXTERNAL" and e["operator"] == kind]
        self._blob, self._i = blob, 0

    def _next(self, method, args, state=_NOSTATE):
        """Serve the next recorded output, only if the call matches the record: the same method, the same arguments and, for
        a state-dependent method, a reconstructed state view whose reference equals the recorded one (T219-01)."""
        if state is not _NOSTATE:
            args = {**args, "state": sha(state)}
        if self._i >= len(self._q):
            raise Divergence(f"replay requested {method}{args} beyond the recorded external inputs")
        e = self._q[self._i]; self._i += 1
        rec = self._blob(e["input"])
        if e["stage"] == method and "state" in args and isinstance(rec, dict) and {k: v for k, v in rec.items() if k != "state"} \
                == {k: v for k, v in canonical(args).items() if k != "state"} and rec.get("state") != args["state"]:
            raise Divergence(f"replay {method} at seq {e['seq']}: the reconstructed state view {args['state'][:12]}… differs "
                             f"from the recorded state reference {str(rec.get('state'))[:12]}…")
        if e["stage"] != method or rec != canonical(args):
            raise Divergence(f"replay requested {method}{canonical(args)}; the record holds {e['stage']} at seq {e['seq']}")
        return self._blob(e["output"])

    def exhausted(self):
        return self._i == len(self._q)


class RecordedAdapter(_Recorded):
    def __init__(self, entries, blob):
        super().__init__(entries, blob, "ADAPTER")
        self._avs = any(e["stage"] == "derive_avs" for e in self._q)

    def evidence(self, snapshot_id, t, state): return self._next("evidence", {"snapshot_id": snapshot_id, "t": t}, state)

    def refresh(self, snapshot_id, t, stage, failure, state):
        return self._next("refresh", {"snapshot_id": snapshot_id, "t": t, "stage": stage, "failure": failure}, state)

    def policy(self, candidate_id): return self._next("policy", {"candidate_id": candidate_id})

    def context(self, policy_id, check, t, state):
        return self._next("context", {"policy_id": policy_id, "check": check, "t": t}, state)

    def framing_evidence(self, request, substitute):
        return self._next("framing_evidence", {"request": request, "substitute": substitute})

    def derive_avs(self, state):
        return self._next("derive_avs", {}, state) if self._avs else None

    def bind_proposal(self, proposal, lookup):
        return self._next("bind_proposal", {"proposal": proposal})


class RecordedAuthority(_Recorded):
    def __init__(self, entries, blob):
        super().__init__(entries, blob, "AUTHORITY")

    def records(self, point, subject, unit, snapshot_id, scope_id, t):
        return self._next("records", {"point": point, "subject": subject, "unit": unit, "snapshot_id": snapshot_id,
                                      "scope_id": scope_id, "t": t})

    def evidence_for(self, record, t):
        return self._next("evidence_for", {"record_id": record.get("record_id"), "record": record, "t": t})

    def refresh_authority(self):
        return self._next("refresh_authority", {})


class RecordedProvider(_Recorded):
    def __init__(self, entries, blob):
        super().__init__(entries, blob, "PROVIDER")
        # ProviderPort invokes both execute and lookup on worker threads. Cache the
        # immutable trace payloads while replay is on its owner thread so lookup
        # replay does not call a thread-affine SQLite connection from that worker.
        # The cursor is protected because provider callbacks can complete on a
        # different thread from the cycle runner.
        import threading
        self._lock = threading.Lock()
        self._records = [(e, blob(e["input"]), blob(e["output"])) for e in self._q]

    def _next(self, method, args, state=_NOSTATE):
        if state is not _NOSTATE:
            args = {**args, "state": sha(state)}
        with self._lock:
            if self._i >= len(self._records):
                raise Divergence(f"replay requested {method}{args} beyond the recorded external inputs")
            e, recorded_args, recorded_output = self._records[self._i]
            self._i += 1
        if e["stage"] != method or recorded_args != canonical(args):
            raise Divergence(f"replay requested {method}{canonical(args)}; the record holds {e['stage']} at seq {e['seq']}")
        return recorded_output

    def execute(self, admission, effect): return self._next("execute", {"admission": admission, "effect": effect})

    def lookup(self, admission):
        recorded = self._next("lookup", {"admission": admission})
        # Recovery's trace record wraps its provider lookup result so the evidence
        # field is explicit; the provider protocol itself returns the receipt.
        return recorded.get("receipt") if isinstance(recorded, dict) and "receipt" in recorded else recorded


class RecordedEnvironment(_Recorded):
    def __init__(self, entries, blob):
        super().__init__(entries, blob, "ENVIRONMENT")

    def realize(self, t, attempts, state): return self._next("realize", {"t": t, "attempts": attempts}, state)


# ------------------------------------------------------------------ orchestration check
def _passes(entries):
    """Split the DECIDE stage invocations into contiguous runs of the stack order."""
    seq = [e for e in entries if e["phase"] == "DECIDE" and e["stage"] != "FRAMING_EVIDENCE"]
    names = [STAGE_NAME.get(k, k) for k in ORDER]
    passes, cur, expect = [], [], None
    for e in seq:
        st = e["stage"]
        if cur and expect is not None and expect < len(names) and names[expect] == st:
            cur.append(e); expect += 1; continue
        if cur: passes.append(cur)
        starts = [i for i, n in enumerate(names) if n == st]
        cur, expect = [e], (starts[0] + 1 if starts else None)
    if cur: passes.append(cur)
    return passes, names


def check_orchestration(result, pre_act):
    """Problems in the logged cycle sequence; an empty list means the sequence meets the contract."""
    P, inv = [], result["invocations"]
    passes, names = _passes(inv)
    rb = result["rebuild"]
    used = rb["used"] if rb else 0
    b1_token = bool(rb) and rb.get("requested_by") == "B1"         # GOVERNED: the token was used by B1 at the snapshot
    b1_fail = result.get("failing_stage") == "B1"
    want = 0 if b1_fail else 1 if b1_token else 1 + used
    if len(passes) != want:
        P.append(f"DECIDE: {len(passes)} pass(es) for {used} rebuild(s)")
    # Governance Binding (GB §1: B1 at the snapshot, B2 at ε checks after sufficiency, B3 after the outcome; nowhere else)
    gov = [e for e in inv if e["phase"] == "GOVERN"]
    if result.get("profile") != "GOVERNED":
        if gov: P.append("GOVERN: a binding call in the MODEL profile")
    else:
        b1s = [i for i, e in enumerate(inv) if e["phase"] == "GOVERN" and e["stage"] == "B1"]
        first_decide = next((i for i, e in enumerate(inv) if e["phase"] == "DECIDE"), len(inv))
        if len(b1s) != (2 if b1_token else 1) or any(i > first_decide for i in b1s):
            P.append("GOVERN: B1 is not called once at the snapshot (twice when it used the token), before evaluation")
        eps_b2 = [e for e in inv if e["phase"] == "REALIZE" and e.get("b2_called")]
        b2s = [e for e in gov if e["stage"] == "B2"]
        if len(b2s) != len(eps_b2):
            P.append(f"GOVERN: {len(b2s)} B2 call(s) for {len(eps_b2)} ε check(s) that reached B2")
        b3s = [e for e in gov if e["stage"] == "B3"]
        if len(b3s) != (1 if "B3" in (result.get("governance") or {}) else 0) or len(b3s) > 1:
            P.append("GOVERN: B3 is not called exactly at its points")
    if passes:
        if passes[0][0]["stage"] != "PHI": P.append("DECIDE: the first pass does not start at PHI")
        if rb and not b1_token and passes[0][-1]["stage"] != rb["requested_by"]:
            P.append(f"DECIDE: the first pass ends at {passes[0][-1]['stage']}, not at the failing stage {rb['requested_by']}")
        if rb and used and not b1_token and len(passes) > 1 and passes[1][0]["stage"] != STAGE_NAME.get(rb["from"], rb["from"]):
            P.append(f"DECIDE: the rebuild starts at {passes[1][0]['stage']}, not at {rb['from']}")
        last = passes[-1][-1]
        if result["outcome"] == "NO_SELECTION_INVALID_INPUT":
            if last["stage"] != result.get("failing_stage"): P.append("DECIDE: an invalid-input cycle does not end at its failing stage")
        elif last["stage"] != "SIGMA" or [e["stage"] for e in passes[-1]][-1] != names[-1]:
            P.append("DECIDE: a resolved cycle does not end at SIGMA")
        after_prov = ORDER.index("CRIT_PROVISIONAL")
        for p in passes:
            crit = [e for e in p if e["stage"] == "CRIT" and e["operator"] != "WIRING"]
            starts_late = p[0]["stage"] in names[after_prov + 1:] and p[0]["stage"] != "CRIT"
            allowed = ([], [False]) if starts_late else ([], [True], [True, False])
            if [c.get("provisional") for c in crit] not in allowed:
                P.append("DECIDE: criticality is not provisional before the frame lock and final after it")
    fe = [i for i, e in enumerate(inv) if e["stage"] == "FRAMING_EVIDENCE"]
    for i in fe:
        nxt = next((e for e in inv[i + 1:] if e["phase"] == "DECIDE" and e["stage"] != "FRAMING_EVIDENCE"), None)
        prv = next((e for e in reversed(inv[:i]) if e["phase"] == "DECIDE" and e["stage"] != "FRAMING_EVIDENCE"), None)
        rebuild_at_framing = rb is not None and rb.get("used") and rb.get("from") == "FRAMING"
        if nxt is None or nxt["stage"] != "FRAMING" or not (prv is not None and prv["stage"] == "CRIT" or rebuild_at_framing):
            P.append("DECIDE: framing evidence is not served inside the Framing stage after provisional criticality")
    # ε (spec §4 step 4)
    real = [e for e in inv if e["phase"] == "REALIZE"]
    entries = [e for e in real if e.get("check") == "ENTRY"]
    if (result["outcome"] == "SELECTED") != (len(entries) == 1) or len(entries) > 1:
        P.append("REALIZE: the entry check does not match the outcome")
    by = {}
    for e in real:
        if e.get("check") != "ENTRY": by.setdefault(e["subject"], []).append(e["check"])
    for eid, ep in pre_act.items():
        got = by.pop(eid, [])
        if ep["status"] == "held":
            if got not in ([], ["COMPLETION"]): P.append(f"REALIZE: held episode {eid} received {got}")
        elif got not in (["CONTINUATION"], ["COMPLETION"], ["CONTINUATION", "COMPLETION"]):
            P.append(f"REALIZE: active episode {eid} received {got}")
        elif got == ["CONTINUATION", "COMPLETION"] and eid not in result["ended"]:
            P.append(f"REALIZE: episode {eid} received a completion check without ending")
    for eid in by: P.append(f"REALIZE: ε check for an episode not in Act: {eid}")
    for eid, e in result["ended"].items():
        if e.get("result") is None: P.append(f"REALIZE: ended episode {eid} has no completion result")
    # transition (spec §4 step 6)
    tr = [i for i, e in enumerate(inv) if e["stage"] == "L1_TRANSITION"]
    last_real = max([i for i, e in enumerate(inv) if e["phase"] == "REALIZE"], default=-1)
    if len(tr) != 1 or tr[0] < last_real: P.append("TRANSITION: not exactly one transition after the ε checks")
    return P
