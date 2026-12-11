"""`python -m pvpp_mcp_connector health --config CONFIG`: one JSON object on stdout, exit 0 only when the Gate answers ready and the connector's own files are usable.
Not a listener: it opens no socket of its own. It never calls the downstream server, never starts a cycle and never writes the journal.
The Gate has no route that reads a unit's state, so the unit entries are the connector's own view (its sync revision and whether it holds an open admission)."""
import json, os

from .gate import GateDown


def report(cfg, gate, state):
    out = {"event": "HEALTH", "mode": cfg["mode"], "gate": {}, "units": {}, "files": {}}
    probe = cfg["principals"].get("probe")
    if not probe: out["gate"] = {"live": "NOT_CHECKED", "ready": "NOT_CHECKED", "why": "no principals.probe in the config"}
    else:
        for name in ("live", "ready"):
            try:
                s, js = gate.get("probe", f"/v1/health?probe={name}")
                out["gate"][name] = {"http": s, "state": js.get("state") or js.get("code")}
            except GateDown as e: out["gate"][name] = {"http": None, "state": e.code}
    d = os.path.dirname(os.path.abspath(cfg["journal_path"]))
    out["files"]["journal_dir_writable"] = os.access(d, os.W_OK)
    out["files"]["state"] = "UNREADABLE" if state.data.get("unreadable") else ("PRESENT" if os.path.exists(cfg["state_path"]) else "ABSENT")
    names = {v["unit"] for v in cfg["tools"].values()} | set(cfg["state_tools"]) | set(state.data.get("units", {}))
    for u in sorted(names):
        s = state.data.get("units", {}).get(u, {})
        out["units"][u] = {"sync_revision": s.get("sync_revision", 0), "open_admission": bool(s.get("open")), "dispatch_ledger": u in cfg["dispatch_ledgers"]}
    ready = isinstance(out["gate"].get("ready"), dict) and out["gate"]["ready"].get("state") == "READY"
    out["ok"] = bool(ready and out["files"]["state"] != "UNREADABLE" and out["files"]["journal_dir_writable"])
    return out
