"""Build 2.3.268 harness: starts the connector (standard-library proxy) around a downstream server and drives it with the official `mcp`
SDK client (test-only) or with raw JSON lines. Author-run, non-independent. Reference test values only."""
import contextlib, json, os, pathlib, queue, subprocess, sys, threading, time

import rig_268 as R                                                            # noqa: E402  (also fixes sys.path)
import fixture_host_268 as FH                                                  # noqa: E402

TESTS = pathlib.Path(__file__).resolve().parent
ROOT = TESTS.parent.parent
CONNECTOR_SRC = str(ROOT / "connector_source")
HOST_PY, RAW_PY = str(TESTS / "fixture_host_268.py"), str(TESTS / "raw_server_268.py")
ENV_PATHS = [CONNECTOR_SRC] + R.PATHS
ADVICE = "pvpp.governor/advice"
ADV_TAG = "[PV-PP Governor advisory]"
ADV_TAIL = "advisory: the call was passed through regardless"


def governed_tools(units):
    return {t: {"unit": u, "action_type": t} for u in units for t in FH.TOOLS[u]}


class Conn:
    """One connector instance's files and command line."""

    def __init__(self, tmp, name, sock, units, mode="advisory", text_block=True, state_tools=True, tools="all", extra=None, ledgers=None):
        self.tmp = pathlib.Path(tmp); self.name = name; self.units = list(units)
        self.cfg_path = self.tmp / f"{name}.connector.json"
        self.journal = self.tmp / f"{name}.journal.jsonl"
        self.state = self.tmp / f"{name}.connector.state.json"
        self.hold, self.fail, self.calls, self.extra_file = (self.tmp / f"{name}.{x}" for x in ("hold", "fail", "calls", "extra"))
        self.host_state = {u: self.tmp / f"{name}.{u}.host.json" for u in self.units}
        cfg = {"gate_socket": str(sock), "principals": dict(agent="agent-1", provider="prov-1", host="host-1", reconciler="rec-1"),
               "source_id": "host-1", "mode": mode, "tools": governed_tools(self.units) if tools == "all" else tools,
               "state_tools": {u: "host.report_state" for u in self.units} if state_tools else {},
               "journal_path": str(self.journal), "state_path": str(self.state), "advice_text_block": text_block,
               "gate_timeout_s": 5, "state_tool_timeout_s": 5, "finish_budget_s": 20}
        if ledgers: cfg["dispatch_ledgers"] = {u: str(p) for u, p in ledgers.items()}      # Build 269 U0: the connector's dispatch ledger, read by the provider
        cfg.update(extra or {})
        with open(self.cfg_path, "w") as f: json.dump(cfg, f)

    def downstream(self, unit, initial=None, hold=False, fail=False, calls=True, extra=False):
        a = [sys.executable, HOST_PY, "--unit", unit, "--state-file", str(self.host_state[unit])]
        if initial is not None: a += ["--initial-json", json.dumps(initial)]
        if hold: a += ["--hold-file", str(self.hold)]
        if fail: a += ["--fail-file", str(self.fail)]
        if calls: a += ["--calls-file", str(self.calls)]
        if extra: a += ["--extra-file", str(self.extra_file)]
        return a

    def argv(self, downstream):
        return [sys.executable, "-m", "pvpp_mcp_connector", "--config", str(self.cfg_path), "--"] + downstream

    def env(self):
        return dict(os.environ, PYTHONPATH=":".join(ENV_PATHS))

    def params(self, downstream):
        from mcp.client.stdio import StdioServerParameters
        a = self.argv(downstream)
        return StdioServerParameters(command=a[0], args=a[1:], env=self.env())

    def journal_rows(self):
        if not self.journal.exists(): return []
        return [json.loads(x) for x in self.journal.read_text().splitlines() if x.strip()]


@contextlib.asynccontextmanager
async def sdk_session(params):
    from mcp import ClientSession
    from mcp.client.stdio import stdio_client
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as c:
            await c.initialize()
            yield c


def advice_of(res):
    return (res.meta or {}).get(ADVICE)


class RawClient:
    """Newline-delimited JSON over the connector's stdio, one line at a time."""

    def __init__(self, argv, env):
        self.p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1, env=env)
        self.q = queue.Queue()
        threading.Thread(target=self._pump, daemon=True).start()
        self.sent, self.got = [], []

    def _pump(self):
        for line in self.p.stdout: self.q.put(line.rstrip("\n"))
        self.q.put(None)

    def send(self, obj):
        line = obj if isinstance(obj, str) else json.dumps(obj, separators=(",", ":"))
        self.sent.append(line); self.p.stdin.write(line + "\n"); self.p.stdin.flush()

    def recv(self, timeout=20):
        line = self.q.get(timeout=timeout)
        if line is not None: self.got.append(line)
        return line

    def close(self):
        try: self.p.stdin.close()
        except Exception: pass
        try: self.p.wait(15)
        except subprocess.TimeoutExpired: self.p.kill(); self.p.wait(5)


def wait_for(cond, timeout=20, step=0.05):
    t = time.time()
    while time.time() - t < timeout:
        v = cond()
        if v: return v
        time.sleep(step)
    return None


def fin_state(cash=90000):
    return {"cash": cash, "cash_hist": [cash] * 4, "days_to_overdue": None, "overdue_count": 0,
            "obs_t": {"cash": 0, "cash_hist": 0, "days_to_overdue": 0, "overdue_count": 0}}
