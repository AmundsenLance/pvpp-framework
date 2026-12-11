"""The connector's operational log: JSON lines, a fixed set of fields, no free text. It is a projection of the journal's rows, not a second record.
Every value is a number, null, or a short token of [A-Za-z0-9_:.-]; anything else (a long string, spaces, quotes, a path, an argument, a key) becomes "?".
Nothing from a tool's arguments, a result body, a key or a token reaches it. A failed write is swallowed: logging never stops a call."""
import json, os, re, sys, threading, time

FIELDS = ("t", "level", "event", "seq", "tool", "unit", "action_type", "advice", "code", "downstream", "finish", "gate_steps", "detail")
EVENTS = ("START", "STOP", "CALL", "RESULT", "LEDGER_FAULT", "HEALTH")
LEVELS = ("INFO", "WARN")
_TOKEN = re.compile(r"[A-Za-z0-9_:.\-]{1,64}")


def tok(v):
    if v is None or (isinstance(v, (int, float)) and not isinstance(v, bool)): return v
    return v if isinstance(v, str) and _TOKEN.fullmatch(v) else "?"


def _steps(steps):
    out = []
    for s in (steps if isinstance(steps, list) else [])[:12]:
        if isinstance(s, dict): out.append(":".join(str(tok(s.get(k)) if s.get(k) is not None else "-") for k in ("step", "http", "code", "state")))
    return out


def project(row, known=()):
    """A journal row -> a log record with only the fixed fields. A tool name is logged only when it is one of the configured (governed) tools: a caller chooses
    other names, and a name is as free as an argument."""
    name = lambda t: tok(t) if t in known else "UNGOVERNED"                  # noqa: E731
    ev = row.get("event")
    r = {"event": ev if ev in EVENTS else "?", "seq": tok(row.get("seq"))}
    if ev == "CALL":
        a = row.get("advice") if isinstance(row.get("advice"), dict) else {}
        r.update(tool=name(row.get("tool")), unit=tok(row.get("unit")), action_type=tok(row.get("action_type")), advice=tok(a.get("state")), code=tok(a.get("code")),
                 gate_steps=_steps(row.get("gate")))
        warn = a.get("state") in ("GOVERNOR_UNAVAILABLE", "UNIT_STRANDED")
    elif ev == "RESULT":
        r.update(tool=name(row.get("tool")), downstream=tok(row.get("downstream")), finish=tok(row.get("finish")), gate_steps=_steps(row.get("gate")))
        warn = isinstance(row.get("finish"), str) and row["finish"].startswith("INCOMPLETE")
    elif ev == "LEDGER_FAULT":
        r.update(detail=tok(row.get("row"))); warn = True
    else:
        warn = False
    r["level"] = "WARN" if warn else "INFO"
    return r


class Log:
    def __init__(self, path=None, stream=None, known_tools=()):
        self.path, self.stream, self._lock, self.fd = path, stream or sys.stderr, threading.Lock(), None
        self.known = frozenset(known_tools)
        if path:
            try: self.fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            except OSError: self.fd = None

    def emit(self, record):
        try:
            rec = {"t": round(time.time(), 3), **{k: record[k] for k in FIELDS if k in record and k != "t"}}
            data = (json.dumps(rec, sort_keys=True) + "\n")
            with self._lock:
                if self.fd is not None: os.write(self.fd, data.encode())
                elif self.path is None:
                    self.stream.write(data); self.stream.flush()
        except Exception:                                                                    # logging never stops a call
            pass

    def mirror(self, row):
        self.emit(project(row, self.known))

    def event(self, event, level="INFO", **kw):
        self.emit({"event": event, "level": level, **{k: tok(v) for k, v in kw.items() if k in FIELDS}})
