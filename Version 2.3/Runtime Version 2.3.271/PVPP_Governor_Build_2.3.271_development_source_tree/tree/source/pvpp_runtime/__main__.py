"""Command line: run a scenario file, replay a stored cycle.

    python -m pvpp_runtime run SCENARIO.json [--store RUN.sqlite] [--full]
    python -m pvpp_runtime replay RUN.sqlite INDEX
    python -m pvpp_runtime version

A scenario or store the runtime refuses (for example a --store file that already holds a run) is reported as one
"pvpp_runtime: error: ..." line on standard error, with exit status 2; nothing is written to the store.
"""
import argparse
import json
import sys

from . import __version__
from .api import Runtime
from .trace import dumps


def _line(r):
    c = {k: (v["cause"], v["action"]) for k, v in r["continuation"].items()}
    return {"cycle": r["cycle"], "t": r["t"], "outcome": r["outcome"], "subtype": r["subtype"], "regime": r["regime"],
            "selected": r["selected"], "entry": r["entry"]["result"] if r["entry"] else None, "continuation": c,
            "completion": {k: v.get("result") for k, v in r["completion"].items()}, "rebuild": r["rebuild"], "route": r["route"],
            "S": r["S"], "validation": r["validation"]}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="pvpp_runtime")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("run"); a.add_argument("scenario"); a.add_argument("--store"); a.add_argument("--full", action="store_true")
    b = sub.add_parser("replay"); b.add_argument("store"); b.add_argument("index", type=int)
    sub.add_parser("version")
    ns = ap.parse_args(argv)
    if ns.cmd == "version":
        print(__version__); return 0
    if ns.cmd == "run":
        try:
            sc = json.load(open(ns.scenario))
            rt = Runtime.from_scenario(sc, store=ns.store)
        except ValueError as e:                                  # a scenario or store the runtime refuses (V2.3.225)
            msg = str(e)
            if ": resume=True continues it" in msg:              # the API's advice names Python arguments
                msg = (msg.split(": resume=True continues it")[0] + ": the command line neither continues nor "
                       "replaces a stored run; give a new --store file (the Python API offers resume=True and "
                       "overwrite=True)")
            print(f"pvpp_runtime: error: {msg}", file=sys.stderr)
            return 2
        for r in rt.run():
            print(dumps(r) if ns.full else dumps(_line(r)))
        return 0
    rep = Runtime.open(ns.store).replay(ns.index)
    print(json.dumps(rep, indent=1))
    return 0 if all(v["match"] for v in rep.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
