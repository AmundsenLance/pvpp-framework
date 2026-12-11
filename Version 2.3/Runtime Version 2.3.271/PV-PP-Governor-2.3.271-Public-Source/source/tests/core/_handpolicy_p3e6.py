"""Input discipline (P3E3-04): every field an operator reads is REQUIRED unless listed here as OWNER_OPTIONAL, with the
owner text that says what its absence means. Patterns are matched against the field path inside the operator's input
('*' matches any key; '[]' marks a list element). A REQUIRED field may be stated as null or empty where that is its
meaning; it may never be absent. Nothing else defaults. Fault cases are stated as semantic values in the fixture."""
from .common import OWNER_OPTIONAL

OWNER_OPTIONAL.update({
    "H": {
        "domains[].requalification":
            "H v1.9 §5: a revised threshold is usable only after requalification on a new observation; no requalification "
            "record means none was made (result: STALE_THRESHOLD_REVISION, never a favourable outcome)",
    },
    "PROJECTION": {
        "gb.planning_floor.*":
            "Governance Binding v0.1 §4: a planning-depth floor exists only for a regime the deployment restricts; "
            "absent, the declared depth stands (MODEL profile: no restriction)",
        "gb.comp_limit.*":
            "Governance Binding v0.1 §4 rule 7: a computational limit exists only where the deployment imposes one; "
            "absent, projection is computed to L_P",
        "required_branches.*":
            "Projection v1.3 §6 item 4: an omission is ESTABLISHED only on positive evidence that a branch is required; "
            "no such evidence for a candidate means no established omission can be found (never that branches are complete)",
        "raw.*.*.breach_reversibility.*":
            "Projection v1.3 §9: breach reversibility is taken from qualified evidence, else from an in-scope invariant "
            "default, else UNRESOLVED; absent evidence falls through to the next source, never to REVERSIBLE",
        "domains_meta.*.default_breach_reversibility":
            "Symbol Table §4B: default_breach_reversibility is an optional Domain_t attribute; absent, an unevidenced breach is "
            "UNRESOLVED (never REVERSIBLE). The Domain_t record itself is read only by presence test for these two attributes",
        "domains_meta.*.irreversibility_invariant_in_scope":
            "Symbol Table §4B: the invariance scope of default_breach_reversibility is optional; absent, the default is not used",
        "compressed.*":
            "Projection v1.3 §12: compression is declared and recorded; an undeclared candidate is projected ordinarily",
        "matched_earlier_reach":
            "Opportunity Closure v0.3 §§2, 12 (Closed = earlier minus later under a declared matched comparison): a closure "
            "result exists only against a declared matched earlier reach; absent, the branch records comparison NOT_MADE and "
            "nothing is asserted about closure (never 'no closure')",
    },
    "SIGMA": {
        "candidates[].branches.*.breach_reversibility.*":
            "Projection v1.3 §9; Symbol Table §4B: breach reversibility without qualified evidence is UNRESOLVED (owner-typed; "
            "counts against the candidate in I_pos, never as REVERSIBLE)",
        "domains_meta.*.margin_order_ref":
            "Σ v1.16 §8 step 5: no declared margin order means non-ordering",
        "override_coefficients.structure_class.*":
            "Σ v1.16 §8.1: the override is off unless declared; a domain with no declared structure class has no margin, so "
            "no step-3 edge is set aside on it",
        "override_coefficients.alpha.*":
            "Σ v1.16 §8.1 (as above): no declared α for a structure class means no override for it",
    },
})

OWNER_OPTIONAL.setdefault("R", {}).update({
    "R.breach_reversibility.*":
        "Projection v1.3 §9; Symbol Table §4B: a breach without qualified reversibility evidence is UNRESOLVED "
        "(gives BREACH_REVERSIBILITY_UNRESOLVED; never REVERSIBLE)",
})
