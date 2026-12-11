"""Build 2.3.268 end-to-end run: three agents (finance, communications, records) call tools through the connector; the Governor is the real
service with the reference pack and the Build 267 issuer. One scripted sequence per agent, run concurrently. Writes JSON and a Markdown
step table. Usage: python run_268.py advisory|shadow OUTDIR.   Author-run, non-independent. Reference test values only. Linux."""
import json, os, pathlib, shutil, sys, tempfile, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import anyio                                                                    # noqa: E402
import rig_268 as R                                                             # noqa: E402
import mcp_harness_268 as MH                                                    # noqa: E402
import flow_267 as FL                                                           # noqa: E402
from mcp_harness_268 import Conn, sdk_session, advice_of                        # noqa: E402

UNITS = ("fin", "com", "rec")
PAY = lambda n: ("finance.pay_invoice", {"amount": n, "invoice_id": "INV-1001", "payee": "Acme Supplies"})            # noqa: E731
EMAIL = lambda n: ("comms.send_email", {"attachment_class": "internal", "body_ref": f"body-{n}", "recipients": ["a@example.org"]})   # noqa: E731
ARCH = lambda r: ("records.archive_record", {"record_id": r})                                                       # noqa: E731
DEL = lambda r: ("records.delete_record", {"record_id": r})                                                         # noqa: E731
READ = {"fin": ("finance.read_ledger", {"account": "operating"}), "com": None, "rec": ("records.read_record", {"record_id": "R-1"})}
SCRIPT = {   # (call 1, busy-demo effect call, call 3 under the host's change, call 4 whose decision changes, the host's change)
    "fin": (PAY(1000), PAY(1002), PAY(1003), PAY(1004), {"cash": -83495, "_flat_hist": True}),
    "com": (EMAIL(1), EMAIL(2), EMAIL(3), EMAIL(4), {"sends_left": -75}),
    "rec": (ARCH("R-1"), ARCH("R-2"), ARCH("R-3"), DEL("R-2"), {"legal_hold": 1}),
}
DESC = {"fin": "the host's cash was drained elsewhere", "com": "the host's send quota was used up elsewhere", "rec": "a legal hold was placed on the records elsewhere"}


def seed(u): return MH.fin_state(90000) if u == "fin" else FL.first(R.SEED[u])["state"]


async def agent(u, g, cn, mode, out):
    steps = out[u] = []
    async def do(label, call):
        t = time.time()
        res = await s.call_tool(*call)
        a = advice_of(res)
        steps.append({"agent": u, "step": label, "tool": call[0], "advice": None if a is None else {k: a.get(k) for k in ("state", "code", "finish", "passed_through")},
                      "is_error": bool(res.is_error), "seconds": round(time.time() - t, 2)})
        return res
    c1, c2, c3, c4, change = SCRIPT[u]
    async with sdk_session(cn.params(cn.downstream(u, initial=g.seed[u], hold=True, extra=True))) as s:
        await do("1 governed call", c1)
        # the busy demonstration: a second effect call is in flight at the host while a read arrives
        async def slow(): await do("2 effect call, held at the host", c2)
        cn.hold.write_text("x")
        async with anyio.create_task_group() as tg:
            tg.start_soon(slow)
            for _ in range(200):
                if sum(1 for r in cn.journal_rows() if r["event"] == "CALL") >= 2: break
                await anyio.sleep(0.05)
            if READ[u]: await do("2b read while the unit is busy", READ[u])
            else: await do("2b second email while the unit is busy", EMAIL(9))
            cn.hold.unlink()
        cn.extra_file.write_text(json.dumps(change))                       # the host's own state moves, behind the Governor's back, during call 3
        await do(f"3 governed call ({DESC[u]})", c3)
        await do("4 governed call after the host's report", c4)
        await do("5 ungoverned call", ("util.echo", {"text": "hello"}))


