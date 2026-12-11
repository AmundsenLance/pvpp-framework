"""Unit host (build 260, R-44 and R-45): runs one unit's Runtime inside that unit's worker process.

The host is built from a factory supplied by the deployment (a fixture class in this build, L-13); this package
imports no Runtime code (inherited 258 control). The factory's parts state the adapter and governance-config
hashes they will actually use. Before the store is opened the host refuses drift: adapter, governance
configuration and API schema must each match the hashes pinned in the unit's Gate configuration. Any failure parks the unit: it answers nothing from the Runtime,
reports not-ready, and never writes its store. Only the exception class name is ever kept.

Shadow mode (build 262, O2; Beta Mode Protocol v0.2 section 8): a unit worker in shadow mode keeps the unit from being left busy by
its own selected decisions. Before it passes a decide to the Runtime, and once at start-up, it reads the unit's open cycle through the
store's read method `get_deferred_cycle` (decision M-10) and nothing else on the store. A cycle that is only SELECTED (never issued, no
permit, no receipt) and has reached its deadline is retired through the Runtime's own RECONCILE as the Gate-internal principal
`gate-shadow-retire`, with a real clock sample at or after the deadline. A decide that finds any other open cycle, or a selected one
not yet due, is not passed to the Runtime (NOT_EVALUATED). Advisory mode is unchanged.
"""
import hashlib
import time

from .config import RESERVED_PRINCIPAL
from .gate import _SCHEMA_SHA256

# Gate operation name -> Runtime entry point. Wired by checkpoint: G1 = PROPOSE, DECIDE; G2 = ISSUE, REDEEM, RECEIPT;
# G3 = RECONCILE, STATE-SYNC.
_CALLS = {
    'PROPOSE': lambda rt, ref, params: rt.propose_deferred(ref, params['action_type'], params['arguments']),
    'DECIDE': lambda rt, ref, params: rt.prepare_deferred(ref, params['proposal_id'], params['clock_sample']),
    'ISSUE': lambda rt, ref, params: rt.issue_deferred(ref, params['decision_id'], params['clock_sample']),
    'REDEEM': lambda rt, ref, params: rt.redeem_deferred(ref, params['permit_id'], params['provider_id'],
                                                         params['effect_sha256'], params['clock_sample']),
    'RECEIPT': lambda rt, ref, params: rt.record_deferred_receipt(ref, params['admission_id'], params['receipt']),
}


def _reconcile(rt, ref, params):
    """The wire names an admission; the Runtime advances a decision. The unit's own store maps one to the other. No
    mapping means nothing to reconcile: REFERENCE_NOT_FOUND, answered without any Runtime call (R-46)."""
    cycle = rt.store.get_deferred_cycle(admission_id=params['admission_id'])
    decision_id = cycle.get('decision_id') if type(cycle) is dict else None
    if type(decision_id) is not str or not decision_id:
        return {'status': 'REFUSED', 'refusal': {'code': 'REFERENCE_NOT_FOUND', 'outcome': 'DENIED'},
                'replayed': False}
    return rt.advance_deferred(ref, decision_id, params['clock_sample'])


_CALLS['RECONCILE'] = _reconcile
_CALLS['STATE-SYNC'] = lambda rt, ref, params: rt.sync_state_deferred(
    ref, params['state'], params['sync_id'], params['source_id'], params['source_revision'], params['observed_at'],
    params['admission_ids'], **({'basis': params['basis']} if 'basis' in params else {}))      # CR-271-2: basis only when sent


class HostDrift(Exception):
    pass


