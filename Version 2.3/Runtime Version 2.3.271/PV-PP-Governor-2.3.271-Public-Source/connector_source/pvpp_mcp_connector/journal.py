"""The connector's record: append-only JSON lines, fsync after every row. It holds hashes of arguments and Gate request ids, never the
arguments themselves and never a key."""
import json, os, threading, time


class Journal:
    def __init__(self, path, mirror=None):
        self.path, self._lock, self.mirror = path, threading.Lock(), mirror
        self.fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        self.seq = 0
        try:
            with open(path, "rb") as f:
                last = None
                for last in f: pass
            if last: self.seq = int(json.loads(last).get("seq", 0))
        except (OSError, ValueError): pass

    def next_seq(self):
        with self._lock:
            self.seq += 1
            return self.seq

    def append(self, row):
        data = (json.dumps({"t": round(time.time(), 3), **row}, sort_keys=True) + "\n").encode()
        with self._lock:
            os.write(self.fd, data); os.fsync(self.fd)
        if self.mirror is not None:
            try: self.mirror(row)
            except Exception: pass                                   # the operational log never stops the record
