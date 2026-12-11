"""A transparent stdio proxy between an MCP client (this process's stdin and stdout) and a downstream MCP server (a child process).
Every line goes through byte for byte except a `tools/call` request's result, which gets the Governor's advice added. The request itself is
never altered, never delayed beyond the Gate steps, and never withheld."""
import json, os, subprocess, sys, threading, time

from . import ADVICE_KEY, ADVICE_TAG, ADVICE_TAIL
from .governor import Ctx, FetchError, Governor, args_hash

_INTERNAL = "pvpp.governor/internal/"


def _text(ctx):
    a, st = ctx.advice, ctx.advice["state"]
    where = f" (unit {a['unit']}, {a['action_type']})" if a.get("unit") else ""
    head = {"SELECTED": "the Governor would allow this call", "NOT_SELECTED": "the Governor would not allow this call",
            "OBSERVED": "observed only", "NOT_GOVERNED": "this tool is not governed", "UNIT_BUSY": "the unit has a cycle open, so this call was not assessed",
            "UNIT_STRANDED": "the unit has an admission the Governor cannot settle, so this call was not assessed",
            "GOVERNOR_UNAVAILABLE": "the Governor could not be reached, so this call was not assessed",
            "NOT_ADVISED": "the Governor refused the request, so this call was not assessed"}.get(st, st)
    code = f" [{a['code']}]" if a.get("code") else ""
    fin = f" Cycle: {ctx.finish}." if ctx.finish and not ctx.finish.startswith("COMPLETE") else ""
    return f"{ADVICE_TAG} {head}{where}{code}.{fin} {ADVICE_TAIL}."


