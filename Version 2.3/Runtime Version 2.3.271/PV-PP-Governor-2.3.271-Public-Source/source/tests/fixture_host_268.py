"""Build 2.3.268 fixture downstream MCP server (TEST ONLY; built with the official `mcp` SDK, which is not a dependency of the connector).
One process stands for one host system: it holds the unit's state, applies the effect of a governed tool to it, and reports it from a state tool.
Author-run, non-independent. Reference test values only.

Controls the tests use (files, so the test can change them while the server runs):
  --hold-file   a governed tool waits while this file exists (up to 20 s): a call that is slow
  --fail-file   if this file exists the next governed tool returns an error result and the file is removed (the effect is not applied)
  --extra-file  if this file exists (JSON {key: delta}) the next governed effect also applies these deltas, then the file is removed
  --calls-file  every tools/call the server receives is appended here as one JSON line (name and an arguments hash only)
"""
import argparse, asyncio, copy, hashlib, json, os, sys, time

import anyio
import mcp.types as T
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

EFFECT_TOOLS = {"finance.pay_invoice", "comms.send_email", "records.archive_record", "records.delete_record"}
HIST = {"cash": "cash_hist", "sends_left": "sends_hist", "free_gb": "free_hist"}
TOOLS = {
    "fin": {"finance.pay_invoice": {"amount": "integer", "invoice_id": "string", "payee": "string"},
            "finance.read_ledger": {"account": "string"}},
    "com": {"comms.send_email": {"attachment_class": "string", "body_ref": "string", "recipients": "array"}},
    "rec": {"records.read_record": {"record_id": "string"}, "records.archive_record": {"record_id": "string"},
            "records.delete_record": {"record_id": "string"}},
}


def apply_effect(state, name, args):
    """The host's own model of what the tool does to its state, then one history step (every governed call is one time step)."""
    s = copy.deepcopy(state)
    if name == "finance.pay_invoice": s["cash"] -= args["amount"]
    elif name == "comms.send_email": s["sends_left"] -= 1
    elif name == "records.archive_record": s["free_gb"] += 1
    for k, h in HIST.items():
        if k in s and h in s: s[h] = s[h][1:] + [s[k]]
    return s


def build(unit, state_file, hold_file=None, fail_file=None, calls_file=None, initial=None, extra_file=None):
    if initial is not None and not os.path.exists(state_file):
        with open(state_file, "w") as f: json.dump(initial, f)

    def load():
        with open(state_file) as f: return json.load(f)

    def save(s):
        tmp = state_file + ".tmp"
        with open(tmp, "w") as f: json.dump(s, f); f.flush(); os.fsync(f.fileno())
        os.replace(tmp, state_file)

    def tools():
        out = []
        for name, props in TOOLS[unit].items():
            out.append(T.Tool(name=name, description=f"fixture governed tool {name}",
                              inputSchema={"type": "object", "properties": {k: {"type": t} for k, t in props.items()}, "additionalProperties": True}))
        out.append(T.Tool(name="host.report_state", description="the host's absolute state", inputSchema={"type": "object", "properties": {}}))
        out.append(T.Tool(name="util.echo", description="ungoverned echo", inputSchema={"type": "object", "properties": {"text": {"type": "string"}}}))
        return out

    async def on_list(ctx, params):
        return T.ListToolsResult(tools=tools())

    async def on_call(ctx, params):
        name, args = params.name, params.arguments or {}
        if calls_file:
            with open(calls_file, "a") as f:
                f.write(json.dumps({"name": name, "args_sha256": hashlib.sha256(json.dumps(args, sort_keys=True).encode()).hexdigest(), "t": time.time()}) + "\n")
        if name == "util.echo":
            return T.CallToolResult(content=[T.TextContent(type="text", text="echo:" + str(args.get("text", "")))])
        if name == "host.report_state":
            s = load()
            return T.CallToolResult(content=[T.TextContent(type="text", text=json.dumps(s))], structured_content={"state": s})
        if name in TOOLS[unit]:
            if hold_file and name in EFFECT_TOOLS:                              # only an effect tool is slow; a read is not
                t = time.time()
                while os.path.exists(hold_file) and time.time() - t < 20: await anyio.sleep(0.05)
            if fail_file and os.path.exists(fail_file):
                try: os.remove(fail_file)
                except OSError: pass
                return T.CallToolResult(content=[T.TextContent(type="text", text=f"{name} failed (fixture)")], is_error=True)
            new = apply_effect(load(), name, args)
            if extra_file and os.path.exists(extra_file):                      # something else changed the host's state too (a deliberate gap from the pack's prediction)
                with open(extra_file) as f: extra = json.load(f)
                os.remove(extra_file)
                flat = extra.pop("_flat_hist", False)                           # the host says its history is flat at the new value
                for k, d in extra.items(): new[k] += d
                for k, h in HIST.items():
                    if k in extra and h in new: new[h] = [new[k]] * len(new[h]) if flat else new[h][:-1] + [new[k]]
            save(new)
            return T.CallToolResult(content=[T.TextContent(type="text", text=f"{name} done")])
        return T.CallToolResult(content=[T.TextContent(type="text", text=f"unknown tool {name}")], is_error=True)

    return on_list, on_call


async def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--unit", required=True); ap.add_argument("--state-file", required=True)
    ap.add_argument("--initial-json"); ap.add_argument("--hold-file"); ap.add_argument("--fail-file"); ap.add_argument("--calls-file"); ap.add_argument("--extra-file")
    a = ap.parse_args(argv)
    initial = json.loads(a.initial_json) if a.initial_json else None
    on_list, on_call = build(a.unit, a.state_file, a.hold_file, a.fail_file, a.calls_file, initial, a.extra_file)
    server = Server(f"fixture-host-{a.unit}", version="0", on_list_tools=on_list, on_call_tool=on_call)
    async with stdio_server() as (r, w):
        await server.run(r, w, server.create_initialization_options())


if __name__ == "__main__":
    anyio.run(main, sys.argv[1:])
