"""Build 2.3.269 full fuzz run (evidence, not part of the suite): 10,000 seeded cases on each of eight Gate targets, and the connector's input line.
Usage: python run_fuzz_269.py OUTDIR [SEED] [N]. Author-run, non-independent."""
import json, pathlib, sys, tempfile
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import fuzz_269 as F

out = pathlib.Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
seed = int(sys.argv[2]) if len(sys.argv) > 2 else 269
n = int(sys.argv[3]) if len(sys.argv) > 3 else 10000
tmp = pathlib.Path(tempfile.mkdtemp(prefix="fuzz269-"))
res = []
for t in F.TARGETS:
    r = F.run_target(tmp, t, n, seed); res.append(r)
    print(t, r["seconds"], "failures", len(r["failures"]), r["normal_transaction_afterwards"], r.get("same_unit_decide_afterwards"), flush=True)
    json.dump(res, open(out / f"FUZZ_gate_seed{seed}.json", "w"), indent=1, sort_keys=True, default=str)
c = F.run_connector(tmp / "conn", n, seed, governed_n=1000)
print("connector", c["seconds"], "failures", len(c["failures"]), flush=True)
json.dump(c, open(out / f"FUZZ_connector_seed{seed}.json", "w"), indent=1, sort_keys=True, default=str)
print("TOTAL gate cases", sum(r["n"] for r in res), "connector lines", c["lines_sent"] if "lines_sent" in c else None)
