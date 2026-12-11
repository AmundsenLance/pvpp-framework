"""Build 268 evidence: the pairing refusal (F-M14) without an identical repeat. In-process, through the Gate host, Build 267 flow helpers.
Four different payments (1000, 1002, 1003, 1004); the host's cash falls by 83,495 during payment 3 and its history is flat at the new value.
Call 4 is refused ADMISSION_PAIRING_AMBIGUOUS (the service answers 500 INTERNAL_FAILURE). Run from tests/:  python3 fm14_repro_drain_268.py
Author-run, non-independent. Diagnosis only: no source was changed."""
import copy, pathlib, sys, tempfile
sys.path[:0] = [".", "..", "../../gate_source", "../../service_source", "../../pack_source", "../../authority_source"]
import flow_267 as FL, mcp_harness_268 as MH

tmp = pathlib.Path(tempfile.mkdtemp()); s = MH.fin_state(90000); u = FL.Unit(tmp, "fin", s)
pay = lambda a: ("finance.pay_invoice", {"amount": a, "invoice_id": "INV-1001", "payee": "Acme Supplies"})
def nxt(st, amt, flat, extra):
    n = copy.deepcopy(st); n["cash"] = st["cash"] - amt - extra
    n["cash_hist"] = [n["cash"]] * 4 if flat else st["cash_hist"][1:] + [n["cash"]]; return n
cur, rev, clock = s, 0, 1000.0
for i, (a, flat, extra) in enumerate([(1000, False, 0), (1002, False, 0), (1003, True, 83495), (1004, False, 0)]):
    k, d = u.decide(u.propose(*pay(a)), clock=clock)
    print("call", i + 1, "decide:", k, d.get("status"), (d.get("result") or {}).get("state"), (d.get("refusal") or {}).get("code"), d.get("reason"))
    if k != "RESULT" or d.get("status") != "OK": break
    adm = u.finish(d["result"]["decision_id"], clock=clock); clock += 5
    cur = nxt(cur, a, flat, extra); rev += 1
    print("  sync:", u.sync(cur, [adm], sync_id=f"s{rev}", revision=rev, observed=clock)[1].get("status"))
