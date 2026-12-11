"""Projection of Runtime results onto the Gate API (v0.3.2 in build 260, R-48 and R-50; v0.4.0 from build 262, which adds the operating mode).

The Runtime's results carry internal keys (reason, replayed, receipt_sha256, ...) that the closed response
schemas do not allow. Nothing is forwarded by default: each route has a whitelist taken from its own response
schema, every outbound body is validated against the schema before it leaves, and anything that does not
validate is replaced by INTERNAL_FAILURE with the route's failure outcome.
"""
from jsonschema import Draft202012Validator, validators

ExactValidator = validators.extend(
    Draft202012Validator,
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine('integer', lambda _, value: type(value) is int),
)

# Routes whose failure leaves the effect state unknown must answer INDETERMINATE, not DENIED (R-50).
_INDETERMINATE_ROUTES = frozenset({'permit', 'receipt', 'reconcile', 'state-sync'})
_BARE_CONFLICT_UNKNOWN = frozenset({'permit', 'receipt', 'reconcile'})   # an entry may have been recorded
_ENVELOPE = frozenset({'request_id', 'api_version', 'profile', 'operating_mode'})
_BARE = {'CONFLICT': 'CONFLICT', 'OVERLOADED': 'OVERLOADED'}
_VARIANT_STATE = {'ISSUE': 'ISSUED', 'REDEEM': 'RELEASED'}      # permit: operation -> the 200 variant's state
# A wire property that the Runtime reports under another name (state-sync: the Runtime's status is the wire's state).
# The Runtime's snapshot_sha256 and layer1_changed have no wire property and are never forwarded.
_SOURCE_KEY = {'state-sync': {'state': 'status'}}


class ProjectionError(OSError):
    """The Runtime's answer cannot be expressed in the frozen API. Never carries Runtime text."""


def failure_outcome(route):
    return 'INDETERMINATE' if route in _INDETERMINATE_ROUTES else 'DENIED'


def _endpoint(schema, route):
    return schema['x-endpoints'][f'POST /v1/units/{{unit_id}}/{route}']


def _resolve(schema, shape):
    while '$ref' in shape:
        shape = schema['$defs'][shape['$ref'].rsplit('/', 1)[1]]
    return shape


def _check(schema, shape, body):
    if not ExactValidator({'$defs': schema['$defs'], **shape}).is_valid(body):
        raise ProjectionError('outbound validation failed')


def _success_shape(schema, route, operation):
    shape = _resolve(schema, _endpoint(schema, route)['200'])
    if 'oneOf' not in shape:
        return shape
    wanted = _VARIANT_STATE.get(operation)
    options = [_resolve(schema, option) for option in shape['oneOf']]
    # The shadow observation is built by the Gate itself, never from a Runtime answer, so it is never a projection target.
    options = [option for option in options if option.get('properties', {}).get('state', {}).get('const') != 'OBSERVED']
    if wanted is None and len(options) == 1:
        return options[0]
    matches = [option for option in options if option.get('properties', {}).get('state', {}).get('const') == wanted]
    if wanted is None or len(matches) != 1:
        raise ProjectionError('no response variant for the operation')
    return matches[0]


def _ok(schema, route, result, request_id, operation, mode):
    shape = _success_shape(schema, route, operation)
    if type(result) is not dict:
        raise ProjectionError('malformed result')
    properties = shape['properties']
    source = _SOURCE_KEY.get(route, {})
    body = {name: result[source.get(name, name)] for name in properties
            if source.get(name, name) in result and name not in _ENVELOPE}
    if 'outcome' not in body and 'const' in properties.get('outcome', {}):
        body['outcome'] = properties['outcome']['const']
    body.update(request_id=request_id, api_version='1', profile='GOVERNED', operating_mode=mode)
    _check(schema, shape, body)
    return 200, body


def _refusal(schema, statuses, route, code, outcome, request_id, mode, extra=None):
    if type(code) is not str or code not in statuses or type(outcome) is not str:
        raise ProjectionError('malformed refusal')
    body = {'outcome': outcome, 'request_id': request_id, 'profile': 'GOVERNED', 'code': code,
            'api_version': '1', 'operating_mode': mode, **(extra or {})}
    _check(schema, _endpoint(schema, route)['refusalBody'], body)
    return statuses[code], body


def project(schema, statuses, route, answer, request_id, operation=None, *, mode):
    """Return (http_status, body) for a Runtime answer, or raise ProjectionError. Never raises anything else. `mode` is the Gate's
    configured operating mode as it appears on the wire (SHADOW or ADVISORY); every body carries it."""
    try:
        return _project(schema, statuses, route, answer, request_id, operation, mode)
    except ProjectionError:
        raise
    except Exception:
        raise ProjectionError('projection failure') from None


def _project(schema, statuses, route, answer, request_id, operation, mode):
    if type(answer) is not dict:
        raise ProjectionError('malformed answer')
    state = answer.get('status')
    if state == 'OK':
        return _ok(schema, route, answer.get('result'), request_id, operation, mode)
    if state == 'REFUSED':
        refusal = answer.get('refusal')
        if type(refusal) is not dict:
            raise ProjectionError('malformed refusal')
        extra = {name: refusal[name] for name in ('decision_id', 'non_entry_basis') if name in refusal}
        outcome = refusal.get('outcome')
        if route == 'state-sync' and 'outcome' not in refusal:
            # R-54: a typed refusal the Runtime itself returned is DENIED; its type and message never leave. The frozen
            # schema fixes RECOVERY_PENDING to INDETERMINATE, so that one code keeps the schema's value (G3-F14).
            outcome = 'INDETERMINATE' if refusal.get('code') == 'RECOVERY_PENDING' else 'DENIED'
        return _refusal(schema, statuses, route, refusal.get('code'), outcome, request_id, mode, extra)
    if type(state) is str and state in _BARE:
        # PROPOSE, DECIDE and STATE-SYNC return a bare status for CONFLICT and OVERLOADED (R-48).
        unknown = state == 'CONFLICT' and route in _BARE_CONFLICT_UNKNOWN
        outcome = 'INDETERMINATE' if unknown else 'DENIED'
        return _refusal(schema, statuses, route, _BARE[state], outcome, request_id, mode)
    raise ProjectionError('unknown status')
