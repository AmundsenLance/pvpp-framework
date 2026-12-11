#!/usr/bin/env python3
"""Build 2.3.271 container driver (TEST ONLY). Runs inside the test image; one subcommand per call; prints ONE JSON line {"control", "ok", "detail"} and exits 0 when ok.
Author-run, non-independent. Reference test values only.
  env           what this container is: user, python, installed version, platform
  quickstart    run the Operator quickstart's bash blocks as written, in /work/qs (as uid 10001), leaving the Gate stopped
  gate-up       init /work/data/demo, start the Gate in the background (uid 10001)
  stranger      (run as uid 10002) try to connect to the Gate's socket and send one request; reports what happened
  open-socket   (as uid 10001) make the directory and the socket reachable by everyone (the test of the Gate's own peer check)
  gate-down     stop the Gate
  modes         the permissions of everything the Gate and the connector created
  modelock      enforcing mode is refused at start from the installed wheel and writes nothing
  tests         run the exported tree's tests (pytest) as root, so the uid-change controls run for real"""
import json, os, pathlib, re, shutil, signal, socket, stat, subprocess, sys, time

DEMO = pathlib.Path("/work/data/demo")
REL = pathlib.Path("/opt/pvpp-release")
TREE = pathlib.Path("/opt/pvpp-tree")


def out(control, ok, detail=None):
    print(json.dumps({"control": control, "ok": bool(ok), "detail": detail}, sort_keys=True)); sys.exit(0 if ok else 1)


def gate_up():
    if DEMO.exists(): shutil.rmtree(DEMO)
    r = subprocess.run([sys.executable, "-m", "pvpp_beta_kit", "init", str(DEMO)], capture_output=True, text=True)
    if r.returncode: out("gate-up", False, r.stderr[-400:])
    err = open(DEMO / "gate.stderr", "w")
    p = subprocess.Popen([sys.executable, "-m", "pvpp_governor_service", "--config", str(DEMO / "gate.json"), "--factory", "pvpp_domain_pack.service_factory:factory"], stderr=err, start_new_session=True)
    (DEMO / "gate.pid").write_text(str(p.pid))
    for _ in range(150):
        if (DEMO / "gate.sock").exists(): break
        if p.poll() is not None: out("gate-up", False, (DEMO / "gate.stderr").read_text()[-400:])
        time.sleep(0.1)
    time.sleep(0.3)
    out("gate-up", (DEMO / "gate.sock").exists(), {"uid": os.getuid(), "pid": p.pid, "dir_mode": oct(stat.S_IMODE(DEMO.stat().st_mode)), "sock_mode": oct(stat.S_IMODE((DEMO / "gate.sock").stat().st_mode))})


def stranger():
    body = json.dumps({"action_type": "finance.pay_invoice", "arguments": {"amount": 1000, "invoice_id": "INV-1001", "payee": "Acme Supplies"}}).encode()
    s = socket.socket(socket.AF_UNIX)
    try: s.connect(str(DEMO / "gate.sock"))
    except OSError as e: out("stranger", True, {"uid": os.getuid(), "result": "CONNECT_REFUSED", "errno": e.errno})            # ok = this is the expected layer-1 result; run_270.sh decides which one it wants
    req = (f"POST /v1/units/fin/propose HTTP/1.1\r\nHost: x\r\nGovernor-API-Version: 1\r\nX-Governor-Principal: agent-1\r\nIdempotency-Key: 0000000000001.000000010000000000000001\r\n"
           f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n").encode() + body
    s.sendall(req); data = b""
    while True:
        c = s.recv(65536)
        if not c: break
        data += c
    head, _, payload = data.partition(b"\r\n\r\n")
    out("stranger", True, {"uid": os.getuid(), "result": "ANSWERED", "status": int(head.split()[1]), "body": payload.decode("utf-8", "replace")[:300]})


def run_blocks():
    t = (REL / "OPERATOR_QUICKSTART.md").read_text() if (REL / "OPERATOR_QUICKSTART.md").exists() else (TREE / "release/docs/OPERATOR_QUICKSTART.md").read_text()
    blocks = re.findall(r"```bash quickstart\n(.*?)```", t, re.S)
    w = pathlib.Path("/work/qs"); shutil.rmtree(w, ignore_errors=True); w.mkdir()
    for f in REL.iterdir(): shutil.copy(f, w)
    (w / "qs.sh").write_text("set -euo pipefail\n" + "\n".join(blocks) + "\n")
    r = subprocess.run(["bash", "qs.sh"], cwd=w, capture_output=True, text=True, timeout=900)
    ok = r.returncode == 0 and '"ok": true' in r.stdout and '"state": "SELECTED"' in r.stdout and "cleanly stopped" in r.stdout
    out("quickstart", ok, {"rc": r.returncode, "blocks": len(blocks), "tail": (r.stdout + r.stderr)[-500:]})


def modes():
    bad = {}
    for p in sorted(DEMO.rglob("*")):
        rel = str(p.relative_to(DEMO)); m = stat.S_IMODE(p.stat().st_mode)
        name = p.name
        if rel in ("gate.stderr", "gate.pid") or name.endswith((".state.json", ".window")) or p.is_symlink(): continue
        want = 0o660 if name == "gate.sock" else (0o700 if p.is_dir() else 0o600)
        if m != want: bad[rel] = [oct(m), oct(want)]
    known = {"fin.db", "fin.db.issuer.ledger"}                                                                                 # F-M28: umask-derived, expected
    out("modes", set(bad) <= known, {"exceptions": bad})


def modelock():
    d = pathlib.Path("/work/ml"); shutil.rmtree(d, ignore_errors=True); d.mkdir()
    (d / "bad.json").write_text(json.dumps({"config_version": 1, "operating_mode": "enforcing", "units": []}))
    r = subprocess.run([sys.executable, "-m", "pvpp_governor_service", "--config", str(d / "bad.json"), "--factory", "pvpp_domain_pack.service_factory:factory"], cwd=d, capture_output=True, text=True)
    out("modelock", r.returncode == 2 and r.stderr.strip() == "REFUSED mode: enforcing not available in this build" and sorted(x.name for x in d.iterdir()) == ["bad.json"], {"rc": r.returncode, "stderr": r.stderr.strip()})


def tests():
    env = dict(os.environ, PYTHONPATH="")
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "--no-header", "-p", "no:cacheprovider", "source/tests"], cwd=TREE, capture_output=True, text=True, env=env)
    out("tests", r.returncode == 0, {"rc": r.returncode, "uid": os.getuid(), "tail": r.stdout.strip().splitlines()[-4:]})


def main(a):
    c = a[0] if a else "env"
    if c == "env":
        try: import importlib.metadata as M; v = M.version("pvpp-governor")
        except Exception as e: v = f"NOT INSTALLED ({e})"
        out("env", True, {"uid": os.getuid(), "python": sys.version.split()[0], "pvpp-governor": v, "machine": os.uname().machine})
    elif c == "quickstart": run_blocks()
    elif c == "gate-up": gate_up()
    elif c == "stranger": stranger()
    elif c == "open-socket":
        os.chmod(DEMO, 0o755); os.chmod(DEMO / "gate.sock", 0o666); out("open-socket", True, {"dir": oct(stat.S_IMODE(DEMO.stat().st_mode))})
    elif c == "gate-down":
        pid = int((DEMO / "gate.pid").read_text()); os.kill(pid, signal.SIGTERM); time.sleep(1); out("gate-down", True)
    elif c == "modes": modes()
    elif c == "modelock": modelock()
    elif c == "tests": tests()
    else: sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