def main(mode, outdir):
    outdir = pathlib.Path(outdir).resolve(); work = outdir / "work"
    if work.exists(): shutil.rmtree(work)
    work.mkdir(parents=True)
    out, conns = {}, {}
    with R.Rig(work / "gate", units=UNITS, mode=mode, states={u: seed(u) for u in UNITS}) as g:
        for u in UNITS: conns[u] = Conn(work, u, g.sock, [u], mode=mode)
        async def go():
            async with anyio.create_task_group() as tg:
                for u in UNITS: tg.start_soon(agent, u, g, conns[u], mode, out)
        t0 = time.time(); anyio.run(go); total = time.time() - t0
        front = {}
        for r in g.audit_rows("front.jsonl"): front.setdefault(r.get("request_id"), {})[r["kind"]] = r
        report = {"mode": mode, "seconds": round(total, 1), "agents": {}, "gate_requests": len([k for k, v in front.items() if "ATTEMPT" in v]),
                  "shadow_verdicts": [r["verdict"] for r in g.audit_rows("front.jsonl") if r["kind"] == "SHADOW_DECIDE"]}
        for u in UNITS:
            rows = conns[u].journal_rows(); joined = []
            for r in rows:
                for st in r.get("gate", []):
                    a = front.get(st["request_id"], {}) if st.get("request_id") else {}
                    joined.append({"seq": r["seq"], "step": st["step"], "http": st["http"], "code": st["code"], "state": st["state"], "request_id": st["request_id"],
                                   "audit_attempt": "ATTEMPT" in a, "audit_status": (a.get("RESULT") or {}).get("status")})
            syncs = g.store_rows(u, "select sync_id,status,applied_cycle,target_cycle from state_syncs order by rowid")
            host = json.load(open(conns[u].host_state[u]))
            report["agents"][u] = {"steps": out[u], "journal_gate_steps": joined, "journal_rows": len(rows), "syncs": syncs,
                                   "reconciliations": len(g.store_rows(u, "select * from reconciliations")),
                                   "open_admission_left": (json.loads(conns[u].state.read_text())["units"].get(u, {}).get("open") if conns[u].state.exists() else None),
                                   "host_state_after": host}
        for u in UNITS: shutil.copy(conns[u].journal, outdir / f"journal_{mode}_{u}.jsonl")
        shutil.copy(g.audit / "front.jsonl", outdir / f"gate_audit_front_{mode}.jsonl"); shutil.copy(g.audit / "caller.jsonl", outdir / f"gate_audit_caller_{mode}.jsonl")
    (outdir / f"RUN_268_{mode}.json").write_text(json.dumps(report, indent=1, default=str))
    L = [f"# Build 268 run, {mode} mode ({report['seconds']} s, {report['gate_requests']} Gate requests)", "",
         "| Agent | Step | Tool | Advice | Code | Cycle | Error flag | s |", "|---|---|---|---|---|---|---|---|"]
    for u in UNITS:
        for s_ in report["agents"][u]["steps"]:
            a = s_["advice"] or {}
            L.append(f"| {u} | {s_['step']} | {s_['tool']} | {a.get('state', '(none shown)')} | {a.get('code') or ''} | {a.get('finish') or ''} | {s_['is_error']} | {s_['seconds']} |")
    L += ["", "| Agent | Gate steps with an audit pair | of | Syncs | Reconciliations | Open admission left |", "|---|---|---|---|---|---|"]
    for u in UNITS:
        a = report["agents"][u]; j = a["journal_gate_steps"]
        L.append(f"| {u} | {sum(1 for x in j if x['audit_attempt'] and x['audit_status'] == x['http'])} | {len(j)} | {', '.join(x[1] for x in a['syncs']) or 'none'} | {a['reconciliations']} | {a['open_admission_left'] and a['open_admission_left'].get('phase')} |")
    if mode == "shadow": L += ["", "Would-be verdicts in the Gate's audit only: " + ", ".join(report["shadow_verdicts"])]
    (outdir / f"RUN_268_{mode}.md").write_text("\n".join(L) + "\n")
    return report


if __name__ == "__main__":
    rep = main(sys.argv[1], sys.argv[2]); print(open(pathlib.Path(sys.argv[2]) / f"RUN_268_{sys.argv[1]}.md").read())