class Proxy:
    def __init__(self, cfg, governor, journal, cmd, stdin=None, stdout=None):
        self.cfg, self.gov, self.journal, self.cmd = cfg, governor, journal, cmd
        self.cin = stdin or sys.stdin.buffer
        self.cout = stdout or sys.stdout.buffer
        self.out_lock, self.down_lock = threading.Lock(), threading.Lock()
        self.pending = {}                                           # json-encoded request id -> Ctx
        self.waiters = {}                                           # internal request id -> [Event, response]
        self.plock = threading.Lock()
        self.n_internal = 0
        self.proc = None

    # ------------------------------------------------------------------------------------------------------------ plumbing
    def _to_client(self, data):
        with self.out_lock:
            self.cout.write(data); self.cout.flush()

    def _to_downstream(self, data):
        with self.down_lock:
            self.proc.stdin.write(data); self.proc.stdin.flush()

    @staticmethod
    def _parse(raw):
        try:
            m = json.loads(raw)
            return m if isinstance(m, dict) else None
        except ValueError:
            return None

    def fetch_state(self, unit, tool):
        """Ask the downstream server for its own absolute state, through its own state tool (a request of our own, answered to us)."""
        with self.plock:
            self.n_internal += 1; rid = f"{_INTERNAL}{self.n_internal}"
            ev = threading.Event(); self.waiters[rid] = [ev, None]
        req = {"jsonrpc": "2.0", "id": rid, "method": "tools/call", "params": {"name": tool, "arguments": {}}}
        try:
            self._to_downstream((json.dumps(req, separators=(",", ":")) + "\n").encode())
        except (OSError, ValueError):
            raise FetchError("DOWNSTREAM_CLOSED")
        if not ev.wait(self.cfg["state_tool_timeout_s"]):
            with self.plock: self.waiters.pop(rid, None)
            raise FetchError("TIMEOUT")
        with self.plock: resp = self.waiters.pop(rid)[1]
        res = resp.get("result") if isinstance(resp, dict) else None
        if not isinstance(res, dict) or res.get("isError"): raise FetchError("TOOL_ERROR")
        st = res.get("structuredContent")
        if not isinstance(st, dict):
            try: st = json.loads((res.get("content") or [{}])[0].get("text", ""))
            except (ValueError, AttributeError, IndexError, TypeError): raise FetchError("BAD_REPORT")
        if isinstance(st, dict) and isinstance(st.get("state"), dict): st = st["state"]
        if not isinstance(st, dict) or not st: raise FetchError("BAD_REPORT")
        return st

    # ------------------------------------------------------------------------------------------------------------ client -> downstream
    def _client_loop(self):
        while True:
            raw = self.cin.readline()
            if not raw: break
            m = self._parse(raw)
            if m and m.get("method") == "tools/call" and "id" in m and isinstance(m.get("params"), dict) and isinstance(m["params"].get("name"), str):
                self._governed_call(m, raw)
            else:
                try: self._to_downstream(raw)
                except (OSError, ValueError): break
        try: self.proc.stdin.close()
        except OSError: pass

    def _governed_call(self, m, raw):
        p = m["params"]; ctx = Ctx(self.journal.next_seq(), p["name"], p.get("arguments"))
        try:
            self.gov.before_call(ctx, self.fetch_state)
        except Exception as e:                                      # never let a connector fault withhold the call
            ctx.advice = {"version": 1, "state": "GOVERNOR_UNAVAILABLE", "code": "CONNECTOR_FAULT:" + type(e).__name__, "mode": "ADVISORY", "unit": ctx.unit,
                          "action_type": ctx.action_type, "passed_through": True, "advisory": True, "request_ids": []}
            ctx.visible, ctx.cycle = not self.gov.shadow, None
            with self.gov.lock: self.gov.inflight.pop(ctx.unit, None)
        with self.plock: self.pending[json.dumps(m["id"])] = ctx
        self.journal.append({"seq": ctx.seq, "event": "CALL", "tool": ctx.tool, "unit": ctx.unit, "action_type": ctx.action_type,
                             "args_sha256": args_hash(ctx.args), "advice": {"state": ctx.advice["state"], "code": ctx.advice.get("code"), "visible": ctx.visible},
                             "gate": ctx.steps})
        ctx.steps = []
        ctx.forwarded = True
        if ctx.cycle is not None and not self.gov.ledgers.write(ctx.unit, ctx.cycle["admission_id"], "DISPATCHED") and self.gov.ledgers.configured(ctx.unit):
            self.journal.append({"seq": ctx.seq, "event": "LEDGER_FAULT", "row": "DISPATCHED"})      # fail open: the call still goes
        try: self._to_downstream(raw)
        except (OSError, ValueError):
            with self.plock: self.pending.pop(json.dumps(m["id"]), None)

    # ------------------------------------------------------------------------------------------------------------ downstream -> client
    def _down_loop(self):
        while True:
            raw = self.proc.stdout.readline()
            if not raw: break
            m = self._parse(raw)
            if m and "id" in m and ("result" in m or "error" in m) and "method" not in m:
                key = json.dumps(m["id"])
                if isinstance(m["id"], str) and m["id"].startswith(_INTERNAL):
                    with self.plock: w = self.waiters.get(m["id"])
                    if w: w[1] = m; w[0].set()
                    continue
                with self.plock: ctx = self.pending.pop(key, None)
                if ctx is not None:
                    self._result(ctx, m, raw)
                    continue
            self._to_client(raw)
        try: self.cout.flush()
        except OSError: pass

    def _result(self, ctx, m, raw):
        res = m.get("result")
        outcome = "RPC_ERROR" if "error" in m or not isinstance(res, dict) else ("ERROR" if res.get("isError") else "SUCCESS")
        if ctx.cycle is None and not ctx.visible: self._done(ctx, outcome); self._to_client(raw); return
        if ctx.cycle is None and outcome == "RPC_ERROR": self._done(ctx, outcome); self._to_client(raw); return
        if ctx.cycle is not None:
            if not self.gov.ledgers.write(ctx.unit, ctx.cycle["admission_id"], "RESULT", downstream=outcome) and self.gov.ledgers.configured(ctx.unit):
                self.journal.append({"seq": ctx.seq, "event": "LEDGER_FAULT", "row": "RESULT"})
            threading.Thread(target=self._finish, args=(ctx, m, raw, outcome), daemon=True).start()   # the Gate steps wait for the state report, which this thread must keep reading
        else:
            self._done(ctx, outcome); self._deliver(ctx, m, raw)

    def _finish(self, ctx, m, raw, outcome):
        try: self.gov.after_result(ctx, outcome, self.fetch_state)
        except Exception as e: ctx.finish = "INCOMPLETE:CONNECTOR_FAULT:" + type(e).__name__
        self._done(ctx, outcome)
        if outcome == "RPC_ERROR" or not ctx.visible: self._to_client(raw)
        else: self._deliver(ctx, m, raw)

    def _done(self, ctx, outcome):
        self.journal.append({"seq": ctx.seq, "event": "RESULT", "tool": ctx.tool, "downstream": outcome, "finish": ctx.finish, "gate": ctx.steps})
        ctx.steps = []

    def _deliver(self, ctx, m, raw):
        """The result goes back with the advice added: in `_meta`, and (by default) as one added text block. Nothing else is changed."""
        res = m["result"]
        if not ctx.visible or (res.get("_meta") is not None and not isinstance(res.get("_meta"), dict)):
            self._to_client(raw); return
        a = dict(ctx.advice)
        if ctx.finish: a["finish"] = ctx.finish
        res.setdefault("_meta", {})[ADVICE_KEY] = a
        if self.cfg["advice_text_block"] and isinstance(res.get("content"), list):
            res["content"].append({"type": "text", "text": _text(ctx)})
        self._to_client((json.dumps(m, separators=(",", ":"), ensure_ascii=False) + "\n").encode())

    # ------------------------------------------------------------------------------------------------------------ run
    def run(self):
        self.proc = subprocess.Popen(self.cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        t = threading.Thread(target=self._down_loop, daemon=True); t.start()
        self._client_loop()
        try: self.proc.wait(10)
        except subprocess.TimeoutExpired: self.proc.terminate()
        t.join(5)
        return self.proc.returncode or 0
