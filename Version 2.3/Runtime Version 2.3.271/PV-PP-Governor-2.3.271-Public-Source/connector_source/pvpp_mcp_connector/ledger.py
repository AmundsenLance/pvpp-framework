"""The connector's dispatch ledger (Build 2.3.269, F-M16): append-only JSON lines, one file per governed unit, fsync after every row, mode 0600.
It records what this connector did with an admission, in order: OPEN (before the grant is redeemed), DISPATCHED (before the call is written to
the downstream server) and RESULT (the downstream outcome, before the Gate receipt is posted). A Beta provider reads it to answer the Gate's
RECONCILE lookup. It holds ids, a record id, a hash and a time, never arguments and never a key. A write that fails never blocks a call (the
connector fails open); the cost is that a missing DISPATCHED row makes "OPEN only" unsafe, which is a documented limit."""
import json, os, threading, time

EVENTS = ("OPEN", "DISPATCHED", "RESULT")


class Ledgers:
    def __init__(self, paths):
        self.paths = dict(paths or {})
        self._fds, self._lock = {}, threading.Lock()
        self.faults = 0

    def configured(self, unit):
        return unit in self.paths

    def write(self, unit, admission_id, event, **fields):
        """Returns True when the row is on disk. Never raises."""
        if unit not in self.paths or event not in EVENTS or not isinstance(admission_id, str) or not admission_id: return False
        row = {"admission_id": admission_id, "event": event, **{k: v for k, v in fields.items() if v is not None}, "t": time.time()}
        try:
            data = (json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n").encode()
            with self._lock:
                fd = self._fds.get(unit)
                if fd is None:
                    fd = self._fds[unit] = os.open(self.paths[unit], os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
                os.write(fd, data); os.fsync(fd)
            return True
        except (OSError, ValueError, TypeError):
            self.faults += 1
            return False
