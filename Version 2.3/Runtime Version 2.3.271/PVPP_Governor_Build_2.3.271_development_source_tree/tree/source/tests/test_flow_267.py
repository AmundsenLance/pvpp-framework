"""Build 2.3.267 controls C-FLOW, C-SYNC, C-DUR and the issuer-through-the-host controls (C-ISS-KEY at the host, V8-V12).
A cycle and its state sync run through the Gate host for each of the three units. Author-run, non-independent."""
import copy, json, os, sqlite3, sys
import pytest
sys.path.insert(0, os.path.dirname(__file__))
import pack_harness as H                                                   # noqa: E402,F401
import flow_267 as FL                                                      # noqa: E402
from flow_267 import Unit, first, post_state                               # noqa: E402
from pvpp_domain_pack.pack import ReferencePack                            # noqa: E402

HIST = {"cash": "cash_hist", "sends_left": "sends_hist", "free_gb": "free_hist"}
SECOND = {"fin": ("finance.read_ledger", {"account": "operating"}),
          "com": ("comms.send_email", {"attachment_class": "internal", "body_ref": "body-2", "recipients": ["a@example.org"]}), "rec": ("records.read_record", {"record_id": "R-1"})}
CASES = [("fin", "A1"), ("com", "A2"), ("rec", "A3")]


def committed(u, idx):
    db = sqlite3.connect(u.store)
    try: return json.loads(db.execute("SELECT body FROM state WHERE idx=?", (idx,)).fetchone()[0])["S"]
    finally: db.close()


def host_report(s):
    s = copy.deepcopy(s)
    for k, h in HIST.items():
        if k in s and h in s: s[h] = s[h][1:] + [s[k]]
    return s


def run_first(tmp_path, unit, sid):
    st, call = first(sid)["state"], first(sid)["call"]
    u = Unit(tmp_path, unit, st)
    pid = u.propose(call["action_type"], call["arguments"])
    kind, d = u.decide(pid)
    assert kind == "RESULT" and d["status"] == "OK" and d["result"]["state"] == "SELECTED", d
    adm = u.finish(d["result"]["decision_id"])
    return u, st, call, adm


# ------------------------------------------------------------------------------------------------------------------ C-FLOW
@pytest.mark.parametrize("unit,sid", CASES)
def test_flow_one_cycle_and_its_state_sync_for_each_unit(tmp_path, unit, sid):
    u, st, call, adm = run_first(tmp_path, unit, sid)
    report = host_report(committed(u, 0))
    kind, r = u.sync(report, [adm])
    assert (kind, r["status"], r["result"]["status"]) == ("RESULT", "OK", "PENDING"), r
    # the next decision (a different email for com, a read for the others) sees the synced state and is selected
    nxt = SECOND[unit]
    pid = u.propose(*nxt)
    kind, d = u.decide(pid, clock=1100.0)
    assert d["status"] == "OK" and d["result"]["state"] == "SELECTED", d
    assert u.syncs()[0][1] == "PENDING"                                  # applied at that cycle's commit, not before
    u.finish(d["result"]["decision_id"], clock=1100.0)
    s = u.syncs()
    assert s[0][1] == "APPLIED" and s[0][2] == s[0][3] == 1
    expected = dict(report)
    if unit == "com": expected["sends_left"] = report["sends_left"] - 1  # the second email is itself a send; everything else is the host's report
    assert committed(u, 1) == expected                                   # the committed state starts from the host's report, not the prediction
    # the runtime's own rows for the steps: operations, a permit, a receipt, reconciliations, the sync
    assert len(u.rows("deferred_operation")) >= 8 and len(u.rows("deferred_permit")) == 2 and len(u.rows("deferred_receipt")) == 2
    assert len(u.rows("reconciliations")) == 2 and len(u.rows("deferred_authority")) >= 2


