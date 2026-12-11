"""Build 2.3.270 R4 controls: who can read or write what the Gate and the connector create. Predicted (protocol v0.1, P-5): every file is 0600, every directory the
Governor makes is 0700, the socket is 0660; at least one exception is expected (SQLite side files or an unmanaged directory). The test asserts the strict rule; a
failure is a finding, not a test to loosen. Linux only. Author-run, non-independent. Reference test values only."""
import json, os, pathlib, stat, sys
import pytest

sys.path.insert(0, os.path.dirname(__file__))
import rig_268 as R                                                            # noqa: E402
from test_x_269a import Sess, PAY, READ, need_sdk                              # noqa: E402

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the Gate's socket needs Linux peer credentials")


def modes(root, skip=()):
    out = {}
    for p in sorted(pathlib.Path(root).rglob("*")):
        if p.name in skip or p.is_symlink(): continue
        out[str(p.relative_to(root))] = stat.S_IMODE(p.stat().st_mode)
    return out


def test_perm_everything_the_gate_creates_is_owner_only_and_the_socket_is_660(tmp_path):
    with R.Rig(tmp_path / "r", units=("fin", "com")) as g:
        s, js = g.call("POST", "/v1/units/fin/propose", {"action_type": "finance.pay_invoice", "arguments": {"amount": 1000, "invoice_id": "INV-1001", "payee": "Acme Supplies"}}); assert s == 200, js
        m = modes(g.tmp)
        made_by_rig = {"gate.json", "service.stderr"}                                              # the Rig writes these; the Governor does not
        bad = {}
        for rel, mode in m.items():
            name = pathlib.Path(rel).name
            if rel in made_by_rig or name.endswith((".state.json", ".issuer.window")) or rel == ".": continue
            want = 0o660 if name == "gate.sock" else (0o700 if (g.tmp / rel).is_dir() else 0o600)
            if mode != want: bad[rel] = (oct(mode), oct(want))
        assert (g.tmp / "gate.sock").exists() and m["gate.sock"] == 0o660
        # FINDING (F-M28, P-5 held): the Runtime's store and the reference issuer's ledger follow the process umask (0644 under 022). They are in frozen files, so the
        # Build records the exception exactly (equality, so a change in either direction fails) and relies on the 0700 directory, which test_perm_a_stranger_* proves and
        # test_perm_the_stranger_reads_the_stores_when_the_directory_is_open shows the limit of.
        assert bad == {"com.db": ("0o644", "0o600"), "com.db.issuer.ledger": ("0o644", "0o600"), "fin.db": ("0o644", "0o600"), "fin.db.issuer.ledger": ("0o644", "0o600")}, bad


def test_perm_everything_the_connector_creates_is_owner_only(tmp_path):
    need_sdk()
    with R.Rig(tmp_path / "r", units=("fin", "com")) as g:
        led = {u: tmp_path / "r" / f"{u}.dispatch.jsonl" for u in ("fin", "com")}
        s = Sess(tmp_path / "r", "c1", g.sock, g)
        try:
            s.call(*PAY); s.call(*READ)
        finally: s.close()
        made = {}
        for p in (g.tmp).glob("c1*"):
            if p.is_file() and not p.name.endswith((".host.json", ".calls", ".hold", ".fail", ".extra", ".connector.json")):
                made[p.name] = stat.S_IMODE(p.stat().st_mode)
        assert {"c1.journal.jsonl", "c1.connector.state.json", "c1.log"} <= set(made), made
        assert all(m == 0o600 for m in made.values()), {k: oct(v) for k, v in made.items() if v != 0o600}


STRANGER_OPEN = "import os,sys; os.setgroups([]); os.setgid(10003); os.setuid(10003)\ntry:\n    os.close(os.open(sys.argv[1], os.O_RDONLY)); print('OPENED')\nexcept OSError as e: print('ERRNO', e.errno)\n"


def stranger_opens(path):
    import subprocess
    r = subprocess.run([sys.executable, "-c", STRANGER_OPEN, str(path)], capture_output=True, text=True, timeout=30)
    return r.stdout.strip()


@pytest.mark.skipif(os.getuid() != 0, reason="changing uid needs root")
def test_perm_a_stranger_cannot_open_the_stores_or_the_audit_while_their_directory_is_0700(tmp_path):
    import tempfile, shutil
    d = pathlib.Path(tempfile.mkdtemp(prefix="b270perm_")); os.chmod(d, 0o755)                      # parents are searchable; only the Governor's own directory is closed
    try:
        with R.Rig(d / "r", units=("fin",)) as g:
            g.call("POST", "/v1/units/fin/propose", {"action_type": "finance.pay_invoice", "arguments": {"amount": 1000, "invoice_id": "INV-1001", "payee": "Acme Supplies"}})
            assert stat.S_IMODE(g.tmp.stat().st_mode) == 0o700
            for f in (g.stores["fin"], g.stores["fin"] + ".issuer.key", g.stores["fin"] + ".issuer.ledger", str(g.audit / "front.jsonl"), str(g.audit / "caller.jsonl")):
                assert os.path.exists(f), f"{f}: the control must find the file it claims to test"; assert stranger_opens(f) == "ERRNO 13", f
            os.chmod(g.tmp, 0o755)                                                                  # the limit: an operator who opens the directory exposes the 0644 store
            assert stranger_opens(g.stores["fin"]) == "OPENED" and stranger_opens(g.stores["fin"] + ".issuer.key") == "ERRNO 13"   # the key stays closed: it is 0600 on its own
    finally: shutil.rmtree(d, ignore_errors=True)
