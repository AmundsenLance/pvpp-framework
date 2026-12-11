import json
import math
import re

class BoundaryError(ValueError):
    pass

def snapshot(value, limits):
    remaining = limits['nodes']

    def copy(item, depth):
        nonlocal remaining
        remaining -= 1
        if remaining < 0 or depth > limits['depth']:
            raise BoundaryError('INVALID_INPUT')
        kind = type(item)
        if kind is str:
            if any(0xD800 <= ord(character) <= 0xDFFF for character in item):
                raise BoundaryError('INVALID_INPUT')
            return item
        if kind is dict:
            result = {}
            for key, val in item.items():
                if type(key) is not str or key == '$frac':
                    raise BoundaryError('INVALID_INPUT')
                result[copy(key,depth+1)] = copy(val,depth+1)
            return result
        if kind is list:
            return [copy(val,depth+1) for val in item]
        if kind is int and abs(item) <= min(9007199254740991,10**limits['integer_digits']-1):
            return item
        if kind is float and math.isfinite(item):
            return item
        if kind is bool or item is None:
            return item
        raise BoundaryError('INVALID_INPUT')

    return copy(value,0)

def decode(body, limits):
    if type(body) is not bytes:
        value = snapshot(body, limits)
        if len(canonical(value)) > limits['body_bytes']:
            raise BoundaryError('REQUEST_TOO_LARGE')
        return value
    if len(body) > limits['body_bytes']:
        raise BoundaryError('REQUEST_TOO_LARGE')
    depth = 0
    in_string = False
    escaped = False
    for char in body:
        if in_string:
            if escaped:
                escaped = False
            elif char == 92:
                escaped = True
            elif char == 34:
                in_string = False
        elif char == 34:
            in_string = True
        elif char in (91,123):
            depth += 1
            if depth > limits['depth']:
                raise BoundaryError('INVALID_INPUT')
        elif char in (93,125):
            depth -= 1
            if depth < 0:
                raise BoundaryError('INVALID_INPUT')

    def integer(token):
        if len(token.lstrip('-')) > limits['integer_digits'] or len(token) > limits['number_bytes']:
            raise BoundaryError('INVALID_INPUT')
        return int(token)

    def decimal(token):
        if len(token) > limits['number_bytes']:
            raise BoundaryError('INVALID_INPUT')
        return float(token)

    def invalid(_):
        raise BoundaryError('INVALID_INPUT')

    def object_pairs(pairs):
        obj = {}
        for key,val in pairs:
            if key in obj:
                raise BoundaryError('INVALID_INPUT')
            obj[key] = val
        return obj

    try:
        value = json.loads(body.decode('utf-8'),parse_int=integer,parse_float=decimal,parse_constant=invalid,
                           object_pairs_hook=object_pairs)
        return snapshot(value,limits)
    except (ValueError,UnicodeError,RecursionError) as error:
        raise BoundaryError('INVALID_INPUT') from error

def canonical(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True,
                      separators=(',',':')).encode('utf-8')
