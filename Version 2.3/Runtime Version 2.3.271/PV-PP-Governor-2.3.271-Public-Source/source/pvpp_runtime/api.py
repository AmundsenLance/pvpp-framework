"""The 2.3 public API: one class, Runtime (Runtime spec §4, one cycle per call; §5 persistence; §7 trace and replay).

    rt = Runtime(unit, profile, adapter, environment, initial_state, store=None, resume=False, overwrite=False)
    rt.run_cycle() -> cycle result          one canonical cycle (steps 1–11)
    rt.run(n=None) -> [cycle result]        n cycles, or every cycle the adapter offers
    rt.replay(index) -> report              orchestration check, cycle re-execution, operator re-execution, transition
    Runtime.open(path)                      a store, for replay and audit only
    Runtime.from_scenario(scenario, ...)    fixture adapter and environment from a scenario dict
    rt.configure(config)                    a governance configuration change, effective at the next snapshot
    rt.reconcile(admission_id, now=None)    operator reconciliation of an INDETERMINATE admission (GOVERNED)
    rt.state                                the loop state x_i(t)

Profiles: MODEL (pure theory; the Governance Binding is the identity) unless a governance configuration is given, then
GOVERNED (Governance Binding B1, B2, B3; authority records verified per §7; admission journal and effect gate)."""
import copy
import uuid
import sqlite3
from types import SimpleNamespace

from . import __version__
from .adapter import FixtureAdapter
from .decision import Decision, OPERATORS, SpecificationFinding
from .environment import FixtureEnvironment
from .execution import realize, attempts, persist
from .errors import AdapterError, RuntimeDefect, SpecificationFinding, RecordIntegrityError  # noqa: F401,F811
from .audit import Recorder, RecordedAdapter, RecordedEnvironment, RecordedAuthority, RecordedProvider, check_orchestration
from . import governed as G
from .learning import classify, default_learn, default_remember
from .store import Store
from .trace import InvocationLog, canonical, dumps, sha

OUTCOMES = ("SELECTED", "NO_SELECTION_INVALID_INPUT", "NO_SELECTION_ALL_UNRESOLVED")
PROFILE_KEYS = ("risk_tolerance", "staleness_limit", "W_c", "planning_depth_by_regime", "priority_profile",
                "fallback_priority_profile", "override_coefficients")


def _initial_loop(initial_state):
    return {"t": 0, "cycle": 0, "S": copy.deepcopy(initial_state["S"]), "AVS": None, "K": {"observations": {}}, "M": [],
            "Com": copy.deepcopy(initial_state.get("Com", [])), "Act": {}, "history": [],
            "rpers": {"prior_regime": None, "prior_h_G_ub": None, "scope": None},
            "au_route": None, "iu_start": None, "last_valid_t": None, "prior_triggers": [], "carry": []}