def test_flow_a_decision_left_open_holds_the_unit_until_it_is_reconciled(tmp_path):
    st, call = first("A1")["state"], first("A1")["call"]
    u = Unit(tmp_path, "fin", st)
    kind, d = u.decide(u.propose(call["action_type"], call["arguments"]))
    kind, busy = u.decide(u.propose(call["action_type"], call["arguments"]), clock=1001.0)
    assert busy["status"] == "REFUSED" and busy["refusal"]["code"] == "UNIT_BUSY"          # V11
    i = u.result("ISSUE", decision_id=d["result"]["decision_id"], clock_sample=1000.0)
    # the agent never acts: after the release window the cycle reconciles with no effect and the unit is free again
    rc = u.result("RECONCILE", admission_id=i["admission_id"], clock_sample=1000.0 + 2000)
    assert rc["state"] in ("RECONCILED_NO_EFFECT",), rc
    kind, d2 = u.decide(u.propose(call["action_type"], call["arguments"]), clock=3100.0)
    assert d2["status"] == "OK", d2


def test_flow_the_synced_state_changes_the_next_decision(tmp_path):
    """Two units identical in every input except what the host reports after the first payment."""
    st, call = first("A1")["state"], first("A1")["call"]
    outs = {}
    for name, cash in (("healthy", 90000), ("drained", 3500)):
        sub = tmp_path / name; sub.mkdir()
        u, _, _, adm = run_first(sub, "fin", "A1")
        rep = host_report({**committed(u, 0), "cash": cash, "cash_bank": cash})
        assert u.sync(rep, [adm])[1]["status"] == "OK"
        pid = u.propose(call["action_type"], {**call["arguments"], "invoice_id": "INV-1002"})
        outs[name] = u.decide(pid, clock=1100.0)[1]
    assert outs["healthy"]["status"] == "OK" and outs["healthy"]["result"]["state"] == "SELECTED", outs["healthy"]
    assert outs["drained"]["status"] == "REFUSED", outs["drained"]


# ------------------------------------------------------------------------------------------------------------------ C-SYNC
def synced_unit(tmp_path):
    u, st, call, adm = run_first(tmp_path, "fin", "A1")
    rep = host_report(committed(u, 0))
    assert u.sync(rep, [adm], sync_id="s1", revision=5)[1]["status"] == "OK"
    pid = u.propose("finance.read_ledger", {"account": "operating"})
    kind, d = u.decide(pid, clock=1100.0); u.finish(d["result"]["decision_id"], clock=1100.0)
    assert u.syncs()[0][1] == "APPLIED"
    return u, rep, adm


def refused(res):
    kind, r = res
    return kind == "RESULT" and r["status"] == "REFUSED"


def test_sync_a_stale_revision_is_refused_and_writes_no_row(tmp_path):
    u, rep, adm = synced_unit(tmp_path)
    n = u.syncs()
    assert refused(u.sync(rep, [adm], sync_id="s2", revision=3)) and u.syncs() == n

def test_sync_a_reused_id_with_a_different_body_is_refused_and_the_row_is_unchanged(tmp_path):
    u, rep, adm = synced_unit(tmp_path)
    n = u.syncs()
    assert refused(u.sync({**rep, "cash": rep["cash"] + 1}, [adm], sync_id="s1", revision=5)) and u.syncs() == n

def test_sync_an_incomplete_snapshot_is_refused_and_writes_no_row(tmp_path):
    u, st, call, adm = run_first(tmp_path, "fin", "A1")
    rep = host_report(committed(u, 0)); rep.pop("cash_bank", None); rep.pop("days_to_overdue")
    assert refused(u.sync(rep, [adm])) and u.syncs() == []

def test_sync_an_unreconciled_admission_is_refused_and_writes_no_row(tmp_path):
    u = Unit(tmp_path, "fin", first("A1")["state"]); call = first("A1")["call"]
    kind, d = u.decide(u.propose(call["action_type"], call["arguments"]))
    i = u.result("ISSUE", decision_id=d["result"]["decision_id"], clock_sample=1000.0)
    assert refused(u.sync(first("A1")["state"], [i["admission_id"]])) and u.syncs() == []
    assert refused(u.sync(first("A1")["state"], ["no-such-admission"])) and u.syncs() == []
    assert refused(u.sync(first("A1")["state"], [])) and u.syncs() == []

def test_sync_a_second_pending_sync_is_refused(tmp_path):          # V10
    u, st, call, adm = run_first(tmp_path, "fin", "A1")
    rep = host_report(committed(u, 0))
    assert u.sync(rep, [adm], sync_id="s1", revision=1)[1]["status"] == "OK"
    before = u.syncs()
    assert refused(u.sync(rep, [adm], sync_id="s2", revision=2)) and u.syncs() == before

