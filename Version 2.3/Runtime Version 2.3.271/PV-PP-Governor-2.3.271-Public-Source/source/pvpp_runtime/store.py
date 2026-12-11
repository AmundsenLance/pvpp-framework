"""SQLite persistence (Runtime spec §5): per-unit loop state after every cycle, every cycle's outcome and trace, and the
content-addressed records of the invocation log. One run per database file, identified by the run_id in `run` and recorded
for every stored cycle in `cycle_runs` (V2.3.225, RD-224-03). State index -1 is the pre-state of cycle 0. A cycle's
records, result, post-state, run record and metadata are written in one transaction (V2.3.225, RD-224-04). Cycles
rejected for a structural-invariant violation are kept in `defects` for audit; they never enter `cycles` or `state`."""
import json
import sqlite3

import hashlib

from .errors import RecordIntegrityError
from .trace import dumps, loads

SCHEMA = """
CREATE TABLE IF NOT EXISTS recovery_checkpoint (id INTEGER PRIMARY KEY CHECK(id=1), body TEXT NOT NULL, sha256 TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS run (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS blobs (sha TEXT PRIMARY KEY, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS cycles (idx INTEGER PRIMARY KEY, t TEXT NOT NULL, snapshot_id TEXT NOT NULL, outcome TEXT NOT NULL,
                                   subtype TEXT, result TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS state (idx INTEGER PRIMARY KEY, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS cycle_runs (idx INTEGER PRIMARY KEY, run_id TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS defects (seq INTEGER PRIMARY KEY AUTOINCREMENT, cycle INTEGER NOT NULL, result TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS admissions (admission_id TEXT PRIMARY KEY, unit TEXT NOT NULL, snapshot_id TEXT NOT NULL,
    episode TEXT NOT NULL, policy TEXT NOT NULL, point TEXT NOT NULL, t TEXT NOT NULL, record_id TEXT NOT NULL,
    grant_json TEXT NOT NULL, phase TEXT NOT NULL, effect_sha256 TEXT, effect_json TEXT);
CREATE TABLE IF NOT EXISTS reconciliations (seq INTEGER PRIMARY KEY AUTOINCREMENT, admission_id TEXT NOT NULL,
    status TEXT NOT NULL, basis TEXT NOT NULL, t TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS state_syncs (sync_id TEXT PRIMARY KEY, unit TEXT NOT NULL, run_id TEXT NOT NULL,
    target_cycle INTEGER NOT NULL, source_id TEXT NOT NULL, source_revision INTEGER NOT NULL, observed_at TEXT NOT NULL,
    base_state_sha256 TEXT NOT NULL, snapshot_sha256 TEXT NOT NULL, snapshot_json TEXT NOT NULL,
    admissions_json TEXT NOT NULL, request_json TEXT NOT NULL, body_sha256 TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('PENDING','APPLIED')), applied_cycle INTEGER);
"""

