"""Build 2.3.270 TM-01: a process that is NOT the configured proxy user talks to the Gate's Unix socket. Needs root to change uid (the test runs a subprocess that drops to uid
10003); skipped, with the reason named, when we are not root. Two layers are tested separately: (1) the socket's own mode (default 0660: a stranger cannot even connect), and
(2) the Gate's SO_PEERCRED check when the socket is opened to everyone (chmod 666): it must refuse with the closed UNAUTHENTICATED reply, change no state and stay up.
Predicted (P-4). Author-run, non-independent. Reference test values only."""
import json, os, shutil, stat, subprocess, sys, tempfile, pathlib
import pytest

sys.path.insert(0, os.path.dirname(__file__))
import rig_268 as R                                                            # noqa: E402

pytestmark = [pytest.mark.skipif(not sys.platform.startswith("linux"), reason="SO_PEERCRED is Linux only"),
              pytest.mark.skipif(os.getuid() != 0, reason="changing uid needs root; run this file as root (the container kit does)")]

PROBE = r'''
import os, socket, sys, json
os.setgroups([]); os.setgid(10003); os.setuid(10003)
path = sys.argv[1]
s = socket.socket(socket.AF_UNIX)
try:
    s.connect(path)
except OSError as e:
    print(json.dumps({"connect_errno": e.errno})); sys.exit(0)
body = json.dumps({"action_type": "finance.pay_invoice", "arguments": {"amount": 1000, "invoice_id": "INV-1001", "payee": "Acme Supplies"}}).encode()
req = (f"POST /v1/units/fin/propose HTTP/1.1\r\nHost: x\r\nGovernor-API-Version: 1\r\nX-Governor-Principal: agent-1\r\nIdempotency-Key: 0000000000001.00000001{1:014d}\r\n"
       f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n").encode() + body
s.sendall(req); data = b""
while True:
    c = s.recv(65536)
    if not c: break
    data += c
head, _, payload = data.partition(b"\r\n\r\n")
print(json.dumps({"status": int(head.split()[1]), "body": payload.decode("utf-8", "replace")}))
'''


def stranger(sock):
    r = subprocess.run([sys.executable, "-c", PROBE, sock], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.fixture
def short_rig():
    d = pathlib.Path(tempfile.mkdtemp(prefix="b270tm01_")); os.chmod(d, 0o755)                      # a stranger must be able to walk to the socket: parents are searchable
    g = R.Rig(d / "r", units=("fin",)); os.chmod(g.tmp, 0o755)
    g.write_config(); g.start()
    try: yield g
    finally: g.stop(); shutil.rmtree(d, ignore_errors=True)


def admissions(g): return g.store_rows("fin", "select count(*) from admissions")[0][0] if os.path.exists(g.stores["fin"]) else 0


def test_tm01_a_stranger_cannot_connect_to_the_socket_in_its_default_mode(short_rig):
    g = short_rig; assert stat.S_IMODE(os.stat(g.sock).st_mode) == 0o660
    r = stranger(g.sock)
    assert r == {"connect_errno": 13}, r                                                           # EACCES
    assert g.proc.poll() is None


def test_tm01_a_stranger_on_an_open_socket_gets_the_closed_refusal_and_changes_nothing(short_rig):
    g = short_rig; before = admissions(g)
    os.chmod(g.sock, 0o666)
    r = stranger(g.sock)
    assert r["status"] in (401, 403), r
    body = json.loads(r["body"]); assert body.get("refusal") == "UNAUTHENTICATED" or body.get("reason") == "UNAUTHENTICATED" or "UNAUTHENTICATED" in r["body"], r
    assert admissions(g) == before and g.proc.poll() is None
    s2, j2 = g.call("POST", "/v1/units/fin/propose", {"action_type": "finance.pay_invoice", "arguments": {"amount": 1000, "invoice_id": "INV-1001", "payee": "Acme Supplies"}})
    assert s2 == 200 and "proposal_id" in j2, (s2, j2)                                             # the Gate still serves its own proxy user, after the stranger
    assert admissions(g) == before                                                                 # (a proposal is not an admission; the stranger's one changed nothing either way)