# ------------------------------------------------------------------------------------------------------------------ restart (V9) and durability (C-DUR)
def test_restart_between_receipt_and_sync_and_again_after_the_sync(tmp_path):      # V9
    st, call = first("A1")["state"], first("A1")["call"]
    u = Unit(tmp_path, "fin", st)
    kind, d = u.decide(u.propose(call["action_type"], call["arguments"]))
    adm = u.finish(d["result"]["decision_id"])
    u.restart()                                                      # a fresh Host and a fresh pack on the same files
    assert u.host.parked is None, u.host.parked
    rep = host_report(committed(u, 0))
    assert u.sync(rep, [adm])[1]["status"] == "OK"
    u.restart()
    pid = u.propose("finance.read_ledger", {"account": "operating"})
    kind, d2 = u.decide(pid, clock=1100.0)
    assert d2["status"] == "OK" and d2["result"]["state"] == "SELECTED"
    u.finish(d2["result"]["decision_id"], clock=1100.0)
    assert u.syncs()[0][1] == "APPLIED" and committed(u, 1) == rep


def _pack_with_open_decision(tmp_path):
    path = str(tmp_path / "pre.json")
    st, call = first("A1")["state"], first("A1")["call"]
    p = ReferencePack("fin", persist_path=path)
    prop = {"proposal_id": "x", "principal": "p", "action_type": call["action_type"], "arguments": call["arguments"],
            "arguments_sha256": "ab" * 32, "snapshot_id": "fin-t0", "unit_id": "fin"}
    p.bind_proposal(prop, lambda h: None)
    p.evidence("fin-t0", 0, {"S": st})
    return path, p, prop, st

def test_dur_completion_survives_a_restart(tmp_path):
    path, p, prop, st = _pack_with_open_decision(tmp_path)
    eid = p.mapping_result["exec_id"]
    post = copy.deepcopy(st); post["cash"] = st["cash"] - 5000
    assert p.context(eid, "COMPLETION", 1, {"S": post})["at_completion_point"] is True
    q = ReferencePack("fin", persist_path=path)                     # restart: a new object, nothing in memory
    q._lookup = lambda h: prop
    assert q.context(eid, "COMPLETION", 1, {"S": post})["at_completion_point"] is True
    assert q.context(eid, "COMPLETION", 1, {"S": st})["at_completion_point"] is False          # effect not yet applied

@pytest.mark.parametrize("damage", ["missing", "corrupt", "wrong_type", "other_exec_id"])
def test_dur_a_missing_or_bad_file_answers_not_complete(tmp_path, damage):
    path, p, prop, st = _pack_with_open_decision(tmp_path)
    eid = p.mapping_result["exec_id"]
    if damage == "missing": os.remove(path)
    elif damage == "corrupt": open(path, "w").write("{not json")
    elif damage == "wrong_type": open(path, "w").write(json.dumps([1, 2, 3]))
    else: open(path, "w").write(json.dumps({"version": 1, "pre": {"other:abc:EXEC": {"cash": 1}}}))
    post = copy.deepcopy(st); post["cash"] = st["cash"] - 5000
    q = ReferencePack("fin", persist_path=path); q._lookup = lambda h: prop
    assert q.context(eid, "COMPLETION", 1, {"S": post})["at_completion_point"] is False

def test_dur_the_file_is_written_atomically_and_holds_no_secret(tmp_path):
    path, p, prop, st = _pack_with_open_decision(tmp_path)
    assert os.path.exists(path) and not os.path.exists(path + ".tmp")
    body = json.load(open(path))
    assert set(body) == {"version", "pre", "proposals"} and p.mapping_result["exec_id"] in body["pre"]
    assert body["proposals"][p.mapping_result["exec_id"]]["action_type"] == p.mapping_result["class"]


# ------------------------------------------------------------------------------------------------------------------ the issuer behind the host
def test_host_a_missing_key_file_parks_the_unit_at_start(tmp_path):
    u = Unit(tmp_path, "fin", first("A1")["state"], make_key=False)
    assert u.host.parked is not None
    kind, r = u.call("PROPOSE", action_type="finance.read_ledger", arguments={"account": "operating"})
    assert kind == "PARKED"                                          # V8 at start: no unit, no permission

