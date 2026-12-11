"""Build 2.3.268 raw downstream server (TEST ONLY, standard library): newline-delimited JSON-RPC, scripted, and it logs every line it
receives (IN) and sends (OUT) to the file named by argv[1] so a test can compare bytes. Author-run, non-independent."""
import json, sys

log = open(sys.argv[1], "a", buffering=1)


def out(obj):
    line = obj if isinstance(obj, str) else json.dumps(obj, separators=(",", ":"))
    log.write("OUT " + line + "\n"); sys.stdout.write(line + "\n"); sys.stdout.flush()


def result(i, r): out({"jsonrpc": "2.0", "id": i, "result": r})


for raw in sys.stdin:
    line = raw.rstrip("\n")
    log.write("IN " + line + "\n")
    try: m = json.loads(line)
    except Exception: continue
    if not isinstance(m, dict): continue
    meth, i = m.get("method"), m.get("id")
    if meth is None: continue                                    # a response from the client: logged above, nothing to do
    if i is None: continue                                       # a notification: logged above
    if meth == "initialize":
        result(i, {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "raw", "version": "0"}})
    elif meth == "ping": result(i, {})
    elif meth == "tools/list":
        result(i, {"tools": [{"name": n, "inputSchema": {"type": "object"}} for n in ("echo", "fail", "rpcerr", "ask", "notify", "meta")]})
    elif meth == "tools/call":
        n = (m.get("params") or {}).get("name")
        if n == "echo": result(i, {"content": [{"type": "text", "text": "hi"}], "structuredContent": {"k": 1}, "isError": False})
        elif n == "meta": result(i, {"content": [{"type": "text", "text": "m"}], "_meta": {"x": 1}})
        elif n == "fail": result(i, {"content": [{"type": "text", "text": "it failed"}], "isError": True})
        elif n == "rpcerr": out({"jsonrpc": "2.0", "id": i, "error": {"code": -32000, "message": "boom", "data": {"x": 1}}})
        elif n == "notify":
            out({"jsonrpc": "2.0", "method": "notifications/message", "params": {"level": "info", "data": "n"}})
            result(i, {"content": [{"type": "text", "text": "after notice"}]})
        elif n == "ask":
            out({"jsonrpc": "2.0", "id": "srv-1", "method": "roots/list"})
            reply = sys.stdin.readline().rstrip("\n"); log.write("IN " + reply + "\n")
            result(i, {"content": [{"type": "text", "text": "asked"}], "structuredContent": {"reply": json.loads(reply)}})
        else: result(i, {"content": [{"type": "text", "text": "unknown"}], "isError": True})
    else:
        out({"jsonrpc": "2.0", "id": i, "error": {"code": -32601, "message": "method not found"}})
