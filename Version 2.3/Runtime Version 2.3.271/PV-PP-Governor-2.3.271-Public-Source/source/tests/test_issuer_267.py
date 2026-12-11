"""Build 2.3.267 controls C-ISS-SIG, C-ISS-WIN, C-ISS-BIND, C-ISS-WAIT, C-ISS-KEY for the reference issuer. Author-run, non-independent."""
import base64, os, stat, sys
import pytest
sys.path.insert(0, os.path.dirname(__file__))
import pack_harness as H                                                   # noqa: E402,F401
from pvpp_authority_ref import ReferenceIssuer, IssuerError, keygen, load_key     # noqa: E402
from pvpp_runtime.governed import verify_authority, issuer_key             # noqa: E402

EXEC = "finance-pay_invoice:0123456789abcdef:EXEC"
OTHER = "finance-pay_invoice:fedcba9876543210:EXEC"
GOOD = {EXEC, OTHER}
T = 1000.0


def make(tmp_path, governs=None, **kw):
    key = str(tmp_path / "iss.key"); keygen(key)
    iss = ReferenceIssuer("fin", key, str(tmp_path / "iss.ledger"), governs or (lambda s: s in GOOD), **kw)
    return iss, key


def current(subject=EXEC, snapshot="fin-t0", unit="fin"):
    return {"unit_id": unit, "snapshot_id": snapshot, "subject": subject, "purpose": "EXECUTE", "role": None}


def verdict(iss, rec, cur, t=T, trusted=None):
    return verify_authority(rec, iss.evidence_for(rec, t), cur, iss.trusted() if trusted is None else trusted, t)


# ------------------------------------------------------------------------------------------------------------------ C-ISS-SIG
def test_sig_a_signed_record_verifies(tmp_path):
    iss, _ = make(tmp_path)
    (rec,) = iss.records("ENTRY", EXEC, "fin", "fin-t0", None, T)
    assert verdict(iss, rec, current())["status"] == "VALID"
    assert rec["issuer_id"] in iss.trusted() and rec["subject_ref"] == EXEC and rec["purpose"] == "EXECUTE"

@pytest.mark.parametrize("field,value", [("unit_id", "com"), ("valid_until", 9e9), ("subject_ref", OTHER), ("decision_snapshot_id", "fin-t9"),
                                          ("record_id", "R-x"), ("purpose", "READ")])
def test_sig_a_tampered_field_fails_the_signature(tmp_path, field, value):
    iss, _ = make(tmp_path)
    (rec,) = iss.records("ENTRY", EXEC, "fin", "fin-t0", None, T)
    v = verdict(iss, {**rec, field: value}, current())
    assert v["status"] == "INVALID" and v["reasons"] in (["FABRICATED"], ["SCOPE_MISMATCH"]), v

def test_sig_wrong_key_and_unsigned_are_refused(tmp_path):
    iss, _ = make(tmp_path)
    (rec,) = iss.records("ENTRY", EXEC, "fin", "fin-t0", None, T)
    other = {rec["issuer_id"]: issuer_key(9).public_b64}
    assert verdict(iss, rec, current(), trusted=other)["reasons"] == ["FABRICATED"]
    assert verdict(iss, {k: v for k, v in rec.items() if k != "signature"}, current())["reasons"] == ["MALFORMED"]
    assert verdict(iss, rec, current(), trusted={})["reasons"] == ["ISSUER_STANDING_NOT_ESTABLISHED"]


# ------------------------------------------------------------------------------------------------------------------ C-ISS-WIN
def test_win_window_is_bound_to_the_sample_clock(tmp_path):
    iss, _ = make(tmp_path)
    (rec,) = iss.records("ENTRY", EXEC, "fin", "fin-t0", None, T)
    assert (rec["valid_from"], rec["valid_until"]) == (T - 5, T + 300)
    assert verdict(iss, rec, current(), t=T - 6)["reasons"] == ["NOT_YET_VALID"]
    assert verdict(iss, rec, current(), t=T - 5)["status"] == "VALID"
    assert verdict(iss, rec, current(), t=T + 300)["status"] == "VALID"
    assert verdict(iss, rec, current(), t=T + 301)["reasons"] == ["EXPIRED"]

def test_win_a_repeat_call_returns_the_same_record_not_a_longer_one(tmp_path):
    iss, _ = make(tmp_path)
    (a,) = iss.records("ENTRY", EXEC, "fin", "fin-t0", None, T)
    (b,) = iss.records("ENTRY", EXEC, "fin", "fin-t0", None, T + 250)
    assert a == b                                           # no extension of the window by asking again; also replay-stable (V12)

def test_win_window_survives_a_restart_of_the_issuer(tmp_path):
    iss, key = make(tmp_path)
    (a,) = iss.records("ENTRY", EXEC, "fin", "fin-t0", None, T)
    iss2 = ReferenceIssuer("fin", key, str(tmp_path / "iss.ledger"), lambda s: s in GOOD)
    (b,) = iss2.records("ENTRY", EXEC, "fin", "fin-t0", None, T + 100)
    assert a == b

@pytest.mark.parametrize("t", [True, "1000", None, float("nan"), float("inf"), -1e300 * 10])
def test_win_an_invalid_clock_gets_no_record(tmp_path, t):
    iss, _ = make(tmp_path)
    assert iss.records("ENTRY", EXEC, "fin", "fin-t0", None, t) == []