def test_host_a_key_file_that_goes_bad_while_running_issues_nothing(tmp_path):         # V8 while running
    st, call = first("A1")["state"], first("A1")["call"]
    u = Unit(tmp_path, "fin", st)
    os.remove(u.store + ".issuer.key")
    kind, d = u.decide(u.propose(call["action_type"], call["arguments"]))
    assert kind == "RESULT" and d["status"] == "REFUSED", (kind, d)
    assert u.rows("deferred_permit") == []                           # no permit row exists

def test_host_the_issuer_ledger_has_one_record_per_decision(tmp_path):
    u, st, call, adm = run_first(tmp_path, "fin", "A1")
    db = sqlite3.connect(u.store + ".issuer.ledger")
    assert db.execute("SELECT COUNT(*) FROM issued").fetchone()[0] == 1

def test_host_the_adapter_and_config_pins_follow_the_issuer_and_the_key(tmp_path):
    import pvpp_domain_pack.service_factory as SF
    (tmp_path / "x").mkdir(); (tmp_path / "y").mkdir()
    a = Unit(tmp_path / "x", "fin", first("A1")["state"]); b = Unit(tmp_path / "y", "fin", first("A1")["state"])
    assert SF.pins("fin", a.store)["adapter_sha256"] == SF.pins("fin", b.store)["adapter_sha256"]       # same code
    assert SF.pins("fin", a.store)["config_sha256"] != SF.pins("fin", b.store)["config_sha256"]         # different key, different config


def test_flow_repeating_an_identical_call_while_its_episode_is_open_is_decided(tmp_path):
    """Finding F-M14 (pinned in Build 267, FIXED in Build 268A): the core paired an effect to its admission by policy id, and an open
    earlier episode of the same policy also has an admission at CONTINUATION, so the second identical call was ambiguous and refused.
    The pairing now prefers the ENTRY admission for an effect that names only its policy. The 267 pin is replaced by this control
    (the old assertion was ADMISSION_PAIRING_AMBIGUOUS); C-PAIR-* in test_pair_268a.py carry the rest."""
    u, st, call, adm = run_first(tmp_path, "com", "A2")
    assert u.sync(host_report(committed(u, 0)), [adm])[1]["status"] == "OK"
    pid = u.propose(call["action_type"], call["arguments"])
    kind, d = u.decide(pid, clock=1100.0)
    assert d["status"] == "OK" and d["result"]["state"] == "SELECTED", d
    assert len(u.rows("deferred_permit")) == 1                           # the second cycle's permit comes at ISSUE, not at DECIDE


def test_flow_a_different_action_with_the_same_arguments_does_not_hide_an_open_episode(tmp_path):
    """Finding F-M15 (fixed in the pack): the store finds only the latest proposal with given arguments, so a read of R-1 hid the
    open archive of R-1 and the next decision failed with AdapterError. The pack now keeps the proposal it mapped."""
    u, st, call, adm = run_first(tmp_path, "rec", "A3")
    assert u.sync(host_report(committed(u, 0)), [adm])[1]["status"] == "OK"
    pid = u.propose("records.read_record", call["arguments"])           # same arguments as the open archive
    kind, d = u.decide(pid, clock=1100.0)
    assert d["status"] == "OK" and d["result"]["state"] == "SELECTED", d


def test_flow_the_private_key_is_in_no_file_the_unit_writes(tmp_path):
    """C-ISS-KEY, whole-cycle part: after a full cycle and a sync, the key text (base64 and hex) is in no file but the key file."""
    import base64, glob
    u, st, call, adm = run_first(tmp_path, "fin", "A1")
    u.sync(host_report(committed(u, 0)), [adm])
    text = open(u.store + ".issuer.key").read().strip()
    raw = base64.b64decode(text)
    needles = [text.encode(), raw, raw.hex().encode(), base64.urlsafe_b64encode(raw)]
    checked = 0
    for path in glob.glob(u.store + "*"):
        if path.endswith(".issuer.key"): continue
        data = open(path, "rb").read(); checked += 1
        assert not any(n in data for n in needles), path
    assert checked >= 4                                                   # the store, its journal files, the ledger, the pack file, the seed
