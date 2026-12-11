"""Connector configuration: one JSON file. Everything is validated at start; a bad file stops the connector before it touches a call."""
import json


class ConfigError(Exception):
    pass


_DEFAULTS = {"mode": "advisory", "advice_text_block": True, "gate_timeout_s": 5, "state_tool_timeout_s": 5, "finish_budget_s": 20,
             "state_tools": {}, "tools": {}}
_ROLES = ("agent", "provider", "host", "reconciler")


def load(path):
    try:
        with open(path) as f: raw = json.load(f)
    except (OSError, ValueError) as e:
        raise ConfigError(f"cannot read config {path}: {e}")
    if not isinstance(raw, dict): raise ConfigError("config must be a JSON object")
    cfg = {**_DEFAULTS, **raw}
    for k in ("gate_socket", "source_id", "journal_path", "state_path"):
        if not isinstance(cfg.get(k), str) or not cfg[k]: raise ConfigError(f"{k} must be a non-empty string")
    p = cfg.get("principals")
    if not isinstance(p, dict) or any(not isinstance(p.get(r), str) or not p[r] for r in _ROLES):
        raise ConfigError("principals needs a string for each of: " + ", ".join(_ROLES))
    cfg.setdefault("provider_id", p["provider"])
    if cfg["mode"] not in ("advisory", "shadow"): raise ConfigError("mode must be advisory or shadow (the Beta refuses enforcing mode)")
    if not isinstance(cfg["tools"], dict) or any(not isinstance(v, dict) or not isinstance(v.get("unit"), str) or not isinstance(v.get("action_type"), str)
                                                for v in cfg["tools"].values()):
        raise ConfigError("tools must map a tool name to {unit, action_type}")
    if not isinstance(cfg["state_tools"], dict) or any(not isinstance(v, str) for v in cfg["state_tools"].values()):
        raise ConfigError("state_tools must map a unit to a tool name")
    for k in ("gate_timeout_s", "state_tool_timeout_s", "finish_budget_s"):
        if not isinstance(cfg[k], (int, float)) or isinstance(cfg[k], bool) or cfg[k] <= 0: raise ConfigError(f"{k} must be a positive number")
    if not isinstance(cfg["advice_text_block"], bool): raise ConfigError("advice_text_block must be true or false")
    dl = cfg.get("dispatch_ledgers", {})
    if not isinstance(dl, dict) or any(not isinstance(k, str) or not isinstance(v, str) or not v for k, v in dl.items()):
        raise ConfigError("dispatch_ledgers must map a unit to a file path")
    cfg["dispatch_ledgers"] = dl
    if "probe" in p and (not isinstance(p["probe"], str) or not p["probe"]): raise ConfigError("principals.probe must be a non-empty string when present")
    if cfg.get("log_path") is not None and (not isinstance(cfg["log_path"], str) or not cfg["log_path"]): raise ConfigError("log_path must be a non-empty string when present")
    return cfg
