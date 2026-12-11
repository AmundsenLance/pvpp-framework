"""Conditions the runtime will not paper over. Each leaves the loop state as it was before the cycle."""


class AdapterError(Exception):
    """A plug-in (adapter or environment) did not supply a record the runtime needs, or supplied one that contradicts the
    runtime's own state. Never filled with a favourable default."""


class RuntimeDefect(Exception):
    """A structural invariant failed (spec §4 step 9), or an operator rejected a record the runtime built itself. Traced,
    never repaired: the cycle is not committed. `violations` lists the failed invariants; `result` is the rejected cycle's
    record, kept for audit (Store.defects)."""

    def __init__(self, message, violations=None, result=None):
        super().__init__(message)
        self.violations = list(violations or [])
        self.result = result


class RecordIntegrityError(Exception):
    """A content-addressed record whose body no longer hashes to its reference (T220-01). The record is not used."""

    def __init__(self, ref, actual):
        super().__init__(f"record {ref[:12]}… does not match its reference (body hashes to {actual[:12]}…)")
        self.ref, self.actual = ref, actual


class SpecificationFinding(Exception):
    """An operator reported that the owner text does not determine the result (SPEC_GAP or SPEC_DEFECT). The runtime does
    not guess: the cycle stops with the finding, which goes to change control."""

    def __init__(self, stage, out):
        super().__init__(f"{stage}: {[out.get(k) for k in ('__spec_gap__', '__spec_defect__') if k in out]}")
        self.stage, self.out = stage, out
