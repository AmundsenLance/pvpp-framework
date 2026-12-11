import hashlib
import json
import math
import re
import threading
import time
import uuid
from importlib.resources import files
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator, validators

from .config import ModeHeld, load_config
from .projection import failure_outcome, project
from .validation import BoundaryError, canonical, decode

_SCHEMA_FILE = 'gate_api_v0.4.2.json'      # the schema this Gate loads and reports (service --describe reads it from here); Build 2.3.271, CR-271-2
_SCHEMA_SHA256 = 'f5fa9dd6ffab870da5b0a8d7774654a14ff96bc1c388ea09abb5832d75c73d59'      # gate_api_v0.4.2.json (build 271); v0.4.1 stays in the package, unused, for two pinned controls
JSON_MEDIA_TYPES = ('application/json', 'application/json; charset=utf-8', 'application/json;charset=utf-8')   # A-D7 (Build 264): the bare type or the utf-8 charset form, in these exact spellings; everything else stays 415
_schema_bytes = files(__package__).joinpath(_SCHEMA_FILE).read_bytes()
if hashlib.sha256(_schema_bytes).hexdigest() != _SCHEMA_SHA256:
    raise RuntimeError('GATE_SCHEMA_SHA256_MISMATCH')
SCHEMA = json.loads(_schema_bytes)
ExactValidator = validators.extend(
    Draft202012Validator,
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine('integer',lambda _, value: type(value) is int),
)
STATUSES = {code:int(status) for status,codes in SCHEMA['x-refusal-status'].items() for code in codes}
UNIT_ROUTE = re.compile(r'/v1/units/([A-Za-z0-9][A-Za-z0-9._:-]{0,127})/([a-z-]+)')

def response(code, request_id=None, **fields):
    return STATUSES[code], {
        'request_id': request_id or uuid.uuid4().hex,
        'api_version':'1','profile':'GOVERNED','outcome':'DENIED','code':code,**fields,
    }

def validate(shape, value):
    validator = ExactValidator({'$defs':SCHEMA['$defs'],**shape})
    if not validator.is_valid(value):
        raise BoundaryError('INVALID_INPUT')

# Routes whose Runtime entry points are wired in this build (G1: propose, decide; G2: permit, receipt).
# The operation of a permit request is its mode (ISSUE or REDEEM). Wired by checkpoint: G1 = propose, decide;
# G2 = permit, receipt; G3 = reconcile, state-sync (every route of the transaction flow).
WIRED_OPERATIONS = {'propose': 'PROPOSE', 'decide': 'DECIDE', 'permit': None, 'receipt': 'RECEIPT',
                    'reconcile': 'RECONCILE', 'state-sync': 'STATE-SYNC'}
_SYNC_FIELDS = ('state', 'sync_id', 'source_id', 'source_revision', 'observed_at', 'admission_ids')

SHADOW_RETIRE_LABEL = 'SHADOW MODE: a selected decision was retired at its deadline with no effect; this is not a denied or failed action'


