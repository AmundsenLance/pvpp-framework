"""Build 2.3.267: the reference issuer (PR-11 Beta part). EVALUATION ONLY. It is the authority the Runtime already calls:
`records`, `evidence_for`, `refresh`, `fence`. It signs one permission record per decision, only for a selected EXEC candidate
of a recorded proposal that the pack governs, with an expiry. It cannot revoke (revocation is before 1.0)."""
import hashlib
import json
import math
import os
import sqlite3
import threading
from contextlib import contextmanager

from .keys import IssuerError, load_key


def _finite(t):
    return isinstance(t, (int, float)) and not isinstance(t, bool) and math.isfinite(t)


class ReferenceIssuer:
    def __init__(self, unit, key_path, ledger_path, governs, issuer_id="ref-iss", window=300, skew=5, role="operator"):
        if not callable(governs): raise IssuerError("GOVERNS_NOT_CALLABLE")
        if not (isinstance(window, int) and window > 0 and isinstance(skew, int) and skew >= 0):
            raise IssuerError("WINDOW_INVALID")
        self.unit, self.issuer_id, self.window, self.skew, self.role = unit, issuer_id, window, skew, role
        self._key_path, self._governs = key_path, governs
        self._key = load_key(key_path)                     # raises IssuerError: the unit does not start with a bad key
        self.public_b64 = self._key.public_b64
        self._lock = threading.RLock()
        self._db = sqlite3.connect(ledger_path, check_same_thread=False, isolation_level=None)
        self._db.execute("CREATE TABLE IF NOT EXISTS issued (unit TEXT NOT NULL, snapshot TEXT NOT NULL, subject TEXT NOT NULL, "
                         "record TEXT NOT NULL, PRIMARY KEY (unit, snapshot))")
        self.last_refusal = None
        self.refusals = {}

    def __repr__(self):
        return f"<ReferenceIssuer unit={self.unit!r} issuer_id={self.issuer_id!r}>"

    def trusted(self):
        return {self.issuer_id: self.public_b64}

    # ----------------------------------------------------------------------------------------------- the authority interface
    def _no(self, code):
        self.last_refusal = code
        self.refusals[code] = self.refusals.get(code, 0) + 1
        return []

    def _key_ok(self):
        """The key file must still be the key this issuer started with (present, owner-only, same public key)."""
        try:
            return load_key(self._key_path).public_b64 == self.public_b64
        except IssuerError:
            return False

    def records(self, point, subject, unit, snapshot_id, scope_id, t):
        self.last_refusal = None
        if unit != self.unit: return self._no("UNIT_MISMATCH")
        if not (isinstance(snapshot_id, str) and snapshot_id) or scope_id is not None: return self._no("NO_DECISION_SNAPSHOT")
        if not (isinstance(subject, str) and subject.endswith(":EXEC") and len(subject.split(":")) == 3):
            return self._no("NOT_AN_EXEC_SUBJECT")
        if not _finite(t) or t < 0: return self._no("CLOCK_INVALID")
        try:
            governed = bool(self._governs(subject))
        except Exception:
            return self._no("SUBJECT_CHECK_FAILED")
        if not governed: return self._no("SUBJECT_NOT_GOVERNED")
        if not self._key_ok(): return self._no("KEY_FILE_CHANGED")
        with self._lock:
            row = self._db.execute("SELECT subject, record FROM issued WHERE unit=? AND snapshot=?", (self.unit, snapshot_id)).fetchone()
            if row is not None:
                if row[0] != subject: return self._no("SECOND_SUBJECT_FOR_DECISION")
                return [json.loads(row[1])]                      # the same record, never a longer window (V12: replay-stable)
            now = int(math.floor(t))
            rec = {"record_id": "R-" + hashlib.sha256(f"{self.unit}\0{snapshot_id}\0{subject}".encode()).hexdigest()[:24],
                   "revision": 1, "issuer_id": self.issuer_id, "issuer_authority_ref": f"registry:{self.issuer_id}",
                   "delegation_chain_ref": f"chain:root>{self.issuer_id}", "unit_id": self.unit, "role_id": self.role,
                   "decision_snapshot_id": snapshot_id, "subject_ref": subject, "purpose": "EXECUTE",
                   "valid_from": now - self.skew, "valid_until": now + self.window,
                   "revocation_ref": "none:no-revocation-in-the-beta",
                   "verifier_requirements": ["signature", "standing", "revocation"]}
            signed = self._key.sign(rec)
            self._db.execute("INSERT INTO issued VALUES (?,?,?,?)", (self.unit, snapshot_id, subject, json.dumps(signed, sort_keys=True)))
            return [signed]

    def evidence_for(self, record, t):
        """Standing and delegation are established only for a record this issuer actually signed. Revocation is never
        possible in the Beta (declared limit), so its status is CURRENT."""
        known = False
        if isinstance(record, dict) and isinstance(record.get("decision_snapshot_id"), str):
            with self._lock:
                row = self._db.execute("SELECT record FROM issued WHERE unit=? AND snapshot=?",
                                       (self.unit, record["decision_snapshot_id"])).fetchone()
            known = row is not None and json.loads(row[0]) == record
        state = "ESTABLISHED" if known else "NOT_ESTABLISHED"
        return {"issuer_standing": state, "delegation": state, "revocation": {"status": "CURRENT", "revoked_at": None}, "revision": 1}

    evidence = evidence_for

    def refresh(self):
        return None

    @contextmanager
    def fence(self):
        with self._lock:
            yield
