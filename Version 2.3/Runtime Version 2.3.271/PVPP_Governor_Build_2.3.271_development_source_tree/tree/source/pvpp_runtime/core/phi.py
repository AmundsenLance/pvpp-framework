"""Pressure Field Operator Φ v0.8 — domain-local severity class (§6)."""
from .common import req as _req
from .common import strict
from .types import (Severity, IntegrityFailure, InvalidSubtype, PressureSeverityProfile, num, cite)


@cite("Φ v0.8 §§2, 4, 6")
def phi(inp: dict) -> dict:
    """Severity class per eligible domain from φ_d and the domain's own threshold triple. No cross-domain
    comparison, no maximum. Raw memory is never read (§2): any supplied raw_memory is ignored."""
    inp = strict(inp, "PHI")
    sev = {}
    for d in inp["domains"]:
        did, prof = d["id"], d["profile"]                            # null: no declared profile
        if prof is None:
            sev[did] = Severity.NOT_DECLARED.value
            continue
        if not prof["rev_ok"]:
            raise IntegrityFailure("PHI", InvalidSubtype.STALE_REVISION, "STALE_THRESHOLD_PROFILE", domain=did)
        if not prof["snapshot_ok"] or prof["domain_ref"] != did:
            raise IntegrityFailure("PHI", InvalidSubtype.CORRUPT, "PROFILE_BINDING", domain=did)
        p = PressureSeverityProfile(prof["profile_id"], prof["revision"], prof["domain_ref"], prof["unit"],
                                    prof["tau_Stab"], prof["tau_S"], prof["tau_X"])
        if _req(d, "evidence", "PHI") != "OK":
            sev[did] = Severity.UNRESOLVED.value
            continue
        x = num(d["phi"])
        sev[did] = (Severity.EXISTENTIAL if x >= p.tau_x else Severity.SURVIVAL if x >= p.tau_s
                    else Severity.STABILIZATION if x >= p.tau_stab else Severity.NONE).value
    return {"severity": sev, "raw_memory_read": False}
