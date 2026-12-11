"""python -m pvpp_mcp_connector --config CONFIG.json -- DOWNSTREAM_COMMAND [ARGS...]
python -m pvpp_mcp_connector health --config CONFIG.json          (one JSON line; exit 0 only when ready; not a listener)"""
import argparse, json, sys

from . import config as C
from .gate import GateClient
from .governor import Governor
from .health import report
from .journal import Journal
from .log import Log
from .proxy import Proxy
from .signer import fixture_signer
from .store import State


def _health(argv):
    ap = argparse.ArgumentParser(prog="pvpp_mcp_connector health")
    ap.add_argument("--config", required=True)
    a = ap.parse_args(argv)
    try: cfg = C.load(a.config)
    except C.ConfigError as e:
        print(f"pvpp_mcp_connector: {e}", file=sys.stderr); return 2
    rep = report(cfg, GateClient(cfg["gate_socket"], cfg["principals"], cfg["gate_timeout_s"]), State(cfg["state_path"]))
    print(json.dumps(rep, sort_keys=True)); return 0 if rep["ok"] else 1


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["health"]: return _health(argv[1:])
    ap = argparse.ArgumentParser(prog="pvpp_mcp_connector")
    ap.add_argument("--config", required=True)
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    a = ap.parse_args(argv)
    cmd = a.cmd[1:] if a.cmd[:1] == ["--"] else a.cmd
    if not cmd:
        print("pvpp_mcp_connector: no downstream command given (put it after --)", file=sys.stderr); return 2
    try:
        cfg = C.load(a.config)
    except C.ConfigError as e:
        print(f"pvpp_mcp_connector: {e}", file=sys.stderr); return 2
    log = Log(cfg.get("log_path"), known_tools=cfg["tools"])
    gov = Governor(cfg, GateClient(cfg["gate_socket"], cfg["principals"], cfg["gate_timeout_s"]), State(cfg["state_path"]), Journal(cfg["journal_path"], mirror=log.mirror), fixture_signer())
    log.event("START", mode=cfg["mode"])
    rc = Proxy(cfg, gov, gov.journal, cmd).run()
    log.event("STOP", code=f"EXIT_{rc}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