class Gate(ModeHeld):
    WIRED_ROUTES = frozenset(WIRED_OPERATIONS)

    def __init__(self, config, *, clock_ms=None, dispatch=None, audit=None, execute=None, release_check=True):
        self.config = load_config(config)
        self._operating_mode = self.config['operating_mode']
        self.execute = execute
        self.release_check = release_check          # False in the front process: the Foundation checks last (R-49)
        self.clock_ms = clock_ms or (lambda: time.time_ns()//1_000_000)
        self.dispatch = dispatch or (lambda unit, operation: None)
        self.audit = audit or (lambda kind, data: None)
        self.units = {unit['unit_id']:unit for unit in self.config['units']}
        self.principals = {p['principal_id']:p for p in self.config['principals']}
        self.lock = threading.Lock()
        self.keys = {}

    def request(self, method, target, headers, body, *, principal):
        status, payload, _, _ = self.request_ex(method,target,headers,body,principal=principal)
        return status,payload

    def request_ex(self, method, target, headers, body, *, principal):
        """request(), plus whether the Runtime was reached and the release deadline of a release that has not
        been checked yet (only when release_check is False). The deadline never goes on the wire."""
        request_id = uuid.uuid4().hex
        context = {'request_id':request_id}
        info = {}
        try:
            self.audit('ATTEMPT',context)
        except (OSError,TimeoutError):
            return (*response('AUDIT_UNAVAILABLE',request_id,operating_mode=self.wire_mode),False,None)
        try:
            status, payload = self._request(method,target,headers,body,principal,request_id,info)
        except _ConflictUnknown:
            status,payload = response('CONFLICT',request_id,outcome='INDETERMINATE',operating_mode=self.wire_mode)
        except BoundaryError as error:
            status,payload = response(str(error),request_id,operating_mode=self.wire_mode)
        except (OSError,TimeoutError):
            # A failure after the Runtime was reached is classed by route (R-50); everything else is DENIED.
            status,payload = response('INTERNAL_FAILURE',request_id,outcome=self._class(info),operating_mode=self.wire_mode)
        reached = bool(info.get('reached'))
        try:
            self.audit('RESULT',{**context,'status':status,'outcome':payload['outcome'],
                                 'code':payload.get('code')})
        except (OSError,TimeoutError):
            return (*response('AUDIT_UNAVAILABLE',request_id,outcome=self._class(info),operating_mode=self.wire_mode),reached,None)
        deadline = info.get('deadline')
        if deadline is not None and self.release_check:
            if self._expired(deadline):
                status,payload = response('OUTCOME_UNKNOWN',request_id,outcome='INDETERMINATE',operating_mode=self.wire_mode)
                info['suppressed'] = True
            else:
                deadline = None
        if info.get('suppressed'):
            try:
                self.audit('RELEASE_SUPPRESSED',{'request_id':request_id})
            except (OSError,TimeoutError):
                return (*response('AUDIT_UNAVAILABLE',request_id,outcome='INDETERMINATE',operating_mode=self.wire_mode),reached,None)
            deadline = None
        return status,payload,reached,deadline

    @staticmethod
    def _class(info):
        """The outcome class of a failure: by route when the Runtime was reached, DENIED when it was not."""
        return failure_outcome(info['route']) if info.get('reached') else 'DENIED'

    def _expired(self, deadline):
        """The final expiry check (R-49): one more UTC sample; a deadline that is not met suppresses the release."""
        try:
            sample = self.clock_ms()
            return not (type(sample) in (int,float) and math.isfinite(sample) and sample/1000.0 < deadline)
        except Exception:
            return True

    def _request(self, method, target, headers, body, principal, request_id, info=None):
        info = {} if info is None else info
        if type(target) is not str or not target.startswith('/') or target.startswith('//') or len(target)>2048:
            raise BoundaryError('INVALID_INPUT')
        target_parts = urlsplit(target)
        if target_parts.netloc or target_parts.fragment or target_parts.scheme or any(ord(x)<32 for x in target):
            raise BoundaryError('INVALID_INPUT')
        health = target_parts.path == '/v1/health'
        if health:
            unit_id, route = None, 'health'
        else:
            match = UNIT_ROUTE.fullmatch(target_parts.path)
            if match is None:
                raise BoundaryError('ROUTE_NOT_FOUND')
            unit_id,route = match.groups()
            if route == 'health':
                raise BoundaryError('ROUTE_NOT_FOUND')
        info['route'] = route
        expected_method = 'GET' if health else 'POST'
        key = f'{expected_method} /v1/health' if health else f'{expected_method} /v1/units/{{unit_id}}/{route}'
        endpoint = SCHEMA['x-endpoints'].get(key)
        if endpoint is None:
            raise BoundaryError('ROUTE_NOT_FOUND')
        if method != expected_method:
            raise BoundaryError('METHOD_NOT_ALLOWED')
        principal_cfg = self.principals.get(principal) if type(principal) is str else None
        if principal_cfg is None:
            raise BoundaryError('UNAUTHENTICATED')
        if not health and unit_id not in principal_cfg['units']:
            raise BoundaryError('FORBIDDEN')
        role = principal_cfg['role']
        required = endpoint['principalRoles']
        if isinstance(required, dict):
            if role not in required.values():
                raise BoundaryError('FORBIDDEN')
        elif role != required:
            raise BoundaryError('FORBIDDEN')
        headers = self._headers(headers)
        if headers.get('governor-api-version') != '1':
            raise BoundaryError('UNSUPPORTED_API_VERSION')
        if health:
            return self._health(target_parts.query,body,request_id)
        if target_parts.query:
            raise BoundaryError('INVALID_INPUT')
        if headers.get('content-type','application/json').lower() not in JSON_MEDIA_TYPES:
            raise BoundaryError('UNSUPPORTED_MEDIA_TYPE')
        payload = decode(body,self.config['limits'])
        validate(endpoint['request'],payload)
        if isinstance(required, dict) and role != required[payload['mode']]:
            raise BoundaryError('FORBIDDEN')
        if route == 'receipt' and payload['admission_id'] != payload['receipt']['admission_id']:
            return response('ADMISSION_MISMATCH',request_id,outcome='INDETERMINATE',operating_mode=self.wire_mode)
        if route == 'receipt' and self.units[unit_id]['provider_id'] != payload['receipt']['provider_id']:
            raise BoundaryError('FORBIDDEN')
        if route == 'state-sync' and self.units[unit_id]['source_id'] != payload['source_id']:
            raise BoundaryError('FORBIDDEN')
        if route == 'propose' and payload['action_type'] not in self.units[unit_id]['action_types']:
            raise BoundaryError('INVALID_INPUT')
        if self._operating_mode == 'shadow' and (route in ('receipt','reconcile') or (route == 'permit' and payload['mode'] == 'REDEEM')):
            # Shadow never lets a grant be used or a receipt or settlement be recorded: no Runtime call, nothing recorded (v0.2 section 4).
            return response('NOT_AVAILABLE_IN_MODE',request_id,operating_mode=self.wire_mode)
        if self.execute is not None and route in self.WIRED_ROUTES:
            info['wired'] = True
            return self._wired(unit_id,principal,route,headers,payload,request_id,info)
        operation = f"permit:{payload['mode']}" if route == 'permit' else route
        self._idempotency(unit_id,principal,operation,headers.get('idempotency-key'),payload,request_id)
        self.dispatch(unit_id,operation)
        return response('FORBIDDEN',request_id,operating_mode=self.wire_mode)

    def _wired(self, unit_id, principal, route, headers, payload, request_id, info):
        """Reach the Runtime for a wired route. The Runtime's durable operation record decides replay and
        conflict (R-47); the Gate keeps no key table for these routes."""
        key = headers.get('idempotency-key')
        validate({'$ref':'#/$defs/IdempotencyKey'},key)
        now = self.clock_ms()                              # one UTC sample per request (R-51)
        if type(now) not in (int,float) or not math.isfinite(now):
            raise OSError('clock unusable')
        if not now-86400000 <= int(key.split('.',1)[0]) <= now+5000:
            raise BoundaryError('INVALID_INPUT')
        sample = now/1000.0
        operation = payload['mode'] if route == 'permit' else WIRED_OPERATIONS[route]
        ref = {'unit_id':unit_id,'principal':principal,'operation':operation,'idempotency_key':key,
               'body_sha256':hashlib.sha256(canonical(payload)).hexdigest(),'admitted_utc':sample}
        if self._operating_mode == 'shadow':
            if route == 'permit':                           # redeem was refused before this point: only issue is left
                self._idempotency(unit_id,principal,'permit:ISSUE',key,payload,request_id,now=now)
                return self._shadow_issue(unit_id,principal,key,ref,request_id)
            if route == 'decide':
                self._idempotency(unit_id,principal,'shadow-decide',key,payload,request_id,now=now)
        if route == 'propose':
            params = {'action_type':payload['action_type'],'arguments':payload['arguments']}
        elif route == 'decide':
            params = {'proposal_id':payload['proposal_id'],'clock_sample':sample}
        elif operation == 'ISSUE':
            params = {'decision_id':payload['decision_id'],'clock_sample':sample}
        elif operation == 'REDEEM':
            # The provider identity is the authenticated principal's configured identity (R-46).
            params = {'permit_id':payload['permit_id'],'provider_id':self.principals[principal]['provider_id'],
                      'effect_sha256':payload['effect_sha256'],'clock_sample':sample}
        elif route == 'receipt':
            params = {'admission_id':payload['admission_id'],'receipt':payload['receipt']}
        elif route == 'reconcile':
            params = {'admission_id':payload['admission_id'],'clock_sample':sample}
        elif route == 'state-sync':
            params = {name:payload[name] for name in _SYNC_FIELDS}   # no clock sample: the Runtime stamps nothing here
            if 'basis' in payload: params['basis'] = payload['basis']   # CR-271-2: present only when the host sent it
        else:
            raise OSError('route not wired')
        info['reached'] = True                             # from here the Runtime may have recorded something
        try:
            answer = self.execute(unit_id,{'operation':operation,'ref':ref,'params':params})
        except Exception:
            raise OSError('executor failure') from None    # the Runtime's text never leaves the Gate
        if self._operating_mode == 'shadow' and route == 'decide':
            return self._shadow_decide(answer,unit_id,principal,key,ref,request_id,operation)
        status, body = project(SCHEMA,STATUSES,route,answer,request_id,operation,mode=self.wire_mode)
        if operation == 'REDEEM' and status == 200:
            deadline = answer.get('release_deadline_utc')
            usable = (type(deadline) in (int,float) and math.isfinite(deadline) and deadline > 0)
            if answer.get('replayed') is not False or not usable:
                # A release leaves only for the first commit and only with a known deadline (R-49).
                info['suppressed'] = True
                return response('OUTCOME_UNKNOWN',request_id,outcome='INDETERMINATE',operating_mode=self.wire_mode)
            info['deadline'] = float(deadline)
        return status, body

    # ---- shadow mode (build 262, O2; Beta Mode Protocol v0.2 sections 4, 6 and 8) --------------------------------------------------
    def _shadow_audit(self, kind, data):
        """Audit before answer, for the shadow rows too: a row that cannot be written is AUDIT_UNAVAILABLE, never an observation."""
        try:
            self.audit(kind,data)
        except (OSError,TimeoutError):
            raise BoundaryError('AUDIT_UNAVAILABLE') from None

    @staticmethod
    def observation_id(unit_id, principal, key, body_sha256):
        """obs- plus the first 32 hex digits of the sha256 of the canonical JSON of [unit_id, principal, idempotency_key, body_sha256].
        It depends on the request alone, so nothing the Runtime answered can reach it (M-7)."""
        return 'obs-'+hashlib.sha256(canonical([unit_id,principal,key,body_sha256])).hexdigest()[:32]

    def _observed(self, request_id, observation_id):
        body = {'outcome':'OK','request_id':request_id,'api_version':'1','profile':'GOVERNED','operating_mode':'SHADOW',
                'state':'OBSERVED','observation_id':observation_id}
        try:
            validate({'$ref':'#/$defs/ObservedResponse'},body)
        except BoundaryError:
            raise OSError('observation body invalid') from None
        return 200,body

    def _shadow_issue(self, unit_id, principal, key, ref, request_id):
        """Permit-issue in shadow: no Runtime call, nothing recorded, no grant. One audit row, then the fixed observation body."""
        observation = self.observation_id(unit_id,principal,key,ref['body_sha256'])
        self._shadow_audit('SHADOW_ISSUE',{'request_id':request_id,'observation_id':observation,'runtime_called':False})
        return self._observed(request_id,observation)

    @staticmethod
    def _shadow_verdict(answer):
        """(verdict, decision_id or None, evaluated) for an answer whose content shadow hides (M-8), else None. A busy unit and a
        decide the unit worker did not pass to the Runtime are both NOT_EVALUATED."""
        if type(answer) is not dict:
            return None
        status = answer.get('status')
        if status == 'NOT_EVALUATED':
            return 'NOT_EVALUATED',None,False
        if status == 'OK':
            result = answer.get('result')
            if type(result) is dict and result.get('state') == 'SELECTED' and type(result.get('decision_id')) is str and result['decision_id']:
                return 'SELECTED',result['decision_id'],True
            return None
        if status == 'REFUSED':
            refusal = answer.get('refusal')
            if type(refusal) is not dict or refusal.get('outcome') != 'DENIED':
                return None
            code = refusal.get('code')
            if code == 'UNIT_BUSY':
                return 'NOT_EVALUATED',None,False
            if code in ('NO_SELECTION','UNRESOLVED','AUTHORITY_FAILURE'):
                did = refusal.get('decision_id')
                return code,(did if type(did) is str and did else None),True
        return None

    def _shadow_decide(self, answer, unit_id, principal, key, ref, request_id, operation):
        """Decide in shadow. Every verdict (and a busy unit) answers the same fixed observation. The would-be verdict goes to the audit only."""
        shadow = answer.get('shadow') if type(answer) is dict else None
        core = {name:value for name,value in answer.items() if name != 'shadow'} if type(answer) is dict else answer
        events = shadow.get('events',[]) if type(shadow) is dict else []
        if type(events) is not list:
            raise OSError('shadow events malformed')
        for event in events:                                # a retirement the unit worker did before this decide
            if type(event) is not dict or any(type(event.get(name)) is not str for name in ('unit_id','decision_id','trigger','result','basis')):
                raise OSError('shadow event malformed')
            self._shadow_audit('SHADOW_RETIRE',{'unit_id':event['unit_id'],'decision_id':event['decision_id'],'trigger':event['trigger'],
                                                'result':event['result'],'basis':event['basis'],'label':SHADOW_RETIRE_LABEL})
        verdict = self._shadow_verdict(core)
        if verdict is None:                                 # not a verdict: infrastructure and validation refusals are not hidden (M-8)
            return project(SCHEMA,STATUSES,'decide',core,request_id,operation,mode=self.wire_mode)
        name,decision_id,evaluated = verdict
        observation = self.observation_id(unit_id,principal,key,ref['body_sha256'])
        row = {'request_id':request_id,'observation_id':observation,'evaluated':evaluated,'verdict':name}
        if decision_id is not None:
            row['decision_id'] = decision_id
        self._shadow_audit('SHADOW_DECIDE',row)
        return self._observed(request_id,observation)

    @staticmethod
    def _headers(pairs):
        headers = {}
        if type(pairs) not in (list,tuple):
            raise BoundaryError('INVALID_INPUT')
        for pair in pairs:
            if type(pair) not in (list,tuple) or len(pair) != 2 or any(type(x) is not str for x in pair):
                raise BoundaryError('INVALID_INPUT')
            name,value = pair
            name = name.lower()
            if name in headers or not name or any(ord(char)<32 or ord(char)==127 for char in value):
                raise BoundaryError('INVALID_INPUT')
            headers[name] = value
        return headers

    def _health(self, query, body, request_id):
        probes = {'probe=live':('live','LIVE'),'probe=ready':('ready','READY')}
        if query not in probes or type(body) is not bytes or body:
            raise BoundaryError('INVALID_INPUT')
        probe,state = probes[query]
        if probe == 'ready':
            try:
                self.dispatch(None,'readiness')
            except (OSError,TimeoutError):
                return response('NOT_READY',request_id,operating_mode=self.wire_mode)
        return 200,{'request_id':request_id,'api_version':'1','profile':'GOVERNED',
                    'outcome':'OK','state':state,'probe':probe,'operating_mode':self.wire_mode}

    def _idempotency(self, unit, principal, operation, key, payload, request_id, now=None):
        validate({'$ref':'#/$defs/IdempotencyKey'},key)
        now = self.clock_ms() if now is None else now           # a caller that has its request's one UTC sample passes it (R-51)
        stamp = int(key.split('.',1)[0])
        if not now-86400000 <= stamp <= now+5000:
            raise BoundaryError('INVALID_INPUT')
        scope = unit,principal,operation,key
        digest = hashlib.sha256(canonical(payload)).digest()
        with self.lock:
            for old_scope, (old_stamp, _) in tuple(self.keys.items()):
                if now-old_stamp>86400000:
                    del self.keys[old_scope]
            existing = self.keys.get(scope)
            if existing is not None and existing[1] != digest:
                if operation.split(':',1)[0] in {'permit','receipt','reconcile'}:
                    # The foundation has no proof of non-entry for a referenced admission.
                    raise _ConflictUnknown(request_id)
                raise BoundaryError('CONFLICT')
            if existing is None and sum(k[0]==unit for k in self.keys)>=4096:
                raise BoundaryError('OVERLOADED')
            self.keys[scope] = stamp,digest

class _ConflictUnknown(OSError):
    def __init__(self, request_id):
        super().__init__('CONFLICT')
        self.request_id = request_id
