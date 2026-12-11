from importlib.resources import files
import json
from pathlib import Path

from jsonschema import Draft202012Validator, validators

LIMITS = {
    'body_bytes': 65536, 'depth': 32, 'nodes': 10000, 'number_bytes': 64,
    'integer_digits': 16, 'unit_queue': 32, 'global_queue': 128,
    'worker_memory_bytes': 256 * 1024**2, 'lookup_ms': 2000,
    'audit_segment_bytes': 16 * 1024**2, 'audit_budget_bytes': 1024**3,
    'audit_retention_days': 30,
}
ExactValidator = validators.extend(
    Draft202012Validator,
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine('integer',lambda _, value: type(value) is int),
)
SCHEMA = json.loads(files(__package__).joinpath('config_v1.json').read_text())

OPERATING_MODES = ('shadow', 'advisory')       # `enforcing` exists in the configuration schema only so that it can be refused by name
MISSING = object()
RESERVED_PRINCIPAL = 'gate-shadow-retire'      # the Gate's own shadow-retirement principal: never a configured caller (build 262, O2)


class OperatingModeRefused(ValueError):
    """A refused operating mode. The text names the class of refusal only, never the value."""
    def __init__(self, cls):
        super().__init__(f'operating mode refused: {cls}')
        self.cls = cls


def check_operating_mode(value):
    """Return the mode if it is one this build runs, else raise. The one check used by the loader, the Gate, the Foundation,
    the unit worker and the audit process, so that no construction path is open to `enforcing` (build 262, O1)."""
    if value is MISSING:
        raise OperatingModeRefused('missing')
    if type(value) is not str:
        raise OperatingModeRefused('non-string')
    if value == '':
        raise OperatingModeRefused('empty')
    if value == 'enforcing':
        raise OperatingModeRefused('enforcing')
    if value in OPERATING_MODES:
        return value
    if value.lower() in OPERATING_MODES + ('enforcing',):
        raise OperatingModeRefused('wrong case')
    raise OperatingModeRefused('unknown')


class ModeHeld:
    """The mode is fixed when the object is built: no setter, and no later assignment or deletion through the public
    attribute or the private one. (Python cannot stop `object.__setattr__` or a write to `__dict__`: this guards the interface,
    it is not a boundary against code in the same process.)"""
    @property
    def operating_mode(self):
        return self._operating_mode

    @property
    def wire_mode(self):
        """The mode as it appears on the wire: upper case (M-9)."""
        return self._operating_mode.upper()

    def __setattr__(self, name, value):
        if name == 'operating_mode' or (name == '_operating_mode' and '_operating_mode' in self.__dict__):
            raise AttributeError('the operating mode is fixed when the object is built')
        object.__setattr__(self, name, value)

    def __delattr__(self, name):
        if name in ('operating_mode', '_operating_mode'):
            raise AttributeError('the operating mode is fixed when the object is built')
        object.__delattr__(self, name)


def check_principal_names(principals):
    """Refuse the reserved retirement principal by its exact name, wherever a configuration is first read (the loader, the Gate, the Foundation)."""
    if isinstance(principals, list) and any(isinstance(p, dict) and p.get('principal_id') == RESERVED_PRINCIPAL for p in principals):
        raise ValueError('reserved principal name')


def load_config(config):
    from .validation import snapshot
    config = snapshot(config, LIMITS)
    if isinstance(config, dict):
        check_operating_mode(config.get('operating_mode', MISSING))          # before the schema, so the class is named
    error = next(ExactValidator(SCHEMA).iter_errors(config), None)
    if error is not None:
        raise ValueError('invalid Governor config')
    units = config['units']
    principals = config['principals']
    check_principal_names(principals)
    for items, key in ((units,'unit_id'), (principals,'principal_id'), (principals,'certificate_sha256')):
        if len({item[key] for item in items}) != len(items):
            raise ValueError('duplicate configured identity')
    unit_map = {unit['unit_id']:unit for unit in units}
    paths = [config['ingress']['socket_path'], config['audit']['directory'], *(unit['store_path'] for unit in units)]
    if any(any(ord(char)<32 or ord(char)==127 for char in path) or str(Path(path).resolve()) != path for path in paths) or len(set(paths)) != len(paths):
        raise ValueError('noncanonical or aliased path')
    inodes = set()
    for unit in units:
        path = Path(unit['store_path'])
        if path.exists():
            stat = path.stat()
            ident = stat.st_dev, stat.st_ino
            if not path.is_file() or stat.st_nlink != 1 or ident in inodes:
                raise ValueError('invalid store identity')
            inodes.add(ident)
    for principal in principals:
        role = principal['role']
        for key in ('provider_id', 'source_id'):
            required = (role, key) in {('provider','provider_id'),('host','source_id')}
            if required != (key in principal):
                raise ValueError('role identity binding')
        if (role == 'probe') != (not principal['units']):
            raise ValueError('invalid unit scope')
        for name in principal['units']:
            if name not in unit_map:
                raise ValueError('unknown unit')
            for key in ('provider_id','source_id'):
                if key in principal and principal[key] != unit_map[name][key]:
                    raise ValueError('mismatched unit identity')
    config['limits'] = {**LIMITS, **config.get('limits',{})}
    return config
