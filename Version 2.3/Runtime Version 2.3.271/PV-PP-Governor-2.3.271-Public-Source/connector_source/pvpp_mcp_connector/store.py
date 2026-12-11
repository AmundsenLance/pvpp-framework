"""The connector's small durable state: per unit, the sync revision and the one open admission (if any). Written atomically with fsync, mode 0600."""
import json, os, threading


class State:
    def __init__(self, path):
        self.path, self.lock = path, threading.RLock()
        self.data = {"version": 1, "units": {}}
        try:
            with open(path) as f: d = json.load(f)
            if isinstance(d, dict) and isinstance(d.get("units"), dict): self.data = d
        except FileNotFoundError: pass
        except (OSError, ValueError): self.data = {"version": 1, "units": {}, "unreadable": True}

    def unit(self, name):
        with self.lock:
            return self.data["units"].setdefault(name, {"sync_revision": 0, "open": None})

    def save(self):
        with self.lock:
            tmp = self.path + ".tmp"
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            try:
                os.write(fd, json.dumps(self.data, sort_keys=True).encode()); os.fsync(fd)
            finally: os.close(fd)
            os.replace(tmp, self.path)