DEFERRED_SCHEMA = """
CREATE TABLE deferred_proposal (
    unit_id TEXT NOT NULL, proposal_id TEXT NOT NULL, principal TEXT NOT NULL, record TEXT NOT NULL,
    PRIMARY KEY (unit_id, proposal_id)
);
CREATE TABLE deferred_operation (
    unit_id TEXT NOT NULL, principal TEXT NOT NULL, operation TEXT NOT NULL, idem_key TEXT NOT NULL,
    body_sha256 TEXT NOT NULL, admitted_utc REAL NOT NULL, bucket TEXT NOT NULL, outcome TEXT NOT NULL,
    decision_id TEXT,
    PRIMARY KEY (unit_id, principal, operation, idem_key)
);
CREATE TABLE deferred_unit_config (unit_id TEXT PRIMARY KEY, record TEXT NOT NULL);
CREATE TABLE deferred_cycle (
    decision_id TEXT PRIMARY KEY, proposal_id TEXT NOT NULL UNIQUE, unit_id TEXT NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('SELECTED','ISSUED','ENTERING','RECEIPT_RECORDED',
                                         'FINALIZING_EFFECT','FINALIZING_NO_EFFECT','COMMITTED','DENIED')),
    record TEXT NOT NULL
);
CREATE UNIQUE INDEX deferred_one_active ON deferred_cycle(unit_id)
    WHERE state NOT IN ('COMMITTED','DENIED');
CREATE TABLE deferred_permit (
    permit_id TEXT PRIMARY KEY, decision_id TEXT NOT NULL UNIQUE, admission_id TEXT NOT NULL UNIQUE,
    consumed_utc REAL, redeem_attempt_id TEXT UNIQUE, record TEXT NOT NULL,
    CHECK ((consumed_utc IS NULL) = (redeem_attempt_id IS NULL))
);
CREATE TRIGGER deferred_consume_immutable BEFORE UPDATE OF consumed_utc, redeem_attempt_id ON deferred_permit
WHEN OLD.consumed_utc IS NOT NULL
BEGIN SELECT RAISE(ABORT, 'DEFERRED_PERMIT_ALREADY_CONSUMED'); END;
CREATE TRIGGER deferred_consume_requires_entry BEFORE UPDATE OF consumed_utc ON deferred_permit
WHEN NEW.consumed_utc IS NOT NULL AND NOT EXISTS
    (SELECT 1 FROM admissions WHERE admission_id=NEW.admission_id AND phase='ENTERING')
BEGIN SELECT RAISE(ABORT, 'DEFERRED_PERMIT_REQUIRES_ENTRY'); END;
CREATE TABLE deferred_authority (
    decision_id TEXT NOT NULL, checkpoint_name TEXT NOT NULL, record_id TEXT NOT NULL,
    evidence_ordinal INTEGER NOT NULL, record TEXT NOT NULL,
    PRIMARY KEY (decision_id, checkpoint_name, record_id, evidence_ordinal)
);
CREATE TABLE deferred_receipt (admission_id TEXT PRIMARY KEY, record TEXT NOT NULL);
CREATE TABLE deferred_completion (decision_id TEXT PRIMARY KEY, record TEXT NOT NULL);
"""

STORE_FORMAT_VERSION = 1


PHASES = {"RESERVED": ("ENTERING", "RECONCILED_NO_EFFECT"), "ENTERING": ("OBSERVED", "RECONCILED_EFFECT", "RECONCILED_NO_EFFECT"),
          "OBSERVED": (), "RECONCILED_EFFECT": (), "RECONCILED_NO_EFFECT": ()}