# ------------------------------------------------------------------------------------------------------------------ C-ISS-BIND
def test_bind_a_record_does_not_transfer(tmp_path):
    iss, _ = make(tmp_path)
    (rec,) = iss.records("ENTRY", EXEC, "fin", "fin-t0", None, T)
    for cur, why in ((current(unit="com"), "unit"), (current(snapshot="fin-t1"), "snapshot"), (current(subject=OTHER), "subject")):
        assert verdict(iss, rec, cur)["reasons"] == ["SCOPE_MISMATCH"], why

def test_bind_a_request_for_another_unit_gets_no_record(tmp_path):
    iss, _ = make(tmp_path)
    assert iss.records("ENTRY", EXEC, "com", "com-t0", None, T) == []

def test_bind_a_second_subject_for_one_decision_gets_no_record(tmp_path):
    iss, _ = make(tmp_path)
    assert len(iss.records("ENTRY", EXEC, "fin", "fin-t0", None, T)) == 1
    assert iss.records("ENTRY", OTHER, "fin", "fin-t0", None, T) == []
    assert iss.last_refusal == "SECOND_SUBJECT_FOR_DECISION"
    assert len(iss.records("ENTRY", OTHER, "fin", "fin-t1", None, T)) == 1      # another decision is independent

def test_bind_a_scope_request_without_a_snapshot_gets_no_record(tmp_path):
    iss, _ = make(tmp_path)
    assert iss.records("ENTRY", EXEC, "fin", None, "scope-1", T) == [] and iss.records("ENTRY", EXEC, "fin", "", None, T) == []

def test_bind_evidence_is_given_only_for_a_record_the_issuer_signed(tmp_path):
    iss, _ = make(tmp_path)
    (rec,) = iss.records("ENTRY", EXEC, "fin", "fin-t0", None, T)
    forged = {**rec, "valid_until": rec["valid_until"] + 1000}
    assert iss.evidence_for(rec, T)["issuer_standing"] == "ESTABLISHED"
    assert iss.evidence_for(forged, T)["issuer_standing"] != "ESTABLISHED"


# ------------------------------------------------------------------------------------------------------------------ C-ISS-WAIT
@pytest.mark.parametrize("subject", ["WAIT", "", None, 5, "finance-pay_invoice:0123456789abcdef", "x:EXEC", "a:b:c:EXEC",
                                     "finance-pay_invoice:aaaaaaaaaaaaaaaa:EXEC"])
def test_wait_and_unknown_subjects_get_no_record(tmp_path, subject):
    iss, _ = make(tmp_path)
    assert iss.records("ENTRY", subject, "fin", "fin-t0", None, T) == []

def test_wait_a_subject_the_pack_does_not_govern_gets_no_record_even_if_well_formed(tmp_path):
    iss, _ = make(tmp_path, governs=lambda s: False)
    assert iss.records("ENTRY", EXEC, "fin", "fin-t0", None, T) == [] and iss.last_refusal == "SUBJECT_NOT_GOVERNED"

def test_wait_a_failing_governs_check_gets_no_record(tmp_path):
    def boom(s): raise RuntimeError("lookup failed")
    iss, _ = make(tmp_path, governs=boom)
    assert iss.records("ENTRY", EXEC, "fin", "fin-t0", None, T) == [] and iss.last_refusal == "SUBJECT_CHECK_FAILED"


# ------------------------------------------------------------------------------------------------------------------ C-ISS-KEY
def test_key_file_is_created_owner_only_and_never_overwritten(tmp_path):
    p = str(tmp_path / "k"); pub = keygen(p)
    assert stat.S_IMODE(os.stat(p).st_mode) == 0o600 and isinstance(pub, str)
    with pytest.raises(IssuerError): keygen(p)

@pytest.mark.parametrize("how", ["missing", "group_readable", "world_readable", "wrong_length", "not_base64", "directory", "empty"])
def test_key_a_bad_key_file_stops_the_issuer_at_start(tmp_path, how):
    p = str(tmp_path / "k")
    if how == "directory": os.mkdir(p)
    elif how != "missing":
        keygen(p)
        if how == "group_readable": os.chmod(p, 0o640)
        elif how == "world_readable": os.chmod(p, 0o604)
        elif how == "wrong_length": open(p, "w").write(base64.b64encode(b"short").decode())
        elif how == "not_base64": open(p, "w").write("!!!not base64!!!")
        elif how == "empty": open(p, "w").write("")
    with pytest.raises(IssuerError): load_key(p)
    with pytest.raises(IssuerError): ReferenceIssuer("fin", p, str(tmp_path / "l"), lambda s: True)

@pytest.mark.parametrize("damage", ["deleted", "replaced", "loosened"])
def test_key_a_key_file_that_goes_bad_while_running_stops_signing(tmp_path, damage):
    iss, key = make(tmp_path)
    assert len(iss.records("ENTRY", EXEC, "fin", "fin-t0", None, T)) == 1
    if damage == "deleted": os.remove(key)
    elif damage == "replaced": os.remove(key); keygen(key)
    else: os.chmod(key, 0o644)
    assert iss.records("ENTRY", OTHER, "fin", "fin-t1", None, T) == [] and iss.last_refusal == "KEY_FILE_CHANGED"

def test_key_the_private_key_never_appears_in_the_ledger_or_refusals(tmp_path):
    iss, key = make(tmp_path)
    secret = open(key).read().strip()
    iss.records("ENTRY", EXEC, "fin", "fin-t0", None, T); iss.records("ENTRY", "WAIT", "fin", "fin-t0", None, T)
    blob = b"".join(open(os.path.join(tmp_path, n), "rb").read() for n in os.listdir(tmp_path) if n != "iss.key")
    assert secret.encode() not in blob and secret not in repr(iss) and secret not in str(iss.last_refusal)
    assert base64.b64decode(secret) not in blob
