"""The runtime's reference input contract: STAGE_FIELD_SCHEMA v1.3 (Phase 3), with deltas where a frozen owner differs from it.

Runtime and Execution Specification v0.5 §10: the schema is the reference statement of each owner's inputs; where an owner
differs from it, the owner governs. The schema file in pvpp_runtime/core/data is not edited; each delta is applied here, at
import, before any operator reads a value, and is listed in DELTAS for the trace and the release notes.

RCF-222-01. Governance Binding §4 (OB1-02) lets a governed deployment remove relaxable conditional-constraint classes at a
named regime and every less severe one, so the effective class map can omit a class at Existential. The reference model reads
only the declared map (Symbol Table §4D), whose validity rule requires Existential to relax every class, and so would reject a
legitimately restricted effective map. The delta adds an optional input, relaxable_classes_effective, to Π, Π Completeness and
the Constraint System, and wraps the reference class-map read: the declared map is validated exactly as before; the effective
map, where present, must be a per-regime subset of it with the nesting kept, and is then the one used. In the MODEL profile the
field is never present and nothing changes.

RCF-218-01 (T218-05). Restoration Adequacy §9 flags a violating candidate π^(c), with its constraint. Σ consumes Adequacy's
records, but v1.3 types Σ's candidates[].flags as the Flag vocabulary, which lacks that flag. The delta types that one field
as Flag plus VIOLATING_CANDIDATE, so the owner's flag reaches Σ unchanged. No other field and no owner text changes.

RCF-230-01 (RD-229-01). ℛ §7 item 2 states de-escalation per condition: a certified h_G,cert for a horizon condition; the
clearing, under the current records, of a pressure, multiplicity or breach condition; the precautionary floor no longer holding
for leaving Stabilization for Mission. To apply it, ℛ must know which conditions held the prior regime, and Rpers is the owner's
record of "the persistence information the hysteresis rules need" (ℛ §2). v1.3's Rpers has no such field. The delta adds an
optional R.rpers.holding: the ℛ §6 condition labels that held the prior regime and each level above the then-current mapping,
carried through holds. Absent or null means not recorded (a run state written before 2.3.230), and ℛ then applies the
certified-horizon test to every level, the pre-2.3.230 rule. No owner text changes."""
import importlib
import sys

from .core import schema

DELTAS = [{"id": "RCF-218-01", "stage": "SIGMA", "field": "candidates[].flags",
           "from": "list<enum:Flag>", "to": "list<enum:AdequacyRecordFlag>",
           "vocabulary": {"AdequacyRecordFlag": "Flag + VIOLATING_CANDIDATE"},
           "owner": "Restoration Adequacy §9 (flags: violating candidate π^(c), with the constraint)"},
          {"id": "RCF-222-01", "stage": "PI, PI_COMPLETENESS, CONSTRAINTS", "field": "relaxable_classes_effective (new, optional)",
           "from": "absent", "to": "map{Regime}<list<enum:ConditionalClass>>",
           "operator": "construction.class_map: the effective map, a per-regime subset of the validated declared map, is used",
           "owner": "Governance Binding §4 (relaxable classes by regime: remove at a named regime and every less severe one)"},
          {"id": "RCF-230-01", "stage": "R", "field": "R.rpers.holding (new, optional)",
           "from": "absent", "to": "list<enum:RegimeBasis>|null (ℛ §6 condition labels only)",
           "operator": "r._deescalation: the certified-horizon test applies only to a level a horizon condition held",
           "owner": "ℛ §2 (Rpers: the persistence information the hysteresis rules need); ℛ §7 item 2 (de-escalation per condition)"}]

_HOLDING = {"path": "R.rpers.holding", "type": "list<enum:RegimeBasis>|null", "req": "OPTIONAL",
            "null_means": "not recorded, with the regime held above the mapping: every level being left is treated as horizon-held",
            "absent_means": "not recorded (a run state written before 2.3.230): every level being left is treated as horizon-held, "
                            "the pre-2.3.230 rule (ℛ §7 item 2)",
            "cite": "ℛ §2 (Rpers); ℛ §7 item 2 (de-escalation per condition); runtime delta RCF-230-01", "source": "OWNER"}

_applied = False


def apply():
    global _applied
    if _applied: return
    flags = sorted(set(schema.SCHEMA["vocabularies"]["Flag"]["values"]) | {"VIOLATING_CANDIDATE"})
    schema.SCHEMA["vocabularies"]["AdequacyRecordFlag"] = {"values": flags, "closed": True, "source": "OWNER",
                                                           "cite": "Restoration Adequacy §9; runtime delta RCF-218-01"}
    schema.VOCAB["AdequacyRecordFlag"] = set(flags)
    hit = 0
    for f in schema.SCHEMA["stages"]["SIGMA"]["fields"]:
        if f["path"] == "candidates[].flags":
            assert f["type"] == "list<enum:Flag>", f["type"]
            f["type"] = "list<enum:AdequacyRecordFlag>"; hit += 1
    assert hit == 1, "RCF-218-01: Σ candidates[].flags not found exactly once"
    for st in ("PI", "PI_COMPLETENESS", "CONSTRAINTS"):
        fields = schema.SCHEMA["stages"][st]["fields"]
        assert not any(f["path"] == "relaxable_classes_effective" for f in fields)
        fields.append({"path": "relaxable_classes_effective", "type": "map{Regime}<list<enum:ConditionalClass>>",
                       "req": "OPTIONAL", "absent_means": "MODEL profile, or no governed class removal: the declared map applies",
                       "cite": "Governance Binding §4 (OB1-02); runtime delta RCF-222-01", "source": "OWNER"})
    rf = schema.SCHEMA["stages"]["R"]["fields"]
    assert not any(f["path"] == _HOLDING["path"] for f in rf)
    at = next(i for i, f in enumerate(rf) if f["path"] == "R.rpers.prior_h_G_cert") + 1
    rf.insert(at, dict(_HOLDING))
    from .core.common import OWNER_OPTIONAL
    OWNER_OPTIONAL.setdefault("R", {})[_HOLDING["path"]] = _HOLDING["absent_means"]
    from .core import construction
    _declared_map = construction.class_map

    def class_map(inp, stage):
        eff = _declared_map(inp, stage)                    # the declared map, validated exactly as the reference model does
        if not dict.__contains__(inp, "relaxable_classes_effective"):
            return eff
        g = dict.__getitem__(inp, "relaxable_classes_effective")
        from .core.types import IntegrityFailure, InvalidSubtype
        def fail(why): raise IntegrityFailure(stage, InvalidSubtype.CORRUPT, "PROFILE_CONSTRAINT", field="relaxable_classes_effective", rule=why)
        order = ["Mission", "Stabilization", "Survival", "Existential"]
        out = {r: list((g or {}).get(r, [])) for r in order}
        for r in order:
            if not set(out[r]) <= set(eff[r]): fail(f"{r}: a governed restriction never adds a class (GB §4)")
        for lo, hi in zip(order, order[1:]):
            if not set(out[lo]) <= set(out[hi]): fail(f"{lo} ⊆ {hi}")
        return out
    construction.class_map = class_map
    mod = sys.modules.get(schema.__name__.rsplit(".", 1)[0] + ".input_types")
    if mod is not None:                                    # read-time checks compiled before the delta: recompile them
        importlib.reload(mod)
    _applied = True


apply()