class Store:
    def __init__(self, path):
        from pathlib import Path
        import fcntl
        import os

        self.path = path
        self._deferred_transaction = False
        self._scope_depth = 0
        in_memory = path == ":memory:"
        target = None if in_memory else Path(path).resolve()
        # Cooperating openers hold the directory lock through preflight and initialization.
        # The lock creates no new file alongside an existing or refused store.
        lock = None if in_memory else os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            if lock is not None:
                fcntl.flock(lock, fcntl.LOCK_EX)
            existing = False if in_memory else self._check_store_format(target)
            if existing:
                self.db = sqlite3.connect(target.as_uri() + "?mode=rw", uri=True)
            else:
                self.db = sqlite3.connect(path if in_memory else target)
            try:
                mode = self.db.execute("PRAGMA journal_mode=DELETE").fetchone()[0]
                self.db.execute("PRAGMA synchronous=FULL")
                synchronous = self.db.execute("PRAGMA synchronous").fetchone()[0]
                if mode != ("memory" if in_memory else "delete") or synchronous != 2:
                    raise ValueError("STORE_DURABILITY_UNAVAILABLE")
                if not existing:
                    # Publish schema and marker together. SQLite rolls back an
                    # interrupted initialization instead of accepting a partial format.
                    self.db.executescript(
                        "BEGIN IMMEDIATE;\n" + SCHEMA + DEFERRED_SCHEMA +
                        f"INSERT INTO run VALUES ('store_format_version', '{STORE_FORMAT_VERSION}');\nCOMMIT;"
                    )
            except BaseException:
                self.db.close()
                raise
        finally:
            if lock is not None:
                os.close(lock)

    def _check_store_format(self, target):
        from contextlib import closing

        sidecars = {suffix for suffix in ("-journal", "-wal", "-shm")
                    if target.with_name(target.name + suffix).exists()}
        if not target.exists():
            if sidecars:
                raise ValueError("STORE_FORMAT_UNESTABLISHED")
            return False
        if not target.is_file() or target.stat().st_size == 0:
            raise ValueError("STORE_FORMAT_UNESTABLISHED")
        # DELETE-mode stores cannot use WAL sidecars. Immutable read-only access
        # prevents SQLite from creating sidecars or recovering the file on preflight.
        if sidecars.intersection({"-wal", "-shm"}):
            raise ValueError("STORE_FORMAT_UNSUPPORTED")
        try:
            with closing(sqlite3.connect(target.as_uri() + "?mode=ro&immutable=1", uri=True)) as probe:
                table = probe.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='run'").fetchone()
                row = None if table is None else probe.execute(
                    "SELECT value FROM run WHERE key='store_format_version'").fetchone()
        except sqlite3.Error as exc:
            raise ValueError("STORE_FORMAT_UNSUPPORTED") from exc
        if row is None:
            raise ValueError("LEGACY_STORE_FORMAT_UNSUPPORTED")
        if row[0] != str(STORE_FORMAT_VERSION):
            raise ValueError("STORE_FORMAT_UNSUPPORTED")
        return True

    def transaction(self):
        """Own the outer transaction for one deferred operation."""
        from contextlib import contextmanager

        @contextmanager
        def owned():
            if self._deferred_transaction or self.db.in_transaction:
                raise ValueError("DEFERRED_TRANSACTION_REENTRY")
            self.db.execute("BEGIN IMMEDIATE")
            self._deferred_transaction = True
            try:
                yield
                if not self.db.in_transaction:
                    raise RuntimeError("DEFERRED_TRANSACTION_LOST")
                self.db.execute("COMMIT")
            except BaseException:
                if self.db.in_transaction:
                    self.db.execute("ROLLBACK")
                raise
            finally:
                self._deferred_transaction = False

        return owned()

    def _write_scope(self):
        """Preserve standalone commits; use an isolated savepoint in deferred scope."""
        from contextlib import contextmanager

        @contextmanager
        def write():
            if not self._deferred_transaction:
                with self.db:
                    yield
                return
            if not self.db.in_transaction:
                raise RuntimeError("DEFERRED_TRANSACTION_LOST")
            self._scope_depth += 1
            name = f"pvpp_writer_{self._scope_depth}"
            try:
                self.db.execute(f"SAVEPOINT {name}")
                try:
                    yield
                except BaseException:
                    self.db.execute(f"ROLLBACK TO {name}")
                    raise
                finally:
                    self.db.execute(f"RELEASE {name}")
            finally:
                self._scope_depth -= 1

        return write()

    def checkpoint(self):
        row = self.db.execute("SELECT body,sha256 FROM recovery_checkpoint WHERE id=1").fetchone()
        if row is None: return None
        actual = hashlib.sha256(row[0].encode("utf-8")).hexdigest()
        if actual != row[1]: raise RecordIntegrityError(row[1], actual)
        return loads(row[0])

    def put_checkpoint(self, record):
        body = dumps(record)
        with self._write_scope():
            self.db.execute("INSERT INTO recovery_checkpoint VALUES (1,?,?)",
                            (body, hashlib.sha256(body.encode("utf-8")).hexdigest()))

    # run metadata
    def set_meta(self, **kv):
        with self._write_scope():
            for k, v in kv.items():
                self.db.execute("INSERT OR REPLACE INTO run VALUES (?, ?)", (k, dumps(v)))

    def meta(self, key, default=None):
        row = self.db.execute("SELECT value FROM run WHERE key = ?", (key,)).fetchone()
        return loads(row[0]) if row else default

    # content-addressed records
    def put_blobs(self, blobs):
        with self._write_scope():
            self.db.executemany("INSERT OR IGNORE INTO blobs VALUES (?, ?)", list(blobs.items()))

    def blob(self, sha):
        """The record stored under reference `sha`, only if the SHA-256 of its canonical body equals the reference
        (content addressing; T220-01). A mismatch raises RecordIntegrityError and the record is not returned."""
        row = self.db.execute("SELECT body FROM blobs WHERE sha = ?", (sha,)).fetchone()
        if row is None: raise KeyError(sha)
        obj = loads(row[0])
        actual = hashlib.sha256(dumps(obj).encode("utf-8")).hexdigest()
        if actual != sha: raise RecordIntegrityError(sha, actual)
        return obj

    # cycles and state
    def commit_cycle(self, idx, result, state, blobs, run_id=None, meta=None, state_sync_id=None):
        """Step 11's write, in one transaction: the cycle's records, its result, the post-state, the cycle's run record and
        the run metadata. On any failure nothing is written (V2.3.225, RD-224-04)."""
        with self._write_scope():
            pending_sync = self.db.execute("SELECT sync_id FROM state_syncs WHERE status='PENDING' AND target_cycle=?",
                                           (idx,)).fetchone()
            if pending_sync is not None and pending_sync[0] != state_sync_id:
                raise ValueError("cycle commit must consume its pending host state synchronization")
            if state_sync_id is not None:
                cur = self.db.execute("UPDATE state_syncs SET status='APPLIED', applied_cycle=? "
                                      "WHERE sync_id=? AND status='PENDING' AND target_cycle=?",
                                      (idx, state_sync_id, idx))
                if cur.rowcount != 1:
                    raise ValueError("host state synchronization is absent, already consumed, or targets another cycle")
            self.db.executemany("INSERT OR IGNORE INTO blobs VALUES (?, ?)", list(blobs.items()))
            self.db.execute("INSERT OR REPLACE INTO cycles VALUES (?, ?, ?, ?, ?, ?)",
                            (idx, json.dumps(str(result["t"])), result["snapshot_id"], result["outcome"], result["subtype"],
                             dumps(result)))
            self.db.execute("INSERT OR REPLACE INTO state VALUES (?, ?)", (idx, dumps(state)))
            if run_id is not None:
                self.db.execute("INSERT OR REPLACE INTO cycle_runs VALUES (?, ?)", (idx, run_id))
            self.db.execute("DELETE FROM recovery_checkpoint WHERE id=1")
            for k, v in (meta or {}).items():
                self.db.execute("INSERT OR REPLACE INTO run VALUES (?, ?)", (k, dumps(v)))

    def put_cycle(self, idx, result, state, blobs):
        self.commit_cycle(idx, result, state, blobs)

    def cycle_run(self, idx):
        """The run a stored cycle belongs to, or None for a store written before V2.3.225."""
        row = self.db.execute("SELECT run_id FROM cycle_runs WHERE idx = ?", (idx,)).fetchone()
        return row[0] if row else None

    def reset_run(self, entry):
        """Remove the stored run (cycles, states, run records, defects, and every metadata key but the overwrite log) and
        log the overwrite, in one transaction (V2.3.225, RD-224-03). Records stay: they are content-addressed. The
        admission journal is never reset; the caller refuses an overwrite when there is one."""
        if self._deferred_transaction:
            raise ValueError("RESET_DURING_DEFERRED_TRANSACTION")
        log = self.meta("overwrites", []) + [entry]
        with self._write_scope():
            for table in ("cycles", "state", "cycle_runs", "defects", "state_syncs"):
                self.db.execute(f"DELETE FROM {table}")
            self.db.execute("DELETE FROM run WHERE key NOT IN ('overwrites', 'store_format_version')")
            self.db.execute("INSERT OR REPLACE INTO run VALUES (?, ?)", ("overwrites", dumps(log)))

    def has_admissions(self):
        return self.db.execute("SELECT 1 FROM admissions LIMIT 1").fetchone() is not None

    def cycle_for_snapshot(self, snapshot_id):
        row = self.db.execute("SELECT idx FROM cycles WHERE snapshot_id=?", (snapshot_id,)).fetchone()
        return row[0] if row else None

    # governed host-authoritative Layer 1 state synchronization
    def state_sync(self, sync_id):
        row = self.db.execute("SELECT sync_id,unit,run_id,target_cycle,source_id,source_revision,observed_at,"
                              "base_state_sha256,snapshot_sha256,snapshot_json,admissions_json,request_json,"
                              "body_sha256,status,applied_cycle FROM state_syncs WHERE sync_id=?", (sync_id,)).fetchone()
        if row is None: return None
        snapshot = loads(row[9]); admissions = loads(row[10]); request = loads(row[11])
        actual_snapshot = hashlib.sha256(dumps(snapshot).encode("utf-8")).hexdigest()
        if actual_snapshot != row[8]: raise RecordIntegrityError(row[8], actual_snapshot)
        body = {"sync_id":row[0],"unit":row[1],"run_id":row[2],"target_cycle":row[3],"source_id":row[4],
                "source_revision":row[5],"observed_at":loads(row[6]),"base_state_sha256":row[7],
                "snapshot_sha256":row[8],"snapshot":snapshot,"admission_ids":admissions,"request":request}
        actual_body = hashlib.sha256(dumps(body).encode("utf-8")).hexdigest()
        if actual_body != row[12]: raise RecordIntegrityError(row[12], actual_body)
        body.update(status=row[13], applied_cycle=row[14])
        return body

    def stage_state_sync(self, record):
        """Durably stage one complete host state snapshot; identical sync ids are idempotent."""
        existing = self.state_sync(record["sync_id"])
        if existing is not None:
            if existing["request"] != record["request"]:
                raise ValueError("synchronization id was already used for a different host state snapshot")
            return existing
        with self._write_scope():
            if self.db.execute("SELECT 1 FROM state_syncs WHERE status='PENDING' LIMIT 1").fetchone():
                raise ValueError("a host state synchronization is already pending")
            prior = self.db.execute("SELECT MAX(source_revision) FROM state_syncs WHERE source_id=?",
                                    (record["source_id"],)).fetchone()[0]
            if prior is not None and record["source_revision"] <= prior:
                raise ValueError("host source revision must increase monotonically")
            body = {k:record[k] for k in ("sync_id","unit","run_id","target_cycle","source_id","source_revision",
                                          "observed_at","base_state_sha256","snapshot_sha256","snapshot",
                                          "admission_ids","request")}
            body_sha = hashlib.sha256(dumps(body).encode("utf-8")).hexdigest()
            self.db.execute("INSERT INTO state_syncs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,'PENDING',NULL)",
                            (record["sync_id"],record["unit"],record["run_id"],record["target_cycle"],
                             record["source_id"],record["source_revision"],dumps(record["observed_at"]),
                             record["base_state_sha256"],record["snapshot_sha256"],dumps(record["snapshot"]),
                             dumps(record["admission_ids"]),dumps(record["request"]),body_sha))
        return self.state_sync(record["sync_id"])

    def pending_state_sync(self, target_cycle=None):
        row = self.db.execute("SELECT sync_id,target_cycle FROM state_syncs WHERE status='PENDING' ORDER BY rowid LIMIT 1").fetchone()
        if row is None: return None
        if target_cycle is not None and row[1] != target_cycle:
            raise ValueError("pending host state synchronization targets a different cycle")
        return self.state_sync(row[0])

    def state_syncs(self):
        return [self.state_sync(r[0]) for r in self.db.execute("SELECT sync_id FROM state_syncs ORDER BY rowid")]

    def put_state(self, idx, state):
        with self._write_scope():
            self.db.execute("INSERT OR REPLACE INTO state VALUES (?, ?)", (idx, dumps(state)))

    def put_defect(self, idx, result, blobs):
        if not self._deferred_transaction:
            self.put_blobs(blobs)
        with self._write_scope():
            if self._deferred_transaction:
                self.put_blobs(blobs)
            self.db.execute("INSERT INTO defects (cycle, result) VALUES (?, ?)", (idx, dumps(result)))

    def defects(self):
        return [{"cycle": c, "result": loads(r)} for c, r in self.db.execute("SELECT cycle, result FROM defects ORDER BY seq")]

    # admission journal (GOVERNED; V2.2.179 phases: RESERVED → ENTERING → OBSERVED, or reconciled)
    def put_admission(self, a):
        with self._write_scope():
            self.db.execute("INSERT INTO admissions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL)",
                            (a["admission_id"], a["unit"], a["snapshot_id"], a["episode"], a["policy"], a["point"],
                             json.dumps(str(a["t"])), a["record_id"], dumps(a["grant"]), a["phase"]))

    def enter(self, admission_id, effect, effect_sha256):
        """RESERVED → ENTERING, recording the intended effect (content and digest) in the same transaction, before the
        provider is called (T222-02). An admission is used for one effect."""
        with self._write_scope():
            cur = self.db.execute("UPDATE admissions SET phase = 'ENTERING', effect_sha256 = ?, effect_json = ? "
                                  "WHERE admission_id = ? AND phase = 'RESERVED'", (effect_sha256, dumps(effect), admission_id))
            if cur.rowcount != 1:
                raise ValueError(f"admission {admission_id} is not RESERVED: it cannot be used for an effect")

    def set_phase(self, admission_id, phase):
        """Move an admission forward; the journal never moves back (a possibly executed effect is never unmarked)."""
        row = self.db.execute("SELECT phase FROM admissions WHERE admission_id = ?", (admission_id,)).fetchone()
        if row is None: raise KeyError(admission_id)
        if phase not in PHASES[row[0]]:
            raise ValueError(f"admission {admission_id}: {row[0]} → {phase} is not a journal transition")
        with self._write_scope():
            self.db.execute("UPDATE admissions SET phase = ? WHERE admission_id = ? AND phase = ?", (phase, admission_id, row[0]))

    def _adm(self, r):
        return {"admission_id": r[0], "unit": r[1], "snapshot_id": r[2], "episode": r[3], "policy": r[4], "point": r[5],
                "t": json.loads(r[6]), "record_id": r[7], "grant": loads(r[8]), "phase": r[9], "effect_sha256": r[10],
                "effect": loads(r[11]) if r[11] is not None else None}

    def admission(self, admission_id):
        r = self.db.execute("SELECT * FROM admissions WHERE admission_id = ?", (admission_id,)).fetchone()
        return self._adm(r) if r else None

    def admissions(self):
        return [self._adm(r) for r in self.db.execute("SELECT * FROM admissions ORDER BY rowid")]

    def put_reconciliation(self, admission_id, status, basis, t):
        with self._write_scope():
            self.db.execute("INSERT INTO reconciliations (admission_id, status, basis, t) VALUES (?, ?, ?, ?)",
                            (admission_id, status, basis, json.dumps(str(t))))

    def settle(self, admission_id, phase, basis, t):
        """Reconciliation's write: the admission's settled phase and its reconciliation row, in one transaction
        (V2.3.225, RD-224-06). On any failure neither is written."""
        row = self.db.execute("SELECT phase FROM admissions WHERE admission_id = ?", (admission_id,)).fetchone()
        if row is None: raise KeyError(admission_id)
        if phase not in PHASES[row[0]]:
            raise ValueError(f"admission {admission_id}: {row[0]} → {phase} is not a journal transition")
        with self._write_scope():
            cur = self.db.execute("UPDATE admissions SET phase = ? WHERE admission_id = ? AND phase = ?",
                                  (phase, admission_id, row[0]))
            if cur.rowcount != 1:
                raise ValueError(f"admission {admission_id} changed phase during reconciliation")
            self.db.execute("INSERT INTO reconciliations (admission_id, status, basis, t) VALUES (?, ?, ?, ?)",
                            (admission_id, phase, basis, json.dumps(str(t))))

    def has_reconciliation(self, admission_id):
        return self.db.execute("SELECT 1 FROM reconciliations WHERE admission_id = ? LIMIT 1",
                               (admission_id,)).fetchone() is not None

    def reconciliations(self):
        return [{"admission_id": a, "status": s, "basis": b, "t": json.loads(t)}
                for a, s, b, t in self.db.execute("SELECT admission_id, status, basis, t FROM reconciliations ORDER BY seq")]

    def cycle(self, idx):
        row = self.db.execute("SELECT result FROM cycles WHERE idx = ?", (idx,)).fetchone()
        if row is None: raise KeyError(idx)
        return loads(row[0])

    def last_index(self):
        row = self.db.execute("SELECT MAX(idx) FROM cycles").fetchone()
        return row[0]

    def state(self, idx):
        row = self.db.execute("SELECT body FROM state WHERE idx = ?", (idx,)).fetchone()
        if row is None: raise KeyError(idx)
        return loads(row[0])

    def get_operation(self, unit_id, principal, operation, key, *, admitted_utc=None):
        if key is not None:
            row = self.db.execute(
                "SELECT body_sha256,outcome FROM deferred_operation "
                "WHERE unit_id=? AND principal=? AND operation=? AND idem_key=?",
                (unit_id, principal, operation, key),
            ).fetchone()
            return None if row is None else {"body_sha256": row[0], "outcome": loads(row[1])}
        IDEMPOTENCY_COMMON_ROWS = 3584
        IDEMPOTENCY_RECEIPT_RESERVE = 128
        IDEMPOTENCY_RECONCILE_RESERVE = 128
        IDEMPOTENCY_STATE_SYNC_RESERVE = 128
        IDEMPOTENCY_ISSUE_REDEEM_RESERVE = 128
        IDEMPOTENCY_MAX_ROWS = 4096
        reserves = {"RECEIPT": IDEMPOTENCY_RECEIPT_RESERVE,
                    "RECONCILE": IDEMPOTENCY_RECONCILE_RESERVE,
                    "STATE-SYNC": IDEMPOTENCY_STATE_SYNC_RESERVE,
                    "ISSUE/REDEEM": IDEMPOTENCY_ISSUE_REDEEM_RESERVE}
        cutoff = admitted_utc - 86400
        active = self.db.execute(
            "SELECT bucket,count(*) FROM deferred_operation o WHERE unit_id=? AND "
            "(admitted_utc>=? OR EXISTS (SELECT 1 FROM deferred_cycle c WHERE c.decision_id=o.decision_id "
            "AND c.state NOT IN ('COMMITTED','DENIED'))) GROUP BY bucket",
            (unit_id, cutoff),
        ).fetchall()
        counts = dict(active)
        if sum(counts.values()) >= IDEMPOTENCY_MAX_ROWS:
            return None
        pool = "ISSUE/REDEEM" if operation in {"ISSUE","REDEEM"} else operation
        if pool in reserves and counts.get(pool, 0) < reserves[pool]:
            return pool
        return "COMMON" if counts.get("COMMON", 0) < IDEMPOTENCY_COMMON_ROWS else None

    def put_operation(self, ref, bucket, outcome, decision_id=None):
        with self._write_scope():
            self.db.execute(
                "DELETE FROM deferred_operation WHERE unit_id=? AND admitted_utc<? AND NOT EXISTS "
                "(SELECT 1 FROM deferred_cycle c WHERE c.decision_id=deferred_operation.decision_id "
                "AND c.state NOT IN ('COMMITTED','DENIED'))",
                (ref["unit_id"], ref["admitted_utc"] - 86400),
            )
            self.db.execute(
                "DELETE FROM deferred_proposal WHERE unit_id=? AND json_extract(record, '$.admitted_utc')<? "
                "AND NOT EXISTS (SELECT 1 FROM deferred_cycle c WHERE c.proposal_id=deferred_proposal.proposal_id)",
                (ref["unit_id"], ref["admitted_utc"] - 86400),
            )
            self.db.execute("INSERT INTO deferred_operation VALUES (?,?,?,?,?,?,?,?,?)",
                            (ref["unit_id"], ref["principal"], ref["operation"], ref["idempotency_key"],
                             ref["body_sha256"], ref["admitted_utc"], bucket, dumps(outcome), decision_id))

    def put_proposal(self, record):
        with self._write_scope():
            self.db.execute("INSERT INTO deferred_proposal VALUES (?,?,?,?)",
                            (record["unit_id"],record["proposal_id"],record["principal"],dumps(record)))

    def get_proposal(self, unit_id, proposal_id):
        row = self.db.execute("SELECT record FROM deferred_proposal WHERE unit_id=? AND proposal_id=?",
                              (unit_id,proposal_id)).fetchone()
        return None if row is None else loads(row[0])

    def find_proposal(self, unit_id, arguments_sha256):
        """Read-only lookup (build 2.3.266, IR-1b): the latest recorded proposal of this unit whose arguments hash equals the
        given 64-hex digest or begins with the given 16-or-more-hex prefix. Returns the proposal as the adapter hook sees it
        (no admission time), or None. Never writes."""
        h = arguments_sha256
        if type(h) is not str or len(h) < 16 or any(c not in "0123456789abcdef" for c in h):
            return None
        row = self.db.execute("SELECT record FROM deferred_proposal WHERE unit_id=? "
                              "AND substr(json_extract(record, '$.arguments_sha256'), 1, ?)=? ORDER BY rowid DESC LIMIT 1",
                              (unit_id, len(h), h)).fetchone()
        if row is None: return None
        r = loads(row[0])
        return {k: r[k] for k in ("proposal_id", "principal", "action_type", "arguments", "arguments_sha256")}

    def put_unit_config(self, unit_id, record):
        with self._write_scope():
            self.db.execute("INSERT INTO deferred_unit_config VALUES (?,?) "
                            "ON CONFLICT(unit_id) DO UPDATE SET record=excluded.record", (unit_id,dumps(record)))

    def put_deferred_cycle(self, record, *, previous=None):
        with self._write_scope():
            if previous is None:
                self.db.execute("INSERT INTO deferred_cycle VALUES (?,?,?,?,?)",
                                (record["decision_id"],record["proposal_id"],record["unit_id"],
                                 record["state"],dumps(record)))
            else:
                row = self.db.execute("UPDATE deferred_cycle SET state=?,record=? WHERE decision_id=? AND state=?",
                                      (record["state"],dumps(record),record["decision_id"],previous))
                if row.rowcount != 1:
                    raise ValueError("DEFERRED_STATE_CHANGED")

    def get_deferred_cycle(self, *, decision_id=None, proposal_id=None, unit_id=None, admission_id=None):
        if decision_id is not None:
            row = self.db.execute("SELECT record FROM deferred_cycle WHERE decision_id=?",(decision_id,)).fetchone()
        elif admission_id is not None:
            row = self.db.execute("SELECT record FROM deferred_cycle WHERE json_extract(record, '$.admission_id')=?",
                                  (admission_id,)).fetchone()
        elif proposal_id is not None:
            row = self.db.execute("SELECT record FROM deferred_cycle WHERE proposal_id=?",(proposal_id,)).fetchone()
        else:
            row = self.db.execute("SELECT record FROM deferred_cycle WHERE unit_id=? "
                                  "AND state NOT IN ('COMMITTED','DENIED')",(unit_id,)).fetchone()
        return None if row is None else loads(row[0])

    def put_deferred_permit(self, record):
        with self._write_scope():
            self.db.execute("INSERT INTO deferred_permit VALUES (?,?,?,NULL,NULL,?)",
                            (record["permit_id"],record["decision_id"],record["admission_id"],dumps(record)))

    def get_deferred_permit(self, permit_id):
        row = self.db.execute("SELECT record,consumed_utc,redeem_attempt_id FROM deferred_permit WHERE permit_id=?",
                              (permit_id,)).fetchone()
        return None if row is None else {**loads(row[0]),"consumed_utc":row[1],"redeem_attempt_id":row[2]}

    def consume_deferred_permit(self, permit_id, consumed_utc, redeem_attempt_id):
        with self._write_scope():
            row = self.db.execute("UPDATE deferred_permit SET consumed_utc=?,redeem_attempt_id=? "
                                  "WHERE permit_id=? AND consumed_utc IS NULL",
                                  (consumed_utc,redeem_attempt_id,permit_id))
            return row.rowcount == 1

    def put_deferred_authority(self, record):
        with self._write_scope():
            self.db.execute("INSERT INTO deferred_authority VALUES (?,?,?,?,?)",
                            (record["decision_id"],record["checkpoint_name"],record["record_id"],
                             record["evidence_ordinal"],dumps(record)))

    def put_deferred_receipt(self, record):
        with self._write_scope():
            self.db.execute("INSERT INTO deferred_receipt VALUES (?,?)",(record["admission_id"],dumps(record)))

    def get_deferred_receipt(self, admission_id):
        row = self.db.execute("SELECT record FROM deferred_receipt WHERE admission_id=?",(admission_id,)).fetchone()
        return None if row is None else loads(row[0])

    def put_deferred_completion(self, record):
        with self._write_scope():
            self.db.execute("INSERT INTO deferred_completion VALUES (?,?)",(record["decision_id"],dumps(record)))

    def get_deferred_completion(self, decision_id):
        row = self.db.execute("SELECT record FROM deferred_completion WHERE decision_id=?",(decision_id,)).fetchone()
        return None if row is None else loads(row[0])

    def close(self):
        self.db.close()