class Host:
    def __init__(self, unit, factory, schema_sha256=_SCHEMA_SHA256, mode=None, clock_ms=None):
        self.runtime = None
        self.parked = None
        self.mode = mode                                # 'shadow' changes how a decide is handled; anything else is advisory behaviour
        self.clock_ms = clock_ms
        self.events = []                                # retirements done at start-up, reported with the next decide
        try:
            parts = factory(unit)
            if parts.adapter_sha256 != unit['adapter_sha256']:
                raise HostDrift('adapter')
            if parts.config_sha256 != unit['config_sha256']:
                raise HostDrift('config')
            if schema_sha256 != unit['schema_sha256']:
                raise HostDrift('schema')
            self.runtime = parts.build(unit['store_path'])
            if getattr(self.runtime, 'unit', None) != unit['unit_id']:
                raise HostDrift('unit')
        except Exception as error:                      # park; keep the class name only (never the text)
            self.runtime = None
            self.parked = type(error).__name__
        if self.runtime is not None and self.mode == 'shadow':
            self._retire_at_start_up()

    # ---- shadow mode --------------------------------------------------------------------------------------------------------------
    def _now(self):
        sample = self.clock_ms() if self.clock_ms is not None else time.time_ns() // 1_000_000
        return sample / 1000.0

    def _open_cycle(self):
        return self.runtime.store.get_deferred_cycle(unit_id=self.runtime.unit)

    @staticmethod
    def _due(cycle, sample):
        """Only a cycle that is merely SELECTED can be retired here: issued, redeemed or receipted cycles are never touched."""
        deadline = cycle.get('state_deadline_utc')
        return cycle.get('state') == 'SELECTED' and type(deadline) in (int, float) and sample >= deadline

    def _retire(self, cycle, sample, trigger):
        decision_id = cycle['decision_id']
        key = 'retire.' + decision_id
        ref = {'unit_id': self.runtime.unit, 'principal': RESERVED_PRINCIPAL, 'operation': 'RECONCILE', 'idempotency_key': key,
               'body_sha256': hashlib.sha256(key.encode()).hexdigest(), 'admitted_utc': sample}
        answer = self.runtime.advance_deferred(ref, decision_id, sample)
        result = answer.get('result') if type(answer) is dict and answer.get('status') == 'OK' else None
        if type(result) is dict:
            outcome, basis = str(result.get('state')), str(result.get('basis'))
        else:
            refusal = answer.get('refusal') if type(answer) is dict else None
            outcome, basis = str(refusal.get('code') if type(refusal) is dict else 'MALFORMED'), ''
        return {'unit_id': self.runtime.unit, 'decision_id': decision_id, 'trigger': trigger, 'result': outcome, 'basis': basis}

    def _retire_at_start_up(self):
        try:
            sample = self._now()
            cycle = self._open_cycle()
            if cycle is not None and self._due(cycle, sample):
                self.events.append(self._retire(cycle, sample, 'START_UP'))
        except Exception:                                # a failed start-up retirement leaves the unit as it was; the next decide tries again
            pass

    def _shadow_decide(self, request):
        sample = request['params']['clock_sample']
        events, self.events = self.events, []
        cycle = self._open_cycle()
        if cycle is not None and self._due(cycle, sample):
            events.append(self._retire(cycle, sample, 'BEFORE_DECIDE'))
            cycle = self._open_cycle()
        if cycle is not None:                            # still busy: the Runtime is not asked to decide
            return {'status': 'NOT_EVALUATED', 'shadow': {'events': events}}
        answer = _CALLS['DECIDE'](self.runtime, request['ref'], request['params'])
        if type(answer) is not dict:
            return answer
        return {**answer, 'shadow': {'events': events}}

    def handle(self, request):
        """('RESULT', runtime_answer) | ('ERROR', class_name) | ('PARKED', class_name)."""
        if self.parked is not None:
            return 'PARKED', self.parked
        try:
            if self.mode == 'shadow' and request['operation'] == 'DECIDE':
                return 'RESULT', self._shadow_decide(request)
            call = _CALLS[request['operation']]
            return 'RESULT', call(self.runtime, request['ref'], request['params'])
        except Exception as error:
            return 'ERROR', type(error).__name__