class Runtime:
    def __init__(self, unit, profile, adapter, environment, initial_state, store=None, resume=False,
                 learn=default_learn, remember=default_remember, governance=None, authority=None, provider=None,
                 overwrite=False):
        missing = [k for k in PROFILE_KEYS if k not in profile]
        if missing: raise ValueError(f"decision profile is missing declared fields {missing} (Symbol Table §4D)")
        if resume and overwrite: raise ValueError("resume and overwrite exclude each other")
        self.unit, self.profile, self.adapter, self.env = unit, copy.deepcopy(profile), adapter, environment
        self.learn, self.remember = learn, remember
        self.governance, self._pending, self.authority, self.provider = G.check_config(governance), None, authority, provider
        if self.governance is not None and self.governance["permission_required"] and provider is None:
            raise ValueError("a required permission needs an effect provider")
        if self.governance is not None and store is None:
            store = ":memory:"                                   # the admission journal needs a store
        self.store = Store(store) if isinstance(store, str) else store
        self._applied = self.store.meta("governance_applied") if (resume and self.store is not None) else None
        self.results, self.run_id = [], None
        last = self.store.last_index() if self.store is not None else None
        active = self.store.get_deferred_cycle(unit_id=self.store.meta("unit")) if resume and self.store is not None else None
        if active is not None:
            checkpoint = self.store.checkpoint()
            prior = self.store.state(last if last is not None else -1)
            run_id = self.store.meta("run_id")
            if (self.store.meta("unit") != unit or self.store.meta("profile") != self.profile
                    or active["run_id"] != run_id or not run_id
                    or sha(self.governance) != active["config_hash"]
                    or checkpoint is None or sha(checkpoint) != active["checkpoint_hash"]
                    or checkpoint["context"]["pre_state"] != prior):
                raise ValueError("DEFERRED_RESUME_BINDING_MISMATCH")
            self.run_id, self.state = run_id, prior
            return
        if last is None and self.store is not None and self.store.has_admissions():
            # a journal without cycles belongs to a run whose commit failed (RD-225-01): one run per store (RD-224-03)
            raise ValueError(f"store {getattr(self.store, 'path', '')!r} holds no cycles but an admission journal "
                             f"(GOVERNED) of run {self.store.meta('run_id')}; a journal is never overwritten: "
                             f"use a new store")
        if resume and last is not None:
            # continue the stored run: it must be the same unit and profile (V2.3.225, RD-224-03)
            if self.store.meta("unit") != unit:
                raise ValueError(f"resume: the store holds a run of unit {self.store.meta('unit')!r}, not {unit!r}")
            if self.store.meta("profile") != self.profile:
                raise ValueError("resume: the decision profile differs from the stored run's profile (fixed per run)")
            # and the governance configuration the run last applied: a change is made with configure(), which traces it
            # at the next snapshot, never by what the constructor is given (V2.3.226, T225-01; GB §4 rule 5)
            stored, given = self.store.meta("governance_applied"), canonical(self.governance) if self.governance else None
            if stored != given:
                if given is None:
                    raise ValueError(f"resume: the stored run is GOVERNED (configuration {stored['configuration_id']!r}); "
                                     f"resume with that configuration, then configure() to change or remove it")
                if stored is None:
                    raise ValueError("resume: the stored run is MODEL; resume without governance, then configure() to "
                                     "add it")
                raise ValueError(f"resume: the governance configuration differs from the one the stored run last "
                                 f"applied ({stored['configuration_id']!r}); resume with that configuration, then "
                                 f"configure() to change it")
            self.run_id = self.store.meta("run_id")
            if self.run_id is None:                              # a store written before V2.3.225
                self.run_id = uuid.uuid4().hex
                self.store.set_meta(run_id=self.run_id, run_id_assigned_at_cycle=last + 1)
            self.state = self.store.state(last)
        else:
            if last is not None:
                # a fresh run on a store that holds cycles is refused unless overwrite is explicit (V2.3.225, RD-224-03)
                held = f"store {getattr(self.store, 'path', '')!r} holds {last + 1} cycles of run {self.store.meta('run_id')}"
                if not overwrite:
                    raise ValueError(f"{held}: resume=True continues it, overwrite=True replaces it (logged in the "
                                     f"store), or use a new store")
                if self.store.has_admissions():
                    raise ValueError(f"{held} and an admission journal (GOVERNED); a journal is never overwritten: "
                                     f"use a new store")
                self.store.reset_run({"previous_run_id": self.store.meta("run_id"), "previous_cycles": last + 1,
                                      "previous_version": self.store.meta("version")})
            self.state = canonical(_initial_loop(initial_state))
            if self.store is not None:
                self.run_id = uuid.uuid4().hex
                self.store.set_meta(version=__version__, unit=unit, profile=self.profile, run_id=self.run_id,
                                    profile_kind="MODEL" if self.governance is None else "GOVERNED")
                self.store.put_state(-1, self.state)                 # the pre-state of cycle 0, for replay

    # ------------------------------------------------------------------ constructors
    @classmethod
    def from_scenario(cls, scenario, store=None, resume=False, governance=None, authority=None, provider=None,
                      overwrite=False):
        return cls(scenario["unit"], scenario["profile"], FixtureAdapter(scenario), FixtureEnvironment(scenario),
                   scenario["initial_state"], store=store, resume=resume, governance=governance, authority=authority,
                   provider=provider, overwrite=overwrite)

    def configure(self, config):
        """A governance configuration change. It takes effect at the next snapshot, never mid-cycle (GB §4 rule 5), and is
        traced as a configuration change with its direction. None returns the run to the MODEL profile.
        The constructor's prerequisites are checked at the call (V2.3.225, RD-224-05): a configuration that requires
        permission needs an effect provider (ValueError, nothing applied), and a GOVERNED configuration on a runtime
        without a store opens one in memory, as the constructor does, with the pre-state of the next cycle."""
        checked = G.check_config(config)
        if checked is not None:
            if checked["permission_required"] and self.provider is None:
                raise ValueError("a required permission needs an effect provider")
            if self.store is None:
                self.store = Store(":memory:")                   # the admission journal needs a store
                self.run_id = uuid.uuid4().hex
                self.store.set_meta(version=__version__, unit=self.unit, profile=self.profile, run_id=self.run_id,
                                    profile_kind="MODEL", store_opened_at_cycle=self.state["cycle"])
                self.store.put_state(self.state["cycle"] - 1, self.state)
        self._pending = ("SET", checked)

    def reconcile(self, admission_id, now=None):
        """Operator reconciliation of an INDETERMINATE admission (V2.2.217 semantics, with L-217-14). Never executes."""
        if self.governance is None: raise ValueError("reconciliation belongs to the GOVERNED profile")
        port = G.ProviderPort(self.provider, self.governance["provider"]["timeout_seconds"])
        return G.reconcile(self.store, admission_id, port, self.governance, self.state["t"] if now is None else now)

    def synchronize_state(self, state, sync_id, source_id, source_revision, observed_at, admission_ids, basis=None):
        """Stage a complete host-authoritative Layer 1 snapshot for the next GOVERNED cycle.

        basis=None or "EFFECT" is the ordinary effect-linked synchronization below, unchanged. basis="HOST_REOBSERVATION"
        (Build 2.3.271, CR-271-2) is a confirm-only host refresh of newly observed decision evidence for the next cycle:
        admission_ids is empty, every actual value and the key set equal the Runtime's, only the observation times
        (obs_t) move forward, and every required observation is fresh at the next cycle's time by the pack's own test.

        Reconciliation remains journal-only. The trusted host reads the post-effect state from its source of record and
        submits an absolute snapshot linked to already reconciled effect admissions. The staged snapshot is applied
        before the next decision and consumed atomically with that cycle's commit; the committed prior cycle is untouched.
        """
        if self.governance is None or not self.governance["permission_required"]:
            raise ValueError("host state synchronization requires GOVERNED permission-required execution")
        if self.store is None: raise ValueError("host state synchronization requires a durable runtime store")
        if self.store.checkpoint() is not None:
            raise sqlite3.IntegrityError("cannot synchronize state while a cycle recovery checkpoint is pending")
        if not isinstance(state, dict): raise ValueError("host state snapshot must be a complete object")
        try:
            import json as _json
            _json.dumps(state, allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise ValueError("host state snapshot must contain finite JSON values") from exc
        snapshot = canonical(state)
        if not set(self.state["S"]).issubset(snapshot):
            raise ValueError("host state snapshot is incomplete: it omits existing Layer 1 state fields")
        if not isinstance(sync_id, str) or not sync_id.strip(): raise ValueError("sync_id must be a nonempty string")
        if not isinstance(source_id, str) or not source_id.strip(): raise ValueError("source_id must be a nonempty string")
        if isinstance(source_revision, bool) or not isinstance(source_revision, int) or source_revision < 0:
            raise ValueError("source_revision must be a nonnegative integer")
        if not G._finite_time(observed_at): raise ValueError("observed_at must be finite")
        if basis is not None and basis not in ("EFFECT", "HOST_REOBSERVATION"):
            raise ValueError("sync basis must be EFFECT or HOST_REOBSERVATION")
        reobserve = basis == "HOST_REOBSERVATION"
        if reobserve:
            if not isinstance(admission_ids, (list, tuple)) or len(admission_ids) != 0:
                raise ValueError("re-observation requires admission_ids to be an empty list")
            admission_ids = []
            # replay first (CR-271-2 rule 2): an identical request already staged or applied returns its stored status and stops
            replay = self.store.state_sync(sync_id)
            if replay is not None and replay["request"] == canonical({"state":snapshot,"sync_id":sync_id,"source_id":source_id,
                    "source_revision":source_revision,"observed_at":observed_at,"admission_ids":[],"basis":"HOST_REOBSERVATION"}):
                return {"sync_id":sync_id,"status":"PENDING" if replay["status"] == "PENDING" else "ALREADY_APPLIED",
                        "target_cycle":replay["target_cycle"],"snapshot_sha256":replay["snapshot_sha256"],"layer1_changed":False}
        else:
            if not isinstance(admission_ids, (list, tuple)) or not admission_ids:
                raise ValueError("admission_ids must be a nonempty list")
            if any(not isinstance(a, str) or not a for a in admission_ids) or len(set(admission_ids)) != len(admission_ids):
                raise ValueError("admission_ids must contain unique nonempty strings")
            admission_ids = sorted(admission_ids)
        for aid in admission_ids:
            admission = self.store.admission(aid)
            if admission is None or admission["phase"] != "RECONCILED_EFFECT":
                raise ValueError(f"admission {aid!r} is not RECONCILED_EFFECT")
            if self.store.cycle_for_snapshot(admission["snapshot_id"]) is None:
                raise ValueError(f"admission {aid!r} is not linked to a committed cycle")
            rows = [r for r in self.store.reconciliations() if r["admission_id"] == aid]
            if not rows or rows[-1]["status"] != "RECONCILED_EFFECT" or rows[-1]["basis"] not in {"PROVIDER_SIGNED_RECEIPT_VERIFIED", "RECOVERY_SIGNED_RECEIPT_VERIFIED"}:
                raise ValueError(f"admission {aid!r} lacks a verified signed-effect reconciliation")
        last = self.store.last_index()
        if last is None: raise ValueError("host state synchronization requires a committed parent cycle")
        target_cycle = last + 1
        if self.state["cycle"] != target_cycle or self.store.state(last) != self.state:
            raise ValueError("runtime state differs from the latest committed state")
        if reobserve: self._check_reobservation(snapshot, self.state["S"], self.state["t"])
        base_state_sha256 = sha(self.state["S"])
        snapshot_sha256 = sha(snapshot)
        request = canonical({"state":snapshot,"sync_id":sync_id,"source_id":source_id,
                             "source_revision":source_revision,"observed_at":observed_at,
                             "admission_ids":admission_ids, **({"basis":"HOST_REOBSERVATION"} if reobserve else {})})
        record = {"sync_id":sync_id,"unit":self.unit,"run_id":self.run_id,"target_cycle":target_cycle,
                  "source_id":source_id,"source_revision":source_revision,"observed_at":observed_at,
                  "base_state_sha256":base_state_sha256,"snapshot_sha256":snapshot_sha256,
                  "snapshot":snapshot,"admission_ids":admission_ids,"request":request}
        saved = self.store.stage_state_sync(record)
        return {"sync_id":sync_id,"status":"PENDING" if saved["status"] == "PENDING" else "ALREADY_APPLIED",
                "target_cycle":saved["target_cycle"],"snapshot_sha256":saved["snapshot_sha256"],
                "layer1_changed":False}

    @staticmethod
    def _names(keys):
        keys = sorted(str(k)[:64] for k in keys)
        return ", ".join(keys[:20]) + (f" (+{len(keys) - 20} more)" if len(keys) > 20 else "")

    def _check_reobservation(self, snapshot, current, t_target):
        """CR-271-2 rules 4 to 8, confirm-only. Raises ValueError with a fixed reason; the Gate maps each reason to an existing code.
        Called at acceptance and again at apply time against the committed pre-state. Reads, never writes."""
        hook = getattr(self.adapter, "observation_freshness", None)
        if not callable(hook):
            raise ValueError("re-observation requires the adapter to report observation freshness")
        if set(snapshot) != set(current):
            raise ValueError("re-observation snapshot must keep the current state keys")
        differ = [k for k in current if k != "obs_t" and sha(snapshot[k]) != sha(current[k])]
        if differ:
            raise ValueError("re-observation refused: actual values differ: " + self._names(differ))
        new_t, old_t = snapshot.get("obs_t"), current.get("obs_t")
        if not isinstance(new_t, dict) or not isinstance(old_t, dict):
            raise ValueError("re-observation requires observation times (obs_t) as an object")
        if set(new_t) != set(old_t):
            raise ValueError("re-observation must keep the observation time keys")
        if any(not G._finite_time(v) for v in new_t.values()):
            raise ValueError("re-observation observation times must be finite numbers")
        if any(new_t[k] < old_t[k] for k in old_t) or not any(new_t[k] > old_t[k] for k in old_t):
            raise ValueError("re-observation refused: observation time regressed or did not advance")
        report = hook(t_target, {"S": snapshot, "t": t_target})
        try:
            from fractions import Fraction
            same = Fraction(report["limit"]) == Fraction(self.profile["staleness_limit"])
        except (TypeError, ValueError, KeyError, ZeroDivisionError):
            same = False
        if not same:
            raise ValueError("re-observation refused: staleness limits disagree")
        if report["stale"]:
            raise ValueError("re-observation refused: stale or missing required observations: " + self._names(report["stale"]))

    def _recorded_operation(self, operation_ref, operation, act):
        ref = operation_ref
        names = {"unit_id","principal","operation","idempotency_key","body_sha256","admitted_utc"}
        if (type(ref) is not dict or set(ref) != names or ref["unit_id"] != self.unit or
                ref["operation"] != operation or
                any(type(ref[k]) is not str or not ref[k] for k in ("principal","idempotency_key")) or
                type(ref["body_sha256"]) is not str or len(ref["body_sha256"]) != 64 or
                any(c not in "0123456789abcdef" for c in ref["body_sha256"]) or
                not G._finite_time(ref["admitted_utc"])):
            raise ValueError("INVALID_OPERATION_REF")
        unit, principal, key = ref["unit_id"], ref["principal"], ref["idempotency_key"]
        if self.store is None:
            outcome, _ = act()
            return {**outcome, "replayed": False}
        with self.store.transaction():
            known = self.store.get_operation(unit, principal, operation, key)
            if known is not None:
                if known["body_sha256"] != ref["body_sha256"]:
                    return {"status":"CONFLICT","replayed":False}
                return {**known["outcome"], "replayed":True}
            bucket = self.store.get_operation(unit, principal, operation, None, admitted_utc=ref["admitted_utc"])
            if bucket is None:
                return {"status":"OVERLOADED","replayed":False}
            outcome, decision_id = act()
            self.store.put_operation(ref, bucket, outcome, decision_id)
            return {**outcome, "replayed":False}

    def propose_deferred(self, operation_ref, action_type, arguments):
        def finite_json(value):
            if value is None or type(value) in (str, bool, int):
                return True
            if type(value) is float:
                return G._finite_time(value)
            if type(value) is list:
                return all(finite_json(item) for item in value)
            if type(value) is dict:
                return all(type(k) is str and k != "$frac" and finite_json(item)
                           for k,item in value.items())
            return False

        if type(action_type) is not str or not action_type or type(arguments) is not dict:
            raise ValueError("INVALID_INPUT")
        try:
            if not finite_json(arguments):
                raise ValueError("INVALID_INPUT")
        except RecursionError as error:
            raise ValueError("INVALID_INPUT") from error
        args = canonical(arguments)

        def record():
            proposal_id = uuid.uuid4().hex
            self.store.put_proposal({"proposal_id":proposal_id,"unit_id":self.unit,
                                     "principal":operation_ref["principal"],"action_type":action_type,
                                     "arguments":args,"arguments_sha256":sha(args),
                                     "admitted_utc":operation_ref["admitted_utc"]})
            return {"status":"OK","result":{"proposal_id":proposal_id,"state":"RECORDED"}}, None

        return self._recorded_operation(operation_ref, "PROPOSE", record)

    def sync_state_deferred(self, operation_ref, state, sync_id, source_id,
                            source_revision, observed_at, admission_ids, basis=None):
        def synchronize():
            try:
                result = self.synchronize_state(state, sync_id, source_id, source_revision,
                                                observed_at, admission_ids, **({"basis": basis} if basis is not None else {}))
            except (ValueError, sqlite3.IntegrityError) as error:
                kind = ("sqlite3.IntegrityError" if type(error) is sqlite3.IntegrityError else
                        "ValueError" if type(error) is ValueError else None)
                reason = str(error)
                literals = {
                    ('ValueError', 'host state synchronization requires GOVERNED permission-required execution'): 'STATE_CONFLICT',
                    ('ValueError', 'host state synchronization requires a durable runtime store'): 'STATE_CONFLICT',
                    ('sqlite3.IntegrityError', 'cannot synchronize state while a cycle recovery checkpoint is pending'): 'RECOVERY_PENDING',
                    ('ValueError', 'host state snapshot must be a complete object'): 'INVALID_INPUT',
                    ('ValueError', 'host state snapshot must contain finite JSON values'): 'INVALID_INPUT',
                    ('ValueError', 'host state snapshot is incomplete: it omits existing Layer 1 state fields'): 'INVALID_INPUT',
                    ('ValueError', 'sync_id must be a nonempty string'): 'INVALID_INPUT',
                    ('ValueError', 'source_id must be a nonempty string'): 'INVALID_INPUT',
                    ('ValueError', 'source_revision must be a nonnegative integer'): 'INVALID_INPUT',
                    ('ValueError', 'observed_at must be finite'): 'INVALID_INPUT',
                    ('ValueError', 'admission_ids must be a nonempty list'): 'INVALID_INPUT',
                    ('ValueError', 'admission_ids must contain unique nonempty strings'): 'INVALID_INPUT',
                    ('ValueError', 'host state synchronization requires a committed parent cycle'): 'STATE_CONFLICT',
                    ('ValueError', 'runtime state differs from the latest committed state'): 'STATE_CONFLICT',
                    ('ValueError', 'synchronization id was already used for a different host state snapshot'): 'CONFLICT',
                    ('ValueError', 'a host state synchronization is already pending'): 'STATE_CONFLICT',
                    ('ValueError', 'host source revision must increase monotonically'): 'STATE_STALE',
                    # CR-271-2 (Build 2.3.271): the host re-observation basis, existing wire codes only
                    ('ValueError', 'sync basis must be EFFECT or HOST_REOBSERVATION'): 'INVALID_INPUT',
                    ('ValueError', 're-observation requires admission_ids to be an empty list'): 'INVALID_INPUT',
                    ('ValueError', 're-observation requires the adapter to report observation freshness'): 'STATE_CONFLICT',
                    ('ValueError', 're-observation snapshot must keep the current state keys'): 'INVALID_INPUT',
                    ('ValueError', 're-observation requires observation times (obs_t) as an object'): 'INVALID_INPUT',
                    ('ValueError', 're-observation must keep the observation time keys'): 'INVALID_INPUT',
                    ('ValueError', 're-observation observation times must be finite numbers'): 'INVALID_INPUT',
                    ('ValueError', 're-observation refused: observation time regressed or did not advance'): 'STATE_CONFLICT',
                    ('ValueError', 're-observation refused: staleness limits disagree'): 'STATE_CONFLICT',
                }
                code = literals.get((kind, reason))
                if code is None and kind == "ValueError":
                    for prefix in ("re-observation refused: actual values differ: ",
                                   "re-observation refused: stale or missing required observations: "):
                        tail = reason[len(prefix):]
                        if reason.startswith(prefix) and 0 < len(tail) <= 4000 and "\n" not in tail and "\r" not in tail:
                            code = "STATE_CONFLICT"
                if code is None and kind == "ValueError" and isinstance(admission_ids, (list, tuple)):
                    templates = (
                        ('admission {aid!r} is not RECONCILED_EFFECT', 'STATE_CONFLICT'),
                        ('admission {aid!r} is not linked to a committed cycle', 'STATE_CONFLICT'),
                        ('admission {aid!r} lacks a verified signed-effect reconciliation', 'STATE_CONFLICT'),
                    )
                    for aid in admission_ids:
                        for template, wire in templates:
                            if type(aid) is str and template.format(aid=aid) == reason:
                                code = wire
                                break
                if code is None:
                    raise
                return {"status":"REFUSED","refusal":{"type":kind,"message":reason,"code":code}}, None
            return {"status":"OK","result":result}, None

        return self._recorded_operation(operation_ref, "STATE-SYNC", synchronize)

    @classmethod
    def open(cls, path, learn=default_learn, remember=default_remember):
        """A runtime over an existing store, for replay and audit. Pass the learning and memory functions the run used."""
        rt = cls.__new__(cls)
        rt.learn, rt.remember = learn, remember
        rt.store = Store(path)
        rt.unit, rt.profile, rt.run_id = rt.store.meta("unit"), rt.store.meta("profile"), rt.store.meta("run_id")
        rt.adapter = rt.env = rt.authority = rt.provider = None
        rt.governance, rt._pending, rt._applied = None, None, None
        last = rt.store.last_index()
        rt.state = rt.store.state(last) if last is not None else None
        rt.results = []
        return rt

    @classmethod
    def open_recovery(cls, path, governance, provider, adapter=None, learn=default_learn, remember=default_remember):
        """Open an interrupted build-235 cycle for receipt-only recovery, never effect dispatch.
        Requires the original configuration and pure trailing callbacks. Normal resume is unchanged.
        """
        from .recovery import RecoverySession
        return RecoverySession(path, governance, provider, adapter, learn, remember)

    # ------------------------------------------------------------------ one cycle
    def run_cycle(self):
        """One canonical cycle. The loop state is committed only when the cycle completes; an exception (an adapter gap, a
        runtime defect, a specification finding, a failed store write) leaves x_i(t), the applied configuration and any
        pending configuration change as they were (V2.3.225, RD-224-04)."""
        if self.store is not None and self.store.checkpoint() is not None:
            raise sqlite3.IntegrityError("admission_id belongs to an unfinished cycle; use explicit recovery")
        context, log, adapter, pending, binding = self._prepare_cycle()
        cfg, env = context["cfg"], context["env"]
        replay_recovery = getattr(self, "_replay_recovery", None)
        if replay_recovery is not None:
            # Replay reconstructs the journal precondition in a scratch store, then consumes the
            # recorded provider lookup. It never dispatches an external effect.
            for admission in (binding.admissions.values() if binding is not None else []):
                match = [e for e in env["realized"] if e.get("policy") == admission["policy"] and
                         (e.get("episode") == admission["episode"] if "episode" in e else True)]
                if len(match) == 1:
                    self.store.enter(admission["admission_id"], match[0], G.effect_digest(match[0]))
            return self._finish_cycle(context, log, adapter, pending=pending, recovery=replay_recovery)
        if binding is not None and cfg["permission_required"] and not isinstance(self.provider, RecordedProvider):
            context["elapsed"] = self.adapter.dt() if hasattr(self.adapter, "dt") else 1
            self.store.put_checkpoint({"context": context, "entries": log.entries, "blobs": log.blobs})
        return self._finish_cycle(context, log, adapter, pending=pending)

    def _prepare_cycle(self, *, authority_utc=None, proposal=None):
        X, P = copy.deepcopy(self.state), self.profile
        idx, t = X["cycle"], X["t"]
        # A host snapshot is a supplemental, absolute Layer 1 pre-state for this
        # cycle. The committed previous state row remains untouched until commit.
        state_sync = getattr(self, "_replay_state_sync", None)
        replaying_sync = state_sync is not None
        if self.store is not None and not replaying_sync:
            state_sync = self.store.pending_state_sync(idx)
            if state_sync is not None:
                if state_sync["unit"] != self.unit or state_sync["run_id"] != self.run_id:
                    raise ValueError("pending host state synchronization is bound to another runtime")
                if state_sync["base_state_sha256"] != sha(X["S"]):
                    raise ValueError("pending host state synchronization base state is stale")
        if state_sync is not None:
            if state_sync["target_cycle"] != idx or state_sync["base_state_sha256"] != sha(X["S"]):
                raise ValueError("host state synchronization does not bind to this cycle's committed pre-state")
            reobs = (state_sync.get("request") or {}).get("basis") == "HOST_REOBSERVATION"      # a replayed record carries no request: nothing to re-check there
            if reobs and not replaying_sync:
                self._check_reobservation(state_sync["snapshot"], X["S"], t)      # CR-271-2 rule 9: re-checked at apply time
            X["S"] = copy.deepcopy(state_sync["snapshot"])
        else:
            reobs = False
        pending = self._pending                                  # a configuration change applies at this snapshot (GB §4 rule 5)
        cfg = pending[1] if pending is not None else self.governance
        for plug in (self.adapter, self.env):
            if hasattr(plug, "begin"): plug.begin(idx)
        sid = f"{self.unit}-t{t}"
        log = InvocationLog()
        if state_sync is not None:
            metadata = {k: state_sync[k] for k in ("sync_id", "unit", "run_id", "target_cycle", "source_id",
                         "source_revision", "observed_at", "base_state_sha256", "snapshot_sha256", "admission_ids")}
            # the invocation-log record keeps its Build 270 keys: an extra key here is rejected by the strict record reader at reconcile
            # (found in the first smoke run, 8 Dec 2026). The basis is recorded in the staged request (state_syncs.request) instead.
            log.record("EXTERNAL", "state_snapshot", "STATE_SOURCE", metadata, state_sync["snapshot"])
        adapter, envp = Recorder(self.adapter, log, "ADAPTER"), Recorder(self.env, log, "ENVIRONMENT")   # capability 3
        # IR-1 (build 2.3.266): an adapter that defines bind_proposal is told which proposal this cycle decides, before it
        # supplies evidence. The call is logged. An adapter without the method is not called and its log is unchanged.
        if proposal is None: proposal = getattr(self, "_replay_proposal", None)
        if proposal is not None and hasattr(self.adapter, "bind_proposal"):
            bound = {**proposal, "snapshot_id": sid, "unit_id": self.unit}
            store, unit = self.store, self.unit
            adapter.bind_proposal(bound, (lambda h: store.find_proposal(unit, h)) if store is not None else (lambda h: None))
        pre_act = copy.deepcopy(X["Act"])
        S_before = copy.deepcopy(X["S"])
        view = {"S": copy.deepcopy(X["S"]), "K": copy.deepcopy(X["K"]), "t": t}            # read-only snapshot view
        initiating = {"prior_triggers": copy.deepcopy(X["prior_triggers"]), "carried_state": list(X["carry"])}
        K_before = sha(X["K"])
        # step 1: fix the snapshot; issue the single rebuild token; in GOVERNED, B1 (GB §§3–4)
        X["token"] = True
        binding, gov, Peff, dec = None, None, P, None
        if cfg is None and self._applied is not None:
            # governance removed between cycles: this MODEL cycle traces the change (GB §4 rule 5; V2.3.226, T225-01)
            gov = {"configuration_id": None, "configuration": None, "previous_configuration": self._applied,
                   "configuration_change": G.config_change(self._applied, None)}
        if cfg is not None:
            binding = G.Binding(cfg, Recorder(self.authority, log, "AUTHORITY") if self.authority is not None else None,
                                self.unit, log, t, self.store, authority_utc=authority_utc)
            gov = {"configuration_id": cfg["configuration_id"], "configuration": cfg, "previous_configuration": self._applied,
                   "configuration_change": G.config_change(self._applied, cfg, initial=idx == 0)}
            b1 = binding.b1(P, 1)
            b1_rebuild = None
            if b1["route"] != "SNAPSHOT_VALID":
                # a required restriction cannot be verified: an integrity failure of the snapshot, routed through the token
                # (Master Architecture §6; runtime spec §4 step 1): B1 is verified once more from the snapshot
                X["token"] = False
                binding.authority.refresh_authority() if binding.authority is not None else None
                b1_rebuild = {"used": 1, "requested_by": "B1", "from": "B1", "subtype": "GOVERNANCE_CONFIGURATION", "result": None}
                b1 = binding.b1(P, 2)
                b1_rebuild["result"] = "REPAIRED" if b1["route"] == "SNAPSHOT_VALID" else "PERSISTED"
            gov["B1"] = b1
            if b1["route"] != "SNAPSHOT_VALID":
                dec = {"outcome": "NO_SELECTION_INVALID_INPUT", "subtype": "GOVERNANCE_CONFIGURATION", "failing_stage": "B1",
                       "rebuild": b1_rebuild, "selected": None, "outputs": {}, "evidence": {}, "policies": {}}
            else:
                Peff = G.effective_profile(P, b1, cfg)
                gov["labels"], gov["reported_as_agent_decision"] = b1["labels"], b1["reported_as_agent_decision"]
        # steps 2–3: perceive (adapter) and decide
        if dec is None:
            dec = Decision(sid, t, Peff, X, adapter, log, view, self.unit).run()
            if cfg is not None and gov["B1"].get("route") == "SNAPSHOT_VALID" and b1_rebuild is not None:
                if dec["rebuild"] is not None:               # the token was already used by B1: a second request
                    b1_rebuild = {**b1_rebuild, "second_request": {"stage": dec["rebuild"]["requested_by"],
                                                                   "subtype": dec["rebuild"]["subtype"]}}
                dec["rebuild"] = b1_rebuild
        outs = dec["outputs"]
        # step 4: realize through ε (B2 at entry and continuation in GOVERNED); B3 advisories
        eps = realize(dec, X, Peff, adapter, log, sid, t, view, binding)
        sflags = outs.get("SIGMA", {}).get("flags", [])
        if binding is not None and G.b3_point(dec["outcome"], sflags, outs.get("SIGMA", {}).get("type")):
            gov["B3"] = binding.b3(dec["outcome"], dec["selected"], sflags, outs.get("SIGMA", {}).get("type"))
        # step 5: attempt and environmental realization
        att = attempts(X, eps)
        env = envp.realize(t, att, view)
        for e in env["realized"]:                       # Expectation §4: provenance is declared, never assumed (R-9)
            if e.get("source") not in ("OWN", "OTHER", "TESTIMONY"):
                raise AdapterError(f"realized event {e.get('event')!r}: source must be OWN, OTHER or TESTIMONY")
        context = {name: value for name, value in zip(('X', 'P', 'Peff', 'dec', 'eps', 'att', 'env', 'cfg', 'gov', 'idx', 't', 'sid', 'pre_act', 'S_before', 'initiating', 'K_before'),
                   (X, P, Peff, dec, eps, att, env, cfg, gov, idx, t, sid, pre_act, S_before, initiating, K_before))}
        context.update(admissions=copy.deepcopy(binding.admissions) if binding is not None else None,
                       elapsed=None, pre_state=copy.deepcopy(self.state), run_id=self.run_id, unit=self.unit,
                       version=__version__, state_sync=copy.deepcopy(state_sync), replaying_sync=replaying_sync)
        return context, log, adapter, pending, binding

    def prepare_deferred(self, operation_ref, proposal_context, clock_sample):
        """Reserve the eligible admission and record the decision in one Store transaction."""
        def refuse(code, decision_id=None, *, outcome="DENIED"):
            body = {"code": code, "outcome": outcome}
            if decision_id is not None:
                body["decision_id"] = decision_id
            return {"status": "REFUSED", "refusal": body}, decision_id

        def decide():
            proposal = self.store.get_proposal(self.unit, proposal_context)
            if proposal is None or proposal["principal"] != operation_ref["principal"]:
                return refuse("REFERENCE_NOT_FOUND")
            if self.store.get_deferred_cycle(proposal_id=proposal_context) is not None:
                return refuse("CONFLICT")
            current = self.store.get_deferred_cycle(unit_id=self.unit)
            if current is not None:
                return refuse("UNIT_BUSY")
            if self.store.checkpoint() is not None:
                return refuse("RECOVERY_PENDING", outcome="INDETERMINATE")
            cfg = self._pending[1] if self._pending is not None else self.governance
            if cfg is None or not cfg["permission_required"] or not G._finite_time(clock_sample):
                raise ValueError("DEFERRED_CONTEXT_INVALID")

            bound_proposal = {k: proposal[k] for k in ("proposal_id", "principal", "action_type", "arguments", "arguments_sha256")}
            context, log, adapter, pending, binding = self._prepare_cycle(authority_utc=clock_sample, proposal=bound_proposal)
            admissions = list(binding.admissions.values())
            if any(not binding.admission_in_profile(admission) for admission in admissions):
                # B2's Store writes and in-memory invocation log are still inside this operation.
                raise ValueError("ADMISSION_ID_OUT_OF_PROFILE")
            decision_id = uuid.uuid4().hex
            result = context["dec"]
            matches = G._match_effect_admissions(context["env"]["realized"], admissions)
            record = {
                "decision_id": decision_id, "proposal_id": proposal_context, "unit_id": self.unit,
                "run_id": self.run_id, "principal": proposal["principal"], "snapshot_id": context["sid"],
                "cycle_index": context["idx"], "config_hash": sha(cfg), "selected_utc": clock_sample,
                "state": "DENIED", "authority_checks": binding.deferred_checks,
            }
            # Build 268A (F-M14): only the selected candidate's own effect is paired with an admission. When the framework selects
            # WAIT (or a candidate with no effect of its own among the realized events) nothing is released, so the admissions this
            # cycle holds (for example the CONTINUATION of an earlier open episode) are settled by the refusal below. They are not
            # paired, and they are not an ambiguity.
            effect_selected = any(e.get("policy") == result.get("selected") for e in context["env"]["realized"])
            if result["outcome"] == "SELECTED" and effect_selected and admissions and len(matches) != 1:
                raise ValueError("ADMISSION_PAIRING_AMBIGUOUS")
            if result["outcome"] != "SELECTED" or not effect_selected or len(matches) != 1:
                if result["outcome"] == "NO_SELECTION_ALL_UNRESOLVED":
                    code = "UNRESOLVED"
                elif result.get("failing_stage") == "B1" or result["outcome"] == "SELECTED":
                    code = "AUTHORITY_FAILURE"
                else:
                    code = "NO_SELECTION"
                for admission in admissions:
                    self.store.settle(admission["admission_id"], "RECONCILED_NO_EFFECT",
                                      "NATIVE_ENTRY_NEVER_RECORDED", clock_sample)
                self._finish_cycle(context, log, adapter, pending=pending, deferred_no_release=True)
                self.store.put_deferred_cycle({**record, "terminal_commit_index": context["idx"]})
                return refuse(code, decision_id)

            admission, effect = matches[0]
            context["elapsed"] = self.adapter.dt() if hasattr(self.adapter, "dt") else 1
            checkpoint = {"context": context, "entries": log.entries, "blobs": log.blobs,
                          "deferred": {"decision_id": decision_id, "proposal_id": proposal_context}}
            self.store.put_checkpoint(checkpoint)
            digest = G.effect_digest(effect)
            self.store.put_blobs({digest: dumps(effect)})
            record.update(state="SELECTED", admission_id=admission["admission_id"],
                          policy_id=admission["policy"], episode_id=admission["episode"],
                          point=admission["point"], admission_time=str(admission["t"]),
                          grant_record_id=admission["record_id"], grant_hash=sha(admission["grant"]),
                          effect_sha256=digest, effect_blob_hash=digest,
                          checkpoint_hash=sha(checkpoint),
                          state_deadline_utc=min(clock_sample + 30, admission["grant"]["valid_until"]))
            self.store.put_deferred_cycle(record)
            for ordinal, evidence in enumerate(binding.deferred_checks):
                record_hash, evidence_hash = sha(evidence["record"]), sha(evidence["evidence"])
                self.store.put_blobs({record_hash: dumps(evidence["record"]),
                                      evidence_hash: dumps(evidence["evidence"])})
                self.store.put_deferred_authority({
                    "decision_id": decision_id, "checkpoint_name": "DECIDE",
                    "record_id": evidence["record"]["record_id"], "evidence_ordinal": ordinal,
                    "record_hash": record_hash, "evidence_hash": evidence_hash,
                    "verified_at": clock_sample, "verdict": evidence["verdict"],
                    "evidence_revision": evidence.get("revision"),
                })
            return {"status":"OK", "result":{"decision_id":decision_id,"state":"SELECTED"}}, decision_id

        if self.store is None:
            return {"status":"REFUSED", "refusal":{"code":"INTERNAL_FAILURE","outcome":"DENIED"},
                    "reason":"DEFERRED_CONTEXT_INVALID", "replayed":False}
        previous = (self.state, self._applied, self.governance, self._pending, len(self.results))
        try:
            result = self._recorded_operation(operation_ref, "DECIDE", decide)
        except BaseException as error:
            self.state, self._applied, self.governance, self._pending, count = previous
            del self.results[count:]
            if type(error) is ValueError and str(error) in {
                    "ADMISSION_ID_OUT_OF_PROFILE", "DEFERRED_CONTEXT_INVALID", "ADMISSION_PAIRING_AMBIGUOUS"}:
                return {"status":"REFUSED", "refusal":{"code":"INTERNAL_FAILURE","outcome":"DENIED"},
                        "reason":str(error), "replayed":False}
            raise
        if result["status"] in {"CONFLICT","OVERLOADED"}:
            result["refusal"] = {"code": result["status"], "outcome": "DENIED"}
        return result

    def issue_deferred(self, operation_ref, decision_id, clock_sample):
        """Verify the persisted decision and its RESERVED admission before minting a permit."""
        def refuse(code, *, link=None, outcome="DENIED"):
            return {"status":"REFUSED", "refusal":{"code":code,"outcome":outcome}}, link

        def issue():
            decision = self.store.get_deferred_cycle(decision_id=decision_id)
            if (decision is None or decision["unit_id"] != self.unit
                    or decision["principal"] != operation_ref["principal"]):
                return refuse("REFERENCE_NOT_FOUND")
            if decision["state"] not in {"SELECTED","ISSUED"}:
                if decision["state"] in {"ENTERING", "RECEIPT_RECORDED", "FINALIZING_EFFECT",
                                         "FINALIZING_NO_EFFECT", "COMMITTED"}:
                    return self._deferred_used_permit_result(decision), decision_id
                return refuse("REFERENCE_NOT_FOUND")
            checkpoint = self.store.checkpoint()
            admission = self.store.admission(decision["admission_id"])
            cfg = self._pending[1] if self._pending is not None else self.governance
            if cfg is None or not G._finite_time(clock_sample):
                raise ValueError("DEFERRED_CONTEXT_INVALID")
            binding = G.Binding(cfg, None, self.unit, None, self.state["t"], None, authority_utc=clock_sample)
            if admission is not None and not binding.admission_id_in_profile(admission["admission_id"]):
                raise ValueError("ADMISSION_ID_OUT_OF_PROFILE")
            if (admission is None or admission["phase"] != "RESERVED" or checkpoint is None
                    or decision["run_id"] != self.run_id
                    or checkpoint.get("deferred", {}).get("decision_id") != decision_id
                    or checkpoint.get("deferred", {}).get("proposal_id") != decision["proposal_id"]
                    or sha(checkpoint) != decision["checkpoint_hash"]
                    or checkpoint["context"]["pre_state"] != self.state
                    or admission["unit"] != self.unit or admission["snapshot_id"] != decision["snapshot_id"]
                    or admission["episode"] != decision["episode_id"] or admission["policy"] != decision["policy_id"]
                    or admission["point"] != decision["point"] or admission["t"] != decision["admission_time"]
                    or admission["record_id"] != decision["grant_record_id"]
                    or sha(admission["grant"]) != decision["grant_hash"]
                    or not binding.admission_in_profile(admission)):
                raise ValueError("ADMISSION_BINDING_MISMATCH")
            if sha(cfg) != decision["config_hash"] or clock_sample < decision["selected_utc"]:
                return refuse("AUTHORITY_FAILURE", link=decision_id)
            if clock_sample >= decision["state_deadline_utc"]:
                return refuse("PERMIT_EXPIRED", link=decision_id)
            if decision["state"] == "ISSUED":
                return refuse("UNIT_BUSY", link=decision_id)
            try:
                effect = self.store.blob(decision["effect_blob_hash"])
            except (KeyError, RecordIntegrityError) as error:
                raise ValueError("ADMISSION_BINDING_MISMATCH") from error
            if G.effect_digest(effect) != decision["effect_sha256"]:
                raise ValueError("ADMISSION_BINDING_MISMATCH")

            try:
                evidence = G._verify_deferred_authority(self.authority, cfg, decision["authority_checks"], clock_sample)
            except Exception as error:
                raise ValueError("ISSUE_AUTHORITY_ADAPTER_FAILED") from error
            for ordinal, check in enumerate(evidence):
                record_hash, evidence_hash = sha(check["record"]), sha(check["evidence"])
                self.store.put_blobs({record_hash: dumps(check["record"]),
                                      evidence_hash: dumps(check["evidence"])})
                self.store.put_deferred_authority({
                    "decision_id": decision_id, "checkpoint_name": "ISSUE", "record_id": check["record"]["record_id"],
                    "evidence_ordinal": ordinal, "record_hash": record_hash, "evidence_hash": evidence_hash,
                    "verified_at": clock_sample, "verdict": check["verdict"],
                    "evidence_revision": check.get("revision"),
                })
            if not evidence or any(check["verdict"]["status"] != "VALID" for check in evidence):
                return refuse("AUTHORITY_FAILURE", link=decision_id)
            providers = cfg["provider"]["trusted_keys"]
            provider_id = cfg["provider"].get("provider_id")
            if provider_id is None and len(providers) == 1:
                provider_id = next(iter(providers))
            if provider_id not in providers:
                raise ValueError("DEFERRED_CONTEXT_INVALID")
            permit_id = uuid.uuid4().hex
            expiry = min(clock_sample + 30, admission["grant"]["valid_until"])
            self.store.put_deferred_permit({
                "permit_id": permit_id, "decision_id": decision_id, "admission_id": admission["admission_id"],
                "provider_id": provider_id, "grant_record_id": admission["record_id"],
                "issued_utc": clock_sample, "issue_deadline_utc": expiry,
            })
            self.store.put_deferred_cycle({**decision,"state":"ISSUED","state_deadline_utc":expiry,
                                           "permit_id":permit_id},previous="SELECTED")
            return {"status":"OK","result":{"state":"ISSUED","permit_id":permit_id,
                    "admission_id":admission["admission_id"],"effect_sha256":decision["effect_sha256"],
                    "grant":admission["grant"]}}, decision_id

        try:
            if self.store is None:
                raise ValueError("DEFERRED_CONTEXT_INVALID")
            result = self._recorded_operation(operation_ref, "ISSUE", issue)
        except ValueError as error:
            if type(error) is ValueError and str(error) == "ISSUE_AUTHORITY_ADAPTER_FAILED":
                return {"status":"REFUSED", "refusal":{"code":"AUTHORITY_FAILURE","outcome":"DENIED"},
                        "replayed":False}
            if type(error) is ValueError and str(error) in {
                    "ADMISSION_ID_OUT_OF_PROFILE","ADMISSION_BINDING_MISMATCH","DEFERRED_CONTEXT_INVALID"}:
                return {"status":"REFUSED", "refusal":{"code":"INTERNAL_FAILURE","outcome":"DENIED"},
                        "reason":str(error), "replayed":False}
            raise
        if result["status"] in {"CONFLICT","OVERLOADED"}:
            result["refusal"] = {"code": result["status"],
                                 "outcome": "INDETERMINATE" if result["status"]=="CONFLICT" else "DENIED"}
        return result

    def _deferred_used_permit_result(self, decision):
        """Classify a permit outside ISSUED without authorizing a release."""
        state = decision["state"]
        aid = decision.get("admission_id")
        admission = self.store.admission(aid) if aid is not None else None
        phase = admission["phase"] if admission is not None else None
        code, outcome = "OUTCOME_UNKNOWN", "INDETERMINATE"
        if state in {"RECEIPT_RECORDED", "FINALIZING_EFFECT"} or (
                state == "COMMITTED" and phase in {"OBSERVED", "RECONCILED_EFFECT"}):
            code, outcome = "PERMIT_USED", "EFFECT"
        elif state == "FINALIZING_NO_EFFECT" or (state == "COMMITTED" and phase == "RECONCILED_NO_EFFECT"):
            code, outcome = "PERMIT_USED", "NO_EFFECT"
        elif state != "ENTERING" and phase == "RESERVED":
            code, outcome = "INTERNAL_FAILURE", "DENIED"
        return {"status": "REFUSED", "refusal": {"code": code, "outcome": outcome}}

    def redeem_deferred(self, operation_ref, permit_id, provider_id, effect_sha256, clock_sample):
        """Commit one local permit consumption. Return a release only for its first commit."""
        class AbortRedeem(Exception):
            pass

        fence = None
        released = None

        def refuse(code, outcome="DENIED", **fields):
            return {"status": "REFUSED", "refusal": {"code": code, "outcome": outcome, **fields}}

        def redeem():
            nonlocal fence, released
            permit = self.store.get_deferred_permit(permit_id)
            if permit is None:
                return refuse("REFERENCE_NOT_FOUND"), None
            decision_id = permit["decision_id"]
            decision = self.store.get_deferred_cycle(decision_id=decision_id)
            if decision is not None and decision["unit_id"] != self.unit:
                return refuse("REFERENCE_NOT_FOUND"), None
            if provider_id != permit["provider_id"]:
                return refuse("FORBIDDEN"), decision_id
            if decision is not None and decision["state"] != "ISSUED":
                return self._deferred_used_permit_result(decision), decision_id

            cfg = self._pending[1] if self._pending is not None else self.governance
            try:
                checkpoint = self.store.checkpoint()
                admission = self.store.admission(permit["admission_id"])
                if cfg is None or not G._finite_time(clock_sample):
                    raise ValueError("DEFERRED_CONTEXT_INVALID")
                binding = G.Binding(cfg, None, self.unit, None, self.state["t"], None, authority_utc=clock_sample)
                if admission is not None and not binding.admission_id_in_profile(admission["admission_id"]):
                    raise ValueError("ADMISSION_ID_OUT_OF_PROFILE")
                if (decision is None or admission is None or admission["phase"] != "RESERVED"
                        or permit["consumed_utc"] is not None or checkpoint is None
                        or decision["permit_id"] != permit_id or decision["admission_id"] != permit["admission_id"]
                        or decision["state_deadline_utc"] != permit["issue_deadline_utc"]
                        or decision["run_id"] != self.run_id or sha(cfg) != decision["config_hash"]
                        or checkpoint.get("deferred", {}).get("decision_id") != decision_id
                        or checkpoint.get("deferred", {}).get("proposal_id") != decision["proposal_id"]
                        or sha(checkpoint) != decision["checkpoint_hash"]
                        or checkpoint["context"]["pre_state"] != self.state
                        or admission["unit"] != self.unit or admission["snapshot_id"] != decision["snapshot_id"]
                        or admission["episode"] != decision["episode_id"] or admission["policy"] != decision["policy_id"]
                        or admission["point"] != decision["point"] or admission["t"] != decision["admission_time"]
                        or admission["record_id"] != decision["grant_record_id"]
                        or admission["record_id"] != permit["grant_record_id"]
                        or sha(admission["grant"]) != decision["grant_hash"]
                        or not binding.admission_in_profile(admission)):
                    raise ValueError("ADMISSION_BINDING_MISMATCH")
                effect = self.store.blob(decision["effect_blob_hash"])
                if G.effect_digest(effect) != decision["effect_sha256"]:
                    raise ValueError("ADMISSION_BINDING_MISMATCH")
            except (ValueError, KeyError, TypeError, RecordIntegrityError) as error:
                result = refuse("INTERNAL_FAILURE")
                allowed = {"DEFERRED_CONTEXT_INVALID", "ADMISSION_ID_OUT_OF_PROFILE", "ADMISSION_BINDING_MISMATCH"}
                result["reason"] = str(error) if str(error) in allowed else "ADMISSION_BINDING_MISMATCH"
                return result, decision_id

            if effect_sha256 != decision["effect_sha256"]:
                return refuse("CONFLICT", non_entry_basis="PROVEN_NON_ENTRY"), decision_id
            if clock_sample < permit["issued_utc"]:
                return refuse("AUTHORITY_FAILURE"), decision_id
            if clock_sample >= decision["state_deadline_utc"]:
                return refuse("PERMIT_EXPIRED"), decision_id

            try:
                manager = self.authority.fence()
                manager.__enter__()
                fence = manager
                evidence = G._verify_deferred_authority(self.authority, cfg, decision["authority_checks"], clock_sample)
            except Exception as error:
                raise AbortRedeem(refuse("AUTHORITY_FAILURE")) from error

            revisions = [check["revision"] for check in evidence]
            for ordinal, check in enumerate(evidence):
                record_hash, evidence_hash = sha(check["record"]), sha(check["evidence"])
                self.store.put_blobs({record_hash: dumps(check["record"]), evidence_hash: dumps(check["evidence"])})
                self.store.put_deferred_authority({
                    "decision_id": decision_id, "checkpoint_name": "REDEEM", "record_id": check["record"]["record_id"],
                    "evidence_ordinal": ordinal, "record_hash": record_hash, "evidence_hash": evidence_hash,
                    "verified_at": clock_sample, "verdict": check["verdict"], "evidence_revision": check["revision"],
                })
            if not evidence or None in revisions or any(check["verdict"]["status"] != "VALID" for check in evidence):
                return refuse("AUTHORITY_FAILURE"), decision_id

            attempt = sha({name: operation_ref[name] for name in ("unit_id", "principal", "operation", "idempotency_key")})
            self.store.enter(admission["admission_id"], effect, effect_sha256)
            if not self.store.consume_deferred_permit(permit_id, clock_sample, attempt):
                raise AbortRedeem(refuse("OUTCOME_UNKNOWN", "INDETERMINATE"))
            self.store.put_deferred_cycle({**decision, "state": "ENTERING"}, previous="ISSUED")
            try:
                current = G._verify_deferred_authority(self.authority, cfg, decision["authority_checks"], clock_sample)
            except Exception as error:
                raise AbortRedeem(refuse("AUTHORITY_FAILURE")) from error
            if [check["revision"] for check in current] != revisions or any(
                    check["verdict"]["status"] != "VALID" for check in current):
                raise AbortRedeem(refuse("AUTHORITY_FAILURE"))
            released = {"status": "OK", "result": {"state": "RELEASED", "admission_id": admission["admission_id"],
                                                  "effect_sha256": effect_sha256},
                        "release_deadline_utc": decision["state_deadline_utc"], "replayed": False}
            return refuse("OUTCOME_UNKNOWN", "INDETERMINATE"), decision_id

        if self.store is None:
            return {**refuse("INTERNAL_FAILURE"), "reason": "DEFERRED_CONTEXT_INVALID", "replayed": False}
        try:
            result = self._recorded_operation(operation_ref, "REDEEM", redeem)
        except BaseException as error:
            if fence is not None:
                try:
                    fence.__exit__(type(error), error, error.__traceback__)
                except Exception:
                    if not isinstance(error, AbortRedeem):
                        raise error
            if isinstance(error, AbortRedeem):
                return {**error.args[0], "replayed": False}
            raise
        if fence is not None:
            try:
                fence.__exit__(None, None, None)
            except Exception:
                if released is not None:
                    return {**refuse("OUTCOME_UNKNOWN", "INDETERMINATE"), "replayed": False}
                return {**refuse("AUTHORITY_FAILURE"), "replayed": False}
        if released is not None:
            return released
        if result["status"] in {"CONFLICT", "OVERLOADED"}:
            result["refusal"] = {"code": result["status"],
                                 "outcome": "INDETERMINATE" if result["status"] == "CONFLICT" else "DENIED"}
        if result["replayed"] and result.get("refusal", {}).get("code") == "OUTCOME_UNKNOWN":
            permit = self.store.get_deferred_permit(permit_id)
            if permit is not None and permit["provider_id"] == provider_id:
                decision = self.store.get_deferred_cycle(decision_id=permit["decision_id"])
                if decision is not None and decision["unit_id"] == self.unit and decision["state"] != "ISSUED":
                    return {**self._deferred_used_permit_result(decision), "replayed": True}
        return result

    def record_deferred_receipt(self, operation_ref, admission_id, signed_receipt):
        """Record verified effect evidence without settling or releasing the admission."""
        def refuse(code, outcome="INDETERMINATE"):
            return {"status": "REFUSED", "refusal": {"code": code, "outcome": outcome}}

        def record():
            store = self.store
            if store is None:
                return refuse("INTERNAL_FAILURE", "DENIED"), None
            if not isinstance(signed_receipt, dict) or not isinstance(signed_receipt.get("admission_id"), str):
                return refuse("RECEIPT_INVALID"), None
            if signed_receipt["admission_id"] != admission_id:
                return refuse("ADMISSION_MISMATCH"), None

            admission = store.admission(admission_id)
            if admission is None or admission["unit"] != self.unit:
                return refuse("REFERENCE_NOT_FOUND", "DENIED"), None
            cycle = store.get_deferred_cycle(unit_id=self.unit)
            if cycle is not None and cycle.get("admission_id") != admission_id:
                cycle = None

            def verified(digest):
                return {"status": "OK", "result": {"state": "VERIFIED", "admission_id": admission_id,
                                                   "receipt_sha256": digest}}

            def advance():
                store.put_deferred_cycle({**cycle, "state": "RECEIPT_RECORDED"}, previous="ENTERING")

            def duplicate(stored):
                digest = sha(signed_receipt)
                if stored["receipt_hash"] != digest:
                    return refuse("CONFLICT")
                if cycle is not None and cycle["state"] == "ENTERING":
                    try:
                        advance()
                    except ValueError as error:
                        if str(error) != "DEFERRED_STATE_CHANGED":
                            raise
                        return refuse("INTERNAL_FAILURE")
                return verified(digest)

            if cycle is None:
                stored = store.get_deferred_receipt(admission_id)
                if stored is not None:
                    return duplicate(stored), stored["decision_id"]
                if admission["phase"] in {"OBSERVED", "RECONCILED_EFFECT", "RECONCILED_NO_EFFECT"}:
                    return refuse("CONFLICT"), None
                return refuse("REFERENCE_NOT_FOUND", "DENIED"), None

            decision_id = cycle["decision_id"]
            state = cycle["state"]
            if state == "SELECTED":
                return refuse("REFERENCE_NOT_FOUND", "DENIED"), decision_id

            permit = store.get_deferred_permit(cycle["permit_id"])
            if permit is None:
                return refuse("INTERNAL_FAILURE"), decision_id
            if signed_receipt.get("provider_id") != permit["provider_id"]:
                return refuse("FORBIDDEN", "DENIED"), decision_id

            cfg = self._pending[1] if self._pending is not None else self.governance
            try:
                valid = G.receipt_ok(signed_receipt, admission, cycle["effect_sha256"],
                                     cfg["provider"]["trusted_keys"])
            except Exception:
                valid = False
            if not valid:
                return refuse("RECEIPT_INVALID"), decision_id

            if state == "ISSUED":
                return refuse("CONFLICT"), decision_id
            if state == "FINALIZING_NO_EFFECT":
                return refuse("CONFLICT"), decision_id
            if state not in {"RECEIPT_RECORDED", "FINALIZING_EFFECT", "ENTERING"}:
                return refuse("INTERNAL_FAILURE"), decision_id

            stored = store.get_deferred_receipt(admission_id)
            if stored is not None:
                return duplicate(stored), decision_id
            if state != "ENTERING":
                return refuse("INTERNAL_FAILURE"), decision_id

            if (cycle["config_hash"] != sha(cfg) or admission["phase"] != "ENTERING"
                    or admission["effect_sha256"] != cycle["effect_sha256"]):
                return refuse("INTERNAL_FAILURE"), decision_id
            digest = sha(signed_receipt)
            try:
                # Keep the two writes together while allowing a stale-state refusal to be recorded.
                with store._write_scope():
                    store.put_deferred_receipt({"decision_id": decision_id, "admission_id": admission_id,
                                                "provider_id": permit["provider_id"],
                                                "effect_sha256": cycle["effect_sha256"], "receipt_hash": digest,
                                                "received_utc": operation_ref["admitted_utc"],
                                                "evidence_source": "PROVIDER_PRESENTED", "receipt": signed_receipt})
                    advance()
            except ValueError as error:
                if str(error) != "DEFERRED_STATE_CHANGED":
                    raise
                return refuse("INTERNAL_FAILURE"), decision_id
            return verified(digest), decision_id

        result = self._recorded_operation(operation_ref, "RECEIPT", record)
        if result["status"] in {"CONFLICT", "OVERLOADED"}:
            result["refusal"] = {"code": result["status"],
                                 "outcome": "INDETERMINATE" if result["status"] == "CONFLICT" else "DENIED"}
        return result

    def advance_deferred(self, operation_ref, decision_id, clock_sample):
        """RECONCILE for a deferred cycle (Checkpoint C4, rulings R-18 to R-42): settle the cycle from a verified receipt, from
        pre-entry retirement at its deadline, or from a signed provider absence statement after the expiry boundary, and
        finish the saved cycle in one transaction. It never calls provider.execute, never runs the authority, and a lookup
        (the only external call) runs before the transaction opens."""
        import json as _json
        import math
        import threading
        from fractions import Fraction
        from .recovery import RecoveryBlocked, _validate_deferred_checkpoint
        if self.store is None:                                       # R-32: before the reference, the pre-read and the helper
            return {"status": "REFUSED", "refusal": {"code": "INTERNAL_FAILURE", "outcome": "INDETERMINATE"},
                    "reason": "DEFERRED_CONTEXT_INVALID", "replayed": False}
        VERIFIED = {"PROVIDER_PRESENTED": "PROVIDER_SIGNED_RECEIPT_VERIFIED",
                    "RECONCILER_LOOKUP": "RECOVERY_SIGNED_RECEIPT_VERIFIED"}
        ABSENCE_KEYS = {"provider_id", "admission_id", "record_id", "effect_sha256", "status", "as_of_utc",
                        "late_start_excluded", "in_flight_accounted", "signature"}

        def refuse(code, outcome):
            return {"status": "REFUSED", "refusal": {"code": code, "outcome": outcome}}

        def ok(state, outcome, basis, admission_id, retry_after=None):
            result = {"outcome": outcome, "admission_id": admission_id, "state": state, "basis": basis}
            if retry_after is not None:
                result["retry_after"] = retry_after
            return {"status": "OK", "result": result}

        def unknown(basis, admission_id, retry_after=None):
            return ok("UNKNOWN", "INDETERMINATE", basis, admission_id, retry_after)

        def encodable(value):                                        # R-39: store-encodable
            try:
                str(value)
                dumps({"v": value})
                return True
            except (ValueError, OverflowError, ArithmeticError):
                return False

        def analyze(evidence):
            """Steps 2 to 11 on the durable state now. Returns (kind, payload, decision_id): DONE with the outcome, LOOKUP with
            the provider request, or APPLY with the plan the transaction carries out."""
            cfg = self._pending[1] if self._pending is not None else self.governance
            if cfg is None or not G._finite_time(clock_sample) or not encodable(clock_sample):        # step 2
                return "DONE", {**refuse("INTERNAL_FAILURE", "INDETERMINATE"), "reason": "DEFERRED_CONTEXT_INVALID"}, None
            cycle = self.store.get_deferred_cycle(decision_id=decision_id) if type(decision_id) is str else None  # step 3
            if cycle is None or cycle["unit_id"] != self.unit:
                return "DONE", refuse("REFERENCE_NOT_FOUND", "DENIED"), None
            did, aid = cycle["decision_id"], cycle.get("admission_id")
            if cycle["state"] == "DENIED":
                return "DONE", refuse("REFERENCE_NOT_FOUND", "DENIED"), did

            def fault():                                             # R-25: an integrity fault parks the unit, writes nothing
                return "DONE", unknown("EVIDENCE_UNVERIFIED", aid), did

            try:
                admission = self.store.admission(aid)
                rows = [r for r in self.store.reconciliations() if r["admission_id"] == aid]
                state = cycle["state"]
                if state == "COMMITTED":                             # step 4
                    if (admission is None or admission["phase"] not in ("RECONCILED_EFFECT", "RECONCILED_NO_EFFECT")
                            or len(rows) != 1):
                        return fault()
                    return "DONE", ok(admission["phase"], "EFFECT" if admission["phase"] == "RECONCILED_EFFECT"
                                      else "NO_EFFECT", "ALREADY_SETTLED", aid), did
                if sha(cfg) != cycle["config_hash"]:                 # step 5
                    return fault()
                if (admission is None or admission["unit"] != self.unit or admission["snapshot_id"] != cycle["snapshot_id"]
                        or admission["episode"] != cycle["episode_id"] or admission["policy"] != cycle["policy_id"]
                        or admission["point"] != cycle["point"] or admission["t"] != cycle["admission_time"]
                        or admission["record_id"] != cycle["grant_record_id"]
                        or sha(admission["grant"]) != cycle["grant_hash"]):                              # step 6
                    return fault()
                try:                                                 # R-35(a)
                    effect = self.store.blob(cycle["effect_blob_hash"])
                except (KeyError, RecordIntegrityError):
                    return fault()
                if cycle["effect_blob_hash"] != cycle["effect_sha256"] or G.effect_digest(effect) != cycle["effect_sha256"]:
                    return fault()
                permit = self.store.get_deferred_permit(cycle["permit_id"]) if cycle.get("permit_id") else None
                if permit is not None and (permit["decision_id"] != did or permit["admission_id"] != aid):
                    return fault()
                phase = admission["phase"]
                row = rows[0] if len(rows) == 1 else None
                if len(rows) > 1:
                    return fault()
                pre_entry = (phase == "RESERVED" or (phase == "RECONCILED_NO_EFFECT" and row is not None
                                                     and row["basis"] == "NATIVE_ENTRY_NEVER_RECORDED"))
                if pre_entry:                                        # R-35(b)
                    if admission["effect"] is not None or admission["effect_sha256"] is not None:
                        return fault()
                    if permit is not None and permit["consumed_utc"] is not None:
                        return fault()
                else:                                                # R-35(c)
                    if (admission["effect_sha256"] != cycle["effect_sha256"] or admission["effect"] is None
                            or G.effect_digest(admission["effect"]) != cycle["effect_sha256"]
                            or permit is None or permit["consumed_utc"] is None):
                        return fault()
                stored = self.store.get_deferred_receipt(aid)
                provider_id = permit["provider_id"] if permit is not None else None
                expected = {("SELECTED", "RESERVED"), ("ISSUED", "RESERVED"), ("ENTERING", "ENTERING"),
                            ("RECEIPT_RECORDED", "ENTERING"), ("FINALIZING_EFFECT", "RECONCILED_EFFECT"),
                            ("FINALIZING_NO_EFFECT", "RECONCILED_NO_EFFECT")}
                if (state, phase) not in expected:                   # R-20 table, last column
                    return fault()
                if (state == "SELECTED") != (permit is None) and state in ("SELECTED", "ISSUED"):
                    return fault()
                if state in ("FINALIZING_EFFECT", "FINALIZING_NO_EFFECT") and row is None:
                    return fault()
                if state in ("SELECTED", "ISSUED", "ENTERING") and row is not None:
                    return fault()

                def stored_receipt_ok(basis=None):
                    if (stored is None or stored.get("decision_id") != did or stored.get("admission_id") != aid
                            or stored.get("provider_id") != provider_id
                            or stored.get("effect_sha256") != cycle["effect_sha256"]
                            or stored.get("evidence_source") not in VERIFIED
                            or stored.get("receipt_hash") != sha(stored.get("receipt"))):
                        return False
                    if basis is not None and VERIFIED[stored["evidence_source"]] != basis:
                        return False
                    receipt = stored["receipt"]
                    return (isinstance(receipt, dict) and receipt.get("provider_id") == provider_id
                            and G.receipt_ok(receipt, admission, cycle["effect_sha256"], cfg["provider"]["trusted_keys"]))

                def checkpoint():                                    # R-25, only when a finish is going to happen
                    record = _validate_deferred_checkpoint(self.store, cfg, cycle)
                    if record["context"]["pre_state"] != self.state:
                        raise RecoveryBlocked("RUNTIME_STATE_MISMATCH")
                    return record

                if state in ("SELECTED", "ISSUED"):                  # retirement (R-20, R-21.3), time-dependent
                    verdict = times(cycle, permit, lambda: cycle["state_deadline_utc"], lambda c, b: c >= b)
                    if verdict[0] == "UNTRUSTED":
                        return "DONE", unknown("CLOCK_UNTRUSTED", aid), did
                    if verdict[0] == "BEFORE":
                        return "DONE", unknown("GRANT_STILL_REDEEMABLE", aid, verdict[1]), did
                    return "APPLY", {"kind": "RETIRE", "cfg": cfg, "cycle": cycle, "admission": admission,
                                     "record": checkpoint()}, did
                if state == "FINALIZING_NO_EFFECT":                  # R-36
                    if row["basis"] != "NATIVE_ENTRY_NEVER_RECORDED":
                        return fault()
                    return "APPLY", {"kind": "FINISH_NO_EFFECT", "cfg": cfg, "cycle": cycle, "admission": admission,
                                     "record": checkpoint(), "basis": row["basis"], "evidence_hash": None}, did
                if state == "FINALIZING_EFFECT":
                    if row["basis"] not in VERIFIED.values() or not stored_receipt_ok(row["basis"]):
                        return fault()
                    return "APPLY", {"kind": "FINISH_EFFECT", "cfg": cfg, "cycle": cycle, "admission": admission,
                                     "record": checkpoint(), "basis": row["basis"], "receipt": stored["receipt"],
                                     "evidence_hash": stored["receipt_hash"]}, did
                if state == "RECEIPT_RECORDED" or (state == "ENTERING" and stored is not None):
                    if not stored_receipt_ok():
                        return fault()
                    return "APPLY", {"kind": "EFFECT", "cfg": cfg, "cycle": cycle, "admission": admission,
                                     "record": checkpoint(), "stored": stored, "lookup": None,
                                     "basis": VERIFIED[stored["evidence_source"]]}, did
                # ENTERING without a stored receipt: the bounded lookup (R-22)
                if evidence is None:
                    return "LOOKUP", {k: admission[k] for k in ("admission_id", "episode", "policy", "record_id", "grant")}, did
                value = evidence[1] if evidence[0] == "VALUE" else None
                if not isinstance(value, dict):
                    return "DONE", unknown("LOOKUP_UNAVAILABLE", aid), did
                status = value.get("status")
                if status == "EFFECT":
                    try:
                        valid = (value.get("provider_id") == provider_id and encodable(value)
                                 and G.receipt_ok(value, admission, cycle["effect_sha256"], cfg["provider"]["trusted_keys"]))
                    except Exception:
                        valid = False
                    if not valid:
                        return fault()
                    lookup = {"decision_id": did, "admission_id": aid, "provider_id": provider_id,
                              "effect_sha256": cycle["effect_sha256"], "receipt_hash": sha(value),
                              "received_utc": clock_sample, "evidence_source": "RECONCILER_LOOKUP", "receipt": value}
                    return "APPLY", {"kind": "EFFECT", "cfg": cfg, "cycle": cycle, "admission": admission,
                                     "record": checkpoint(), "stored": lookup, "lookup": lookup,
                                     "basis": VERIFIED["RECONCILER_LOOKUP"]}, did
                if status != "ABSENT":
                    return fault()

                def margin_boundary():                               # R-21.4, K-8: evaluated exactly as written
                    return admission["grant"]["valid_until"] + max(cfg["provider"]["expiry_margin"], 1.0)

                verdict = times(cycle, permit, margin_boundary, lambda c, b: c > b)
                if verdict[0] == "UNTRUSTED":
                    return "DONE", unknown("CLOCK_UNTRUSTED", aid), did
                if verdict[0] == "BEFORE":
                    return "DONE", unknown("GRANT_STILL_REDEEMABLE", aid, verdict[1]), did
                boundary = verdict[1]
                as_of = value.get("as_of_utc")
                try:
                    signed = (set(value) == ABSENCE_KEYS and value["provider_id"] == provider_id
                              and G.signature_ok(value, cfg["provider"]["trusted_keys"].get(value["provider_id"]))
                              and value["admission_id"] == aid and value["record_id"] == admission["record_id"]
                              and value["effect_sha256"] == cycle["effect_sha256"]
                              and value["late_start_excluded"] is True and value["in_flight_accounted"] is True
                              and G._finite_time(as_of) and as_of > boundary and as_of <= clock_sample
                              and encodable(value))
                except Exception:
                    signed = False
                if not signed:
                    return fault()
                return "APPLY", {"kind": "ABSENCE", "cfg": cfg, "cycle": cycle, "admission": admission,
                                 "record": checkpoint(), "statement": value}, did
            except (RecoveryBlocked, KeyError, TypeError, ValueError, RecordIntegrityError, AttributeError):
                return fault()

        def times(cycle, permit, boundary_of, reached):
            """R-21.2, R-37, R-39(c), K-7: the guard, the domain check, the boundary, the exact comparison, and only when the
            boundary is not reached the conversion of retry_after and its encoding check."""
            try:
                floor = [x for x in (cycle["selected_utc"], permit and permit["issued_utc"], permit and permit["consumed_utc"])
                         if x is not None]
                if clock_sample < 0 or (floor and clock_sample < max(floor)):
                    return ("UNTRUSTED",)
                boundary = boundary_of()
                if (type(boundary) is float and not math.isfinite(boundary)) or boundary < 0:
                    return ("UNTRUSTED",)
                if reached(clock_sample, boundary):
                    return ("REACHED", boundary)
                if isinstance(boundary, Fraction):
                    retry = float(boundary)
                    if retry < boundary:
                        retry = math.nextafter(retry, math.inf)
                else:
                    retry = boundary
                _json.dumps(retry, allow_nan=False)
                return ("BEFORE", retry)
            except (ArithmeticError, ValueError, TypeError):
                return ("UNTRUSTED",)

        def lookup_value(request, timeout):
            """One bounded, supervised lookup (R-22.2). A thread that never returns stays alive and blocks the next one."""
            prior = getattr(self, "_deferred_lookup", None)
            if prior is not None and prior.is_alive():
                return ("UNAVAILABLE",)
            box = {}

            def call():
                try:
                    box["value"] = self.provider.lookup(request)
                except BaseException as error:                       # the provider's failure is not evidence
                    box["error"] = error
            worker = threading.Thread(target=call, daemon=True)
            self._deferred_lookup = worker
            worker.start()
            worker.join(timeout)
            if worker.is_alive() or "error" in box:
                return ("UNAVAILABLE",)
            return ("VALUE", box.get("value"))

        def finish(plan, disposition, effect_receipt):
            record, cycle = plan["record"], plan["cycle"]
            context = copy.deepcopy(record["context"])
            if hasattr(self.adapter, "begin"):
                self.adapter.begin(context["idx"])
            log = InvocationLog()
            log.entries, log.blobs = copy.deepcopy(record["entries"]), copy.deepcopy(record["blobs"])
            pending = self._pending if self._pending is not None else None
            recovery = {"method": "DEFERRED_ADVANCE", "disposition": disposition, "now": clock_sample,
                        "effect_dispatch": False}
            if effect_receipt is not None:
                return self._finish_cycle(context, log, Recorder(self.adapter, log, "ADAPTER"), pending=pending,
                                          recovery=recovery, deferred_effect={cycle["admission_id"]: effect_receipt})
            return self._finish_cycle(context, log, Recorder(self.adapter, log, "ADAPTER"), pending=pending,
                                      recovery=recovery, deferred_no_release=True)

        def apply(plan):
            store, cycle, aid, kind = self.store, plan["cycle"], plan["cycle"]["admission_id"], plan["kind"]
            did, idx, current = cycle["decision_id"], plan["record"]["context"]["idx"], cycle
            admission_id = aid

            def move(new, previous):
                nonlocal current
                current = {**current, "state": new}
                store.put_deferred_cycle(current, previous=previous)

            if kind == "EFFECT":
                if plan["lookup"] is not None:
                    store.put_deferred_receipt(plan["lookup"])
                if current["state"] == "ENTERING":
                    move("RECEIPT_RECORDED", "ENTERING")
                store.settle(aid, "RECONCILED_EFFECT", plan["basis"], clock_sample)
                move("FINALIZING_EFFECT", "RECEIPT_RECORDED")
                kind = "FINISH_EFFECT"
                receipt, evidence_hash, basis = plan["stored"]["receipt"], plan["stored"]["receipt_hash"], plan["basis"]
            elif kind == "FINISH_EFFECT":
                receipt, evidence_hash, basis = plan["receipt"], plan["evidence_hash"], plan["basis"]
            elif kind in ("RETIRE", "ABSENCE"):
                basis = "NATIVE_ENTRY_NEVER_RECORDED" if kind == "RETIRE" else "GRANT_EXPIRED_WITHOUT_PROVIDER_RECORD"
                store.settle(aid, "RECONCILED_NO_EFFECT", basis, clock_sample)
                evidence_hash = None
                if kind == "ABSENCE":
                    evidence_hash = sha(plan["statement"])
                    store.put_blobs({evidence_hash: dumps(plan["statement"])})
                move("FINALIZING_NO_EFFECT", current["state"])
                kind, receipt = "FINISH_NO_EFFECT", None
            else:                                                    # FINISH_NO_EFFECT
                receipt, evidence_hash, basis = None, plan["evidence_hash"], plan["basis"]
            effect = kind == "FINISH_EFFECT"
            result = finish(plan, "EFFECT" if effect else "NO_EFFECT", receipt if effect else None)
            store.put_deferred_completion({"decision_id": did, "admission_id": admission_id,
                                           "disposition": "EFFECT" if effect else "NO_EFFECT", "settlement_basis": basis,
                                           "evidence_hash": evidence_hash, "continuation_hash": sha(result),
                                           "committed_cycle": idx})
            current = {**current, "state": "COMMITTED", "terminal_commit_index": idx}
            store.put_deferred_cycle(current, previous="FINALIZING_EFFECT" if effect else "FINALIZING_NO_EFFECT")
            return ok("RECONCILED_EFFECT" if effect else "RECONCILED_NO_EFFECT", "EFFECT" if effect else "NO_EFFECT",
                      basis, aid), did

        # R-31, R-22.5: a lookup happens only for a valid reference, an unknown key and an open bucket; the helper answers the rest
        evidence = None
        ref = operation_ref
        reference_ok = (type(ref) is dict and set(ref) == {"unit_id", "principal", "operation", "idempotency_key",
                                                           "body_sha256", "admitted_utc"}
                        and ref["unit_id"] == self.unit and ref["operation"] == "RECONCILE"
                        and all(type(ref[k]) is str and ref[k] for k in ("principal", "idempotency_key"))
                        and type(ref["body_sha256"]) is str and len(ref["body_sha256"]) == 64
                        and all(c in "0123456789abcdef" for c in ref["body_sha256"])
                        and G._finite_time(ref["admitted_utc"]))
        if reference_ok:
            known = self.store.get_operation(self.unit, ref["principal"], "RECONCILE", ref["idempotency_key"])
            bucket = None if known is not None else self.store.get_operation(
                self.unit, ref["principal"], "RECONCILE", None, admitted_utc=ref["admitted_utc"])
            if known is None and bucket is not None:
                try:
                    kind, payload, _ = analyze(None)
                except Exception:
                    kind = "DONE"
                if kind == "LOOKUP":
                    cfg = self._pending[1] if self._pending is not None else self.governance
                    evidence = lookup_value(payload, cfg["provider"]["timeout_seconds"])

        def act():
            kind, payload, did = analyze(evidence)
            if kind == "LOOKUP":                                     # the state changed to one that needs evidence we do not hold
                admission_id = payload["admission_id"]
                return unknown("LOOKUP_UNAVAILABLE", admission_id), did
            if kind == "DONE":
                return payload, did
            return apply(payload)

        previous = (self.state, self._applied, self.governance, self._pending, len(self.results))
        try:
            result = self._recorded_operation(operation_ref, "RECONCILE", act)
        except BaseException:
            self.state, self._applied, self.governance, self._pending, count = previous
            del self.results[count:]
            raise
        if result["status"] in {"CONFLICT", "OVERLOADED"}:
            result["refusal"] = {"code": result["status"],
                                 "outcome": "INDETERMINATE" if result["status"] == "CONFLICT" else "DENIED"}
        return result

    def _finish_cycle(self, context, log, adapter, pending=None, recovery=None, *, deferred_no_release=False, deferred_effect=None):
        X, P, Peff, dec, eps, att, env, cfg, gov, idx, t, sid, pre_act, S_before, initiating, K_before = (context[name] for name in ('X', 'P', 'Peff', 'dec', 'eps', 'att', 'env', 'cfg', 'gov', 'idx', 't', 'sid', 'pre_act', 'S_before', 'initiating', 'K_before'))
        outs = dec["outputs"]
        binding = SimpleNamespace(admissions=context["admissions"]) if context["admissions"] is not None else None
        realized, unknown = env["realized"], env["unknown"]
        if binding is not None and cfg["permission_required"]:
            # the effect gate: an episode's own external effect needs this cycle's admission and a verified receipt
            if deferred_no_release:
                realized, extra, gov["effects"] = G.gate(realized, binding, None, None, None, deferred_no_release=True)
            elif deferred_effect is not None:
                # C4: the cycle's receipt is stored and its admission settled; log the evidence in the legacy lookup shape
                realized, extra, gov["effects"] = G.gate(realized, binding, None, self.store, cfg["provider"]["trusted_keys"],
                                                         deferred_effect=deferred_effect)
                for record in gov["effects"]:
                    if record["status"] == "VERIFIED":
                        adm = next(a for a in binding.admissions.values() if a["admission_id"] == record["admission_id"])
                        log.record("EXTERNAL", "lookup", "PROVIDER",
                                   {"admission": {k: adm[k] for k in ("admission_id", "episode", "policy", "record_id", "grant")}},
                                   {"receipt": deferred_effect[record["admission_id"]]})
            elif recovery is None:
                port = self.provider if isinstance(self.provider, RecordedProvider) else G.ProviderPort(self.provider, cfg["provider"]["timeout_seconds"])
                realized, extra, gov["effects"] = G.gate(realized, binding, Recorder(port, log, "PROVIDER"), self.store, cfg["provider"]["trusted_keys"])
            else:
                from .recovery import recover_effects
                realized, extra, gov["effects"] = recover_effects(realized, binding.admissions, self.store, cfg, self.provider, log, recovery["now"])
            unknown = unknown + extra
            gov["admissions"] = sorted(a["admission_id"] for a in binding.admissions.values())
        elif binding is not None:
            gov["effects"] = []
        bundle = {"realized": realized, "projected_only": env["projected_only"], "unknown": unknown}
        # step 6: transition under Layer 1, from realized events only; then derive AVS
        tin = canonical({"state": X["S"], "bundle": bundle})
        tout = OPERATORS["L1_TRANSITION"](tin)
        log.record("TRANSITION", "L1_TRANSITION", "L1_TRANSITION", tin, tout)
        typed = None
        if any(e.get("rows") for e in bundle["realized"]):
            ein = canonical({"events": [{"event_id": e["event"], "rows": e["rows"]} for e in bundle["realized"] if e.get("rows")]})
            typed = OPERATORS["L1_EVENT"](ein)
            log.record("TRANSITION", "L1_EVENT", "L1_EVENT", ein, typed)
        X["S"] = tout["next_state"]
        X["AVS"] = adapter.derive_avs(copy.deepcopy(X["S"]))
        # step 7: execution persistence; NoNewSelection_t for a no-selection cycle
        persist(X, eps, t)
        carry = list(eps["entry"]["next_cycle_state"] + eps["entry"]["triggers"]) if eps["entry"] else []
        for c in eps["continuation"].values(): carry += c["next_cycle_state"] + c["triggers"]
        prior = self._prior_triggers(dec)
        record = None
        if dec["outcome"] != "SELECTED":
            r = eps["route"]
            record = {"type": "NoNewSelection_t", "outcome": dec["outcome"], "subtype": dec["subtype"], "t": t,
                      "elapsed": r["elapsed"], "episode_started": False,
                      "active_policies": {k: v["status"] for k, v in X["Act"].items()},
                      "triggers": sorted(set(carry)), "agent_declared_limit": P["staleness_limit"],
                      "effective_staleness_limit": 0 if r["bound"] is None else r["bound"]}
        # step 8: learn and remember
        obs = [classify(e) for e in bundle["realized"]]
        X["K"] = self.learn(X["K"], obs)
        X["M"] = self.remember(X["M"], {"t": t, "snapshot_id": sid, "outcome": dec["outcome"], "selected": dec["selected"],
                                        "attempts": att or "ABSENT", "observations": obs})
        if dec["outcome"] != "NO_SELECTION_INVALID_INPUT":
            X["last_valid_t"] = t
            if "R" in outs:
                X["rpers"] = {"prior_regime": outs["R"]["regime"], "prior_h_G_ub": outs["R"]["h_G_ub"],
                              "scope": dec["evidence"]["R"]["scope"], "holding": outs["R"]["holding"]}   # RD-229-01
        violations = self._validate(dec, eps, bundle, tout, record)
        if cfg is not None: violations += self._validate_governed(gov, P, Peff, dec, eps, log)
        # step 10: trace (assembled before the orchestration check, which reads it)
        result = {
            "version": __version__, "cycle": idx, "t": t, "snapshot_id": sid,
            "profile": "MODEL" if cfg is None else "GOVERNED", "governance": gov,
            "outcome": dec["outcome"], "subtype": dec["subtype"], "failing_stage": dec.get("failing_stage"),
            "selected": dec["selected"],
            "regime": outs["R"]["regime"] if "R" in outs else None, "h_G_ub": outs["R"]["h_G_ub"] if "R" in outs else None,
            "classes": {c: a["class"] for c, a in outs["ADEQUACY"].items() if isinstance(a, dict) and "class" in a}
                       if "ADEQUACY" in outs else {},
            "rebuild": dec["rebuild"], "route": eps["route"], "entry": eps["entry"], "continuation": eps["continuation"],
            "completion": eps["completion"], "ended": eps["ended"], "attempts": att,
            "bundle": {"realized": [e["event"] for e in bundle["realized"]], "excluded": tout["excluded"],
                       "typed_uncertain": tout["typed_uncertain"]}, "typed_effects": typed,
            "S_before": S_before, "S": copy.deepcopy(X["S"]), "record": record, "validation": violations,
            "initiating": initiating, "perception": {"evidence": sha(dec["evidence"])},
            "decision": self._summary(outs), "learning": {"observations": obs, "K_before": K_before, "K_after": sha(X["K"]),
                                                       "M_entries": len(X["M"])},
            "invocations": log.entries,
            "decision_hash": sha([e["output"] for e in log.entries if e["phase"] == "DECIDE"] + [dec["outcome"]]),
        }
        if recovery is not None: result["recovery"] = recovery
        result = canonical(result)
        # step 9: validate. Structural invariants and the orchestration contract; a violation is a runtime defect, traced
        # (Store.defects) and never committed as a continuation baseline (T218-06)
        violations += check_orchestration(result, pre_act)
        if violations:
            result["validation"] = violations
            if self.store is not None: self.store.put_defect(idx, result, log.blobs)
            raise RuntimeDefect(f"cycle {idx}: structural invariant violation {violations}", violations, result)
        # step 11: advance time
        X["prior_triggers"], X["carry"] = prior, sorted(set(carry))
        X["t"] = t + (context["elapsed"] if context["elapsed"] is not None else (self.adapter.dt() if hasattr(self.adapter, "dt") else 1))
        X["cycle"] = idx + 1
        X.pop("token", None)
        state, applied = canonical(X), (canonical(cfg) if cfg is not None else None)
        state_sync = context.get("state_sync")
        sync_id = state_sync["sync_id"] if state_sync is not None and not context.get("replaying_sync") else None
        if self.store is not None:                               # one transaction; the object changes only after it (RD-224-04)
            self.store.commit_cycle(idx, result, state, log.blobs, run_id=getattr(self, "run_id", None),
                                    meta={"governance_applied": applied, "profile_kind": result["profile"]},
                                    state_sync_id=sync_id)
        self.state, self._applied, self.governance = state, applied, cfg
        if self._pending is pending: self._pending = None
        self.results.append(result)
        return result

    def run(self, n=None):
        if n is None:
            n = len(self.adapter.cycles) - self.state["cycle"] if hasattr(self.adapter, "cycles") else 1
        return [self.run_cycle() for _ in range(n)]

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _prior_triggers(dec):
        """Triggers this cycle records for Π in the next snapshot (spec §4 step 11; Π §7.3), in Π's typed vocabulary."""
        out, o = [], dec["outputs"]
        if dec["outcome"] == "NO_SELECTION_INVALID_INPUT": return out
        for src in ("PI_COMPLETENESS", "SIGMA"):
            for tr in o.get(src, {}).get("triggers", []):
                if tr.startswith("INFO_SEEKING:"):
                    out.append({"type": "INFO_SEEKING", "target": tr.split(":", 1)[1], "source": src})
        s = o.get("SIGMA", {})
        if s.get("outcome") == "SELECTED":
            if "FALLBACK" in s.get("flags", []): out.append({"type": "PRIOR_FALLBACK_SELECTION", "target": None, "source": "SIGMA"})
            if s.get("adequacy_claim") is False: out.append({"type": "PRIOR_ALL_INADEQUATE", "target": None, "source": "SIGMA"})
        return out

    @staticmethod
    def _summary(o):
        """The decision summary fields of spec §7 (full records are in the invocation log)."""
        d = {}
        if "G" in o: d["G"] = {"members": o["G"]["members"], "eligible": o["G"]["eligible"]}
        if "R" in o: d["R"] = {"regime": o["R"]["regime"], "basis": o["R"]["basis"]}
        if "PI" in o: d["PI"] = {"candidates": [[c["id"], c["family"]] for c in o["PI"]["candidates"]]}
        if "PI_COMPLETENESS" in o: d["PI_COMPLETENESS"] = {k: o["PI_COMPLETENESS"].get(k) for k in ("outcome", "route", "flags")}
        if "CONSTRAINTS" in o: d["CONSTRAINTS"] = {"valid": o["CONSTRAINTS"]["valid"], "removed": o["CONSTRAINTS"]["removed"]}
        if "FRAMING" in o: d["FRAMING"] = {"disposition": o["FRAMING"].get("disposition"), "route": o["FRAMING"].get("route")}
        if "ADEQUACY" in o:
            d["ADEQUACY"] = {c: {k: a.get(k) for k in ("class", "flags", "accepted")} for c, a in o["ADEQUACY"].items()
                             if isinstance(a, dict) and "class" in a}
        if "SIGMA" in o:
            d["SIGMA"] = {k: o["SIGMA"][k] for k in ("outcome", "selected", "basis", "deciding", "basis_per_stage", "relaxation", "eligibility_basis", "flags",
                                                     "lineage_flags", "qualification_flags", "excluded_unresolved")
                          if k in o["SIGMA"]}
        return d

    @staticmethod
    def _validate_governed(gov, P, Peff, dec, eps, log):
        """Step 9, GOVERNED: the anti-laundering invariants (GB §8) as far as a cycle can show them."""
        v = []
        b2s = [log.blobs[e["output"]] for e in log.entries if e["phase"] == "GOVERN" and e["stage"] == "B2"]
        import json as _j
        for out in (_j.loads(b) for b in b2s):
            if out["result"] == "PASS" and out.get("permission_required", True) is not False and out.get("verification") != "VALID":
                v.append("GB8: a B2 PASS without a VALID authority record")
        if eps["entry"] is not None and eps["entry"]["result"] == "NOT_EXECUTED/GOVERNANCE_BLOCKED" and eps["entered"]:
            v.append("GB8: an episode instantiated after a BLOCK")
        if len([e for e in log.entries if e.get("check") == "ENTRY"]) > 1:
            v.append("GB8: more than one entry check (a substitute execution)")
        if Peff is not P:
            dk = {f"{e['domain']}:{e['class']}": e["value"] for e in P["risk_tolerance"]}
            ek = {f"{e['domain']}:{e['class']}": e["value"] for e in Peff["risk_tolerance"]}
            if set(ek) - set(dk): v.append("GB4 rule 1: a restriction added a risk-tolerance entry")
            fp = lambda p: [list(x) for x in ((p or {}).get("pairs") or [])]
            if any(x not in fp(P["fallback_priority_profile"]) for x in fp(Peff["fallback_priority_profile"])):
                v.append("GB4 rule 1: a restriction added a precedence")
        b3 = gov.get("B3")
        if b3 is not None and (b3["selected_after"] != dec["selected"] or b3["executed_by_binding"] or b3["licenses_execution"]):
            v.append("GB8: an advisory changed the selection or licensed execution")
        for e in gov.get("effects", []):
            if e["status"] == "VERIFIED" and not e.get("admission_id"):
                v.append("GB5: an effect realized without an admission")
        return v

    @staticmethod
    def _validate(dec, eps, bundle, tout, record):
        """Step 9: structural invariants. A violation is a runtime defect, traced, never repaired."""
        v = []
        if dec["outcome"] not in OUTCOMES: v.append(f"OUTCOME_UNTYPED:{dec['outcome']}")
        if (record is None) != (dec["outcome"] == "SELECTED"): v.append("NO_NEW_SELECTION_RECORD_MISMATCH")
        if eps["entry"] is not None and eps["entry"].get("result") is None: v.append("ENTRY_WITHOUT_RESULT")
        for k, c in eps["continuation"].items():
            if c.get("action") is None or c.get("cause") is None: v.append(f"CONTINUATION_WITHOUT_RESULT:{k}")
        for k, c in eps["completion"].items():
            if c.get("episode_ended") is False and "result" in c: v.append(f"HELD_EPISODE_HAS_RESULT:{k}")
            if c.get("episode_ended") and c.get("result") is None: v.append(f"ENDED_EPISODE_WITHOUT_RESULT:{k}")
        realized = {e["event"] for e in bundle["realized"]}
        if realized & set(tout["excluded"]): v.append("PROJECTED_EVENT_APPLIED")
        if dec["outcome"] != "SELECTED" and eps["entered"]: v.append("EPISODE_STARTED_WITHOUT_SELECTION")
        return v

    # ------------------------------------------------------------------ replay (spec §§6–7)
    def replay(self, index):
        """Replay a stored cycle. Four checks, reported separately:
        - orchestration: the logged sequence meets the cycle contract (call points, order, rebuild boundaries, ε checks owed,
          one transition);
        - reexecution (capability 1): the whole cycle re-run on the stored pre-state, over the recorded external inputs,
          reproduces the complete invocation log and the cycle result;
        - operators (with decision and execution parts): each logged operator invocation re-executed from its logged input
          reproduces its logged output;
        - transition (capability 2): the logged bundle re-applied to the logged pre-state reproduces the post-state.
        External inputs (capability 3) are audited from the record, never recomputed."""
        if self.store is None:
            raise ValueError("replay reads the logged records: construct the Runtime with store=path (or ':memory:')")
        res, blob = self.store.cycle(index), self.store.blob
        pre = self.store.state(index - 1)
        state_events = [e for e in res["invocations"] if e["phase"] == "EXTERNAL" and e["stage"] == "state_snapshot"]
        replay_sync = None
        effective_pre = copy.deepcopy(pre)
        if state_events:
            if len(state_events) != 1:
                rep_sync_error = "cycle must contain exactly one supplemental host state snapshot"
            else:
                event = state_events[0]
                metadata = blob(event["input"])
                snapshot = blob(event["output"])
                if sha(snapshot) != metadata.get("snapshot_sha256"):
                    rep_sync_error = "host state snapshot hash differs from synchronization metadata"
                elif metadata.get("target_cycle") != index or metadata.get("base_state_sha256") != sha(pre["S"]):
                    rep_sync_error = "host state snapshot metadata does not bind to the stored pre-state"
                else:
                    durable = self.store.state_sync(metadata.get("sync_id"))
                    if (durable is None or durable["status"] != "APPLIED" or durable["applied_cycle"] != index or
                            durable["snapshot"] != snapshot or durable["source_id"] != metadata.get("source_id") or
                            durable["source_revision"] != metadata.get("source_revision") or
                            durable["admission_ids"] != metadata.get("admission_ids")):
                        rep_sync_error = "durable host synchronization record does not match the cycle evidence"
                    else:
                        effective_pre["S"] = copy.deepcopy(snapshot)
                        replay_sync = {**metadata, "snapshot": snapshot}
        rep = {"integrity": self._integrity(res, index), "orchestration": {"match": True, "problems": []}, "reexecution": {"match": True, "differences": []},
               "operators": {"match": True, "mismatches": []}, "decision": {"match": True, "stages": 0, "mismatches": []},
               "execution": {"match": True, "checks": 0, "mismatches": []}, "transition": {"match": True, "mismatches": []}}
        probs = check_orchestration(res, pre["Act"])
        if state_events and 'rep_sync_error' in locals(): probs.append("STATE_SYNC:" + rep_sync_error)
        if not state_events and res.get("S_before") != pre["S"]: probs.append("STATE_SYNC:unlogged effective pre-state")
        if probs: rep["orchestration"] = {"match": False, "problems": probs}
        # capability 1: re-run the cycle
        try:
            rt = Runtime.__new__(Runtime)
            rt.unit, rt.profile, rt.store, rt.results, rt.run_id = self.unit, self.profile, None, [], None
            rt.learn, rt.remember = getattr(self, "learn", default_learn), getattr(self, "remember", default_remember)
            rt.adapter, rt.env = RecordedAdapter(res["invocations"], blob), RecordedEnvironment(res["invocations"], blob)
            g = res.get("governance")
            rt.governance, rt._pending = (g["configuration"] if g else None), None
            rt._applied = g["previous_configuration"] if g else None
            rt.authority = RecordedAuthority(res["invocations"], blob) if g else None
            rt.provider = RecordedProvider(res["invocations"], blob) if g else None
            if g: rt.store = Store(":memory:")                  # a scratch journal: replay never writes to the stored run
            rt._replay_recovery = res.get("recovery")
            rt._replay_state_sync = replay_sync
            bound = next((blob(e["input"])["proposal"] for e in res["invocations"]
                          if e["phase"] == "EXTERNAL" and e["operator"] == "ADAPTER" and e["stage"] == "bind_proposal"), None)
            if bound is not None:                               # IR-1: replay hands the recorded proposal back to the hook
                rt._replay_proposal = {k: bound[k] for k in ("proposal_id", "principal", "action_type", "arguments", "arguments_sha256")}
            rt.state = copy.deepcopy(pre)
            again = rt.run_cycle()
            key = lambda e: (e["phase"], e["stage"], e["operator"], e["input"], e["output"])
            a, b = [key(e) for e in res["invocations"]], [key(e) for e in again["invocations"]]
            if a != b:
                diff = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
                rep["reexecution"]["differences"].append(f"invocation log differs from position {diff} ({len(a)} logged, {len(b)} re-run)")
            if again != res: rep["reexecution"]["differences"].append("cycle result differs")
            if not all(p.exhausted() for p in (rt.adapter, rt.env, rt.authority, rt.provider) if p is not None):
                rep["reexecution"]["differences"].append("recorded external inputs not all consumed")
        except Exception as e:                                                    # a divergence or defect on re-run
            rep["reexecution"]["differences"].append(f"{type(e).__name__}: {e}")
        rep["reexecution"]["match"] = not rep["reexecution"]["differences"]
        # operator re-execution
        for e in res["invocations"]:
            if e["phase"] in ("EXTERNAL", "GOVERN") or e["operator"] in ("WIRING", "PROJECTION_SERVICE"): continue
            try:
                out = OPERATORS[e["operator"]](blob(e["input"]))
                ok = sha(out) == e["output"] and blob(e["output"]) == canonical(out)     # the stored record, not only its key
            except (RecordIntegrityError, KeyError):            # an altered or a missing record (V2.3.225, RD-224-07)
                ok = False
            part = {"DECIDE": "decision", "REALIZE": "execution", "TRANSITION": "transition"}[e["phase"]]
            if part == "decision": rep[part]["stages"] += 1
            if part == "execution": rep[part]["checks"] += 1
            if not ok:
                rep[part]["match"] = False; rep[part]["mismatches"].append(e["seq"])
                rep["operators"]["match"] = False; rep["operators"]["mismatches"].append(e["seq"])
        # capability 2
        tr = [e for e in res["invocations"] if e["stage"] == "L1_TRANSITION"]
        try:
            ok = len(tr) == 1 and blob(tr[0]["output"])["next_state"] == res["S"] and blob(tr[0]["input"])["state"] == res["S_before"] \
                and res["S_before"] == effective_pre["S"]
        except (RecordIntegrityError, KeyError):                # an altered or a missing record (V2.3.225, RD-224-07)
            ok = False
        if not ok:
            rep["transition"]["match"] = False; rep["transition"]["mismatches"].append("STATE_CHAIN")
        return rep

    def _integrity(self, res, index):
        """Every record the cycle references (each invocation's input and output, and the state views referenced inside
        external-call inputs) must be present and hash to its reference (T220-01); and the cycle must belong to the
        store's run (V2.3.225, RD-224-03). Cycles written before V2.3.225 carry no run record: in a store without a run_id,
        or below the cycle at which resume assigned one (run_id_assigned_at_cycle), they are not checked."""
        refs, problems, n = [], [], 0
        run_id, cycle_run = self.store.meta("run_id"), self.store.cycle_run(index)
        earlier = self.store.meta("run_id_assigned_at_cycle")
        pre_225 = cycle_run is None and earlier is not None and index < earlier
        if run_id is not None and cycle_run != run_id and not pre_225:
            problems.append(f"cycle {index} belongs to run {cycle_run}, not to the store's run {run_id}")
        for e in res["invocations"]:
            refs += [e["input"], e["output"]]
        seen = set()
        while refs:
            r = refs.pop()
            if r in seen: continue
            seen.add(r)
            try:
                obj = self.store.blob(r); n += 1
            except RecordIntegrityError as x:
                problems.append(str(x)); continue
            except KeyError:
                problems.append(f"record {r[:12]}… is missing"); continue
            if isinstance(obj, dict) and isinstance(obj.get("state"), str) and len(obj["state"]) == 64:
                refs.append(obj["state"])                       # a state-view reference (EXTERNAL inputs)
        return {"match": not problems, "records": n, "problems": problems}
