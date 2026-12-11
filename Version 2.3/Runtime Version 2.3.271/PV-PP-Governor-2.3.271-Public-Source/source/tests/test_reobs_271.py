"""Build 2.3.271 controls for CR-271-2 (host re-observation) as amended by Addendum A: the Gate schema v0.4.2, the Runtime acceptance rules for
basis HOST_REOBSERVATION, the pack's observation_freshness, and the demonstration kit's `reobserve`. Author-run, non-independent. Reference test values only.

What is not covered here and is run by the qualification protocol A1 instead: the real Gate process, the connector, Q14 arms A/A2/B/H1-H4, Q18 steps, Mac Docker."""
import copy, hashlib, json, os, pathlib, sqlite3, sys
import pytest
ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
for _d in ("beta_kit_source", "connector_source", "authority_source", "service_source", "gate_source", "pack_source"):
    if str(ROOT / _d) not in sys.path: sys.path.insert(0, str(ROOT / _d))
sys.path.insert(0, os.path.dirname(__file__))
import pack_harness as H                                                   # noqa: E402,F401
import flow_267 as FL                                                      # noqa: E402
from flow_267 import Unit, first                                           # noqa: E402
from pvpp_domain_pack.pack import ReferencePack                            # noqa: E402
from pvpp_governor_gate import gate as GATE                                # noqa: E402

GATE_DIR = pathlib.Path(GATE.__file__).resolve().parent
KEYS = ["cash", "cash_hist", "days_to_overdue", "overdue_count"]


# ------------------------------------------------------------------------------------------------------------------ helpers
def committed(u, idx):
    db = sqlite3.connect(u.store)
    try: return json.loads(db.execute("SELECT body FROM state WHERE idx=?", (idx,)).fetchone()[0])
    finally: db.close()


def base(tmp_path):
    """Unit fin after one governed payment: committed cycle 0, state S with t = 1."""
    st, call = first("A1")["state"], first("A1")["call"]
    u = Unit(tmp_path, "fin", st)
    kind, d = u.decide(u.propose(call["action_type"], call["arguments"]))
    assert d["result"]["state"] == "SELECTED", d
    u.finish(d["result"]["decision_id"])
    return u


def snap(u, obs=1, **over):
    """The Runtime's own committed values with every observation time set to `obs` (a number or a per-key dict), then any override."""
    b = committed(u, u_last(u)); S = copy.deepcopy(b["S"])
    S["obs_t"] = dict(obs) if isinstance(obs, dict) else {k: obs for k in KEYS}
    S.update(over)
    return S


def u_last(u):
    db = sqlite3.connect(u.store)
    try: return db.execute("SELECT MAX(idx) FROM state").fetchone()[0]
    finally: db.close()


def reobs(u, state, sync_id="r1", revision=1, **kw):
    return u.call("STATE-SYNC", state=state, sync_id=sync_id, source_id="host-1", source_revision=revision, observed_at=1010.0,
                  admission_ids=kw.pop("admission_ids", []), **({"basis": "HOST_REOBSERVATION"} if kw.pop("basis", "HOST_REOBSERVATION") else {}), **kw)


def code(res):
    kind, r = res
    return (r["status"], (r.get("refusal") or {}).get("code"), (r.get("refusal") or {}).get("message"))


def accepted(res):
    kind, r = res
    return kind == "RESULT" and r["status"] == "OK" and r["result"]["status"] in ("PENDING", "ALREADY_APPLIED")


def syncs(u):
    return u.syncs()


def advance_reads(u, n):
    """n more governed reads: each commits one cycle (t + 1) and syncs nothing, so obs_t stays where it is."""
    for i in range(n):
        kind, d = u.decide(u.propose("finance.read_ledger", {"account": "operating"}), clock=2000.0 + 10 * i)
        assert d["status"] == "OK" and d["result"]["state"] == "SELECTED", d
        u.finish(d["result"]["decision_id"], clock=2000.0 + 10 * i)


# ------------------------------------------------------------------------------------------------------------------ schema (F6) and Gate constants (F1)
def test_schema_v042_is_new_and_v041_and_older_are_unchanged():
    pins = {"gate_api_v0.4.1.json": "e408917fdec920ced9604e67889f93ae7d04d7e21c270640f969b2daa0001180"}
    for name, sha in pins.items(): assert hashlib.sha256((GATE_DIR / name).read_bytes()).hexdigest() == sha, name
    assert GATE._SCHEMA_FILE == "gate_api_v0.4.2.json"
    assert hashlib.sha256((GATE_DIR / GATE._SCHEMA_FILE).read_bytes()).hexdigest() == GATE._SCHEMA_SHA256
    s = json.load(open(GATE_DIR / "gate_api_v0.4.2.json"))
    assert s["x-draft-version"] == "0.4.2" and s["$id"].endswith(":0.4.2") and s["title"].endswith("v0.4.2")
    assert GATE.SCHEMA["x-draft-version"] == "0.4.2"                        # the Gate loads the new file


def _validator():
    from jsonschema import Draft202012Validator
    s = json.load(open(GATE_DIR / GATE._SCHEMA_FILE))
    return Draft202012Validator({"$ref": "#/$defs/StateSyncRequest", "$defs": s["$defs"]}), s


def _req(**kw):
    r = {"state": {"cash": 1}, "sync_id": "s-1", "source_id": "host-1", "source_revision": 1, "observed_at": 1.0, "admission_ids": ["A-1"]}
    r.update(kw)
    return {k: v for k, v in r.items() if v is not None}


def test_schema_v042_state_sync_request_shapes():
    v, _ = _validator()
    ok = lambda r: v.is_valid(r)
    assert ok(_req())                                                          # as v0.4.1: no basis, one id
    assert ok(_req(basis="EFFECT"))
    assert not ok(_req(admission_ids=[]))                                      # as v0.4.1: an effect sync needs an id (no basis)
    assert not ok(_req(admission_ids=[], basis="EFFECT"))
    assert ok(_req(admission_ids=[], basis="HOST_REOBSERVATION"))
    assert not ok(_req(admission_ids=["A-1"], basis="HOST_REOBSERVATION"))
    assert not ok(_req(basis="OTHER")) and not ok(_req(basis=None, extra=1))   # basis is an enum; additionalProperties stays false
    assert not ok(_req(admission_ids=["A-1", "A-1"]))                          # uniqueItems kept
    assert not ok({k: v_ for k, v_ in _req().items() if k != "admission_ids"})  # admission_ids stays required


def test_schema_v042_differs_from_v041_only_where_declared():
    a = json.load(open(GATE_DIR / "gate_api_v0.4.1.json")); b = json.load(open(GATE_DIR / "gate_api_v0.4.2.json"))
    for k in ("title", "description", "$id", "x-draft-version", "x-review-errata"): a.pop(k), b.pop(k)
    assert a["$defs"]["StateSyncRequest"] != b["$defs"]["StateSyncRequest"]
    a["$defs"].pop("StateSyncRequest"); b["$defs"].pop("StateSyncRequest")
    assert a == b                                                              # nothing else changed: every other definition, route and refusal code is equal


def test_describe_reports_the_schema_the_gate_loads_and_build_label(capsys):
    from pvpp_governor_service import __main__ as M
    argv = sys.argv; sys.argv = ["x", "--describe"]
    try:
        try: M.main()
        except SystemExit: pass
    finally: sys.argv = argv
    d = json.loads(capsys.readouterr().out)
    assert d["schema_file"] == GATE._SCHEMA_FILE and d["schema_sha256"] == GATE._SCHEMA_SHA256 and d["build"] == "2.3.271"
    assert d["gate_files"][GATE._SCHEMA_FILE] == GATE._SCHEMA_SHA256 and d["gate_files"]["gate_api_v0.4.1.json"] == "e408917fdec920ced9604e67889f93ae7d04d7e21c270640f969b2daa0001180"


# ------------------------------------------------------------------------------------------------------------------ pack: observation_freshness (F4)
def fresh_pack():
    return ReferencePack("fin")


def test_pack_freshness_inclusive_at_both_ends_and_future_is_stale():
    p = fresh_pack(); S = {"cash": 1, "cash_hist": [1, 1, 1, 1], "days_to_overdue": None, "overdue_count": 0, "cash_bank": 1}
    at = lambda obs, t: p.observation_freshness(t, {"S": {**S, "obs_t": {k: obs for k in KEYS}}})["stale"]
    assert at(1, 6) == []                                                      # age 5 = the limit: fresh
    assert at(0.5, 6) == KEYS or sorted(at(0.5, 6)) == sorted(KEYS)           # age 5.5: stale
    assert at(6, 6) == []                                                      # age 0: fresh
    assert sorted(at(7, 6)) == sorted(KEYS)                                    # observed in the future: stale
    assert p.observation_freshness(6, {"S": S})["limit"] == 5                  # the pack's own profile limit


def test_pack_freshness_null_is_isolated_by_the_fields_semantics_addendum_clarification_1():
    p = fresh_pack(); good = {"cash": 1, "cash_hist": [1, 1, 1, 1], "days_to_overdue": None, "overdue_count": 0, "cash_bank": 1, "obs_t": {k: 5 for k in KEYS}}
    stale = lambda S: p.observation_freshness(5, {"S": S})["stale"]
    assert stale(good) == []                                                   # days_to_overdue is null and fresh: _fresh_present passes
    for k in ("cash", "cash_hist", "overdue_count"):                           # _fresh: a null value is not fresh
        assert stale({**good, k: None}) == [k], k
    assert stale({k: v for k, v in good.items() if k != "days_to_overdue"}) == ["days_to_overdue"]    # onset key absent: not fresh
    assert stale({**good, "obs_t": {**good["obs_t"], "days_to_overdue": -1}}) == ["days_to_overdue"]   # onset key present but old (age 6 > 5): not fresh
    assert stale({**good, "obs_t": {k: v for k, v in good["obs_t"].items() if k != "cash"}}) == ["cash"]  # unknown observation time


def test_pack_non_freshness_failures_do_not_show_up_as_stale_addendum_clarification_1_group_1():
    p = fresh_pack(); t = 5
    ok = {"cash": 1000, "cash_hist": [1000, 1000, 1000, 1000], "days_to_overdue": None, "overdue_count": 0, "cash_bank": 1000, "obs_t": {k: 5 for k in KEYS}}
    assert p._domain("cash_reserve", ok, t)["evidence"] == "OK"
    short = {**ok, "cash_hist": [1000, 1000, 1000]}                            # short history (k = 4)
    contra = {**ok, "cash_bank": 999}                                          # contradictory value
    assert p._domain("cash_reserve", short, t)["evidence"] == "MISSING" and p._domain("cash_reserve", contra, t)["evidence"] == "CONTRADICTORY"
    assert p.observation_freshness(t, {"S": short})["stale"] == [] and p.observation_freshness(t, {"S": contra})["stale"] == []


def test_pack_freshness_required_set_is_every_domain_key_plus_every_class_key_and_reads_only():
    p = fresh_pack()
    assert ReferencePack._class_state_keys(p.U["classes"]["finance.pay_invoice"]) == {"cash", "overdue_count"}
    assert ReferencePack._class_state_keys(p.U["classes"]["finance.read_ledger"]) == set()
    S = {"cash": 1, "cash_hist": [1] * 4, "days_to_overdue": None, "overdue_count": 0, "cash_bank": 1, "obs_t": {k: 0 for k in KEYS}}
    before, mapping = json.dumps(S, sort_keys=True), p._map
    assert sorted(p.observation_freshness(9, {"S": S})["stale"]) == sorted(KEYS)
    assert json.dumps(S, sort_keys=True) == before and p._map is mapping and p._p is None     # read-only: no mapping bound, state untouched
    assert p.observation_freshness(9, None)["stale"]                           # not a dict: everything is missing, no exception


def test_pack_freshness_includes_a_class_key_that_no_domain_reads(monkeypatch):
    """In the fixture every class key is also a domain key, so only a synthetic class can show the union rule (found by the mutation check: dropping the class loop survived)."""
    p = fresh_pack()
    monkeypatch.setattr(ReferencePack, "_class_state_keys", staticmethod(lambda cls: {"extra_key"}))
    S = {"cash": 1, "cash_hist": [1] * 4, "days_to_overdue": None, "overdue_count": 0, "cash_bank": 1, "obs_t": {k: 9 for k in KEYS}}
    assert p.observation_freshness(9, {"S": S})["stale"] == ["extra_key"]                       # absent: stale
    S["extra_key"] = 5; S["obs_t"]["extra_key"] = 9
    assert p.observation_freshness(9, {"S": S})["stale"] == []                                  # present and stamped: fresh
    S["obs_t"]["extra_key"] = 2
    assert p.observation_freshness(9, {"S": S})["stale"] == ["extra_key"]                       # age 7 > 5: stale


# ------------------------------------------------------------------------------------------------------------------ Runtime acceptance (F3), through the Host
def test_accept_confirm_only_then_the_next_decision_is_made_on_the_refreshed_state_and_the_row_records_basis(tmp_path):
    u = base(tmp_path); S = snap(u)
    res = reobs(u, S)
    assert accepted(res) and res[1]["result"]["status"] == "PENDING"
    assert json.loads(sqlite3.connect(u.store).execute("SELECT request_json FROM state_syncs").fetchone()[0])["basis"] == "HOST_REOBSERVATION"
    assert json.loads(sqlite3.connect(u.store).execute("SELECT admissions_json FROM state_syncs").fetchone()[0]) == []
    kind, d = u.decide(u.propose("finance.read_ledger", {"account": "operating"}), clock=1100.0)
    assert d["result"]["state"] == "SELECTED"
    u.finish(d["result"]["decision_id"], clock=1100.0)
    assert syncs(u)[0][1] == "APPLIED"
    b = committed(u, u_last(u)); assert b["S"] == S                             # the committed state starts from the confirmed snapshot


def test_replaying_the_cycle_that_applied_a_reobservation_matches_the_record(tmp_path):
    """Found by the Build 237 replay control in the first full run: a replayed sync record has no `request`, and the apply-time check must not read one."""
    u = base(tmp_path); assert accepted(reobs(u, snap(u)))
    kind, d = u.decide(u.propose("finance.read_ledger", {"account": "operating"}), clock=1100.0); u.finish(d["result"]["decision_id"], clock=1100.0)
    last = u_last(u)
    report = u.host.runtime.replay(last)
    assert all(report[k]["match"] for k in ("integrity", "orchestration", "operators", "decision", "execution", "transition")), report
    # "reexecution" does not match for any cycle the Host fixture runs (also true for an ordinary effect sync, a Build 270 fact): the control is that it fails
    # for the usual reason (a divergence in the realized event) and not by an exception in the code that reads the synced record, which is what the missing key was.
    diffs = report["reexecution"].get("differences", [])
    assert diffs and all(d.startswith("Divergence:") for d in diffs), diffs


def test_values_that_differ_are_refused_naming_keys_only_and_write_no_row(tmp_path):
    u = base(tmp_path); S = snap(u, cash=12345, overdue_count=7)
    c = code(reobs(u, S))
    assert c[0] == "REFUSED" and c[1] == "STATE_CONFLICT" and "cash" in c[2] and "overdue_count" in c[2]
    assert "12345" not in c[2] and "45000" not in c[2] and syncs(u) == []       # names only, never values
    assert code(reobs(u, snap(u, days_to_overdue=3)))[1] == "STATE_CONFLICT" and syncs(u) == []


def test_key_set_changes_are_refused(tmp_path):
    u = base(tmp_path); S = snap(u)
    missing = {k: v for k, v in S.items() if k != "cash_bank"} if "cash_bank" in S else {k: v for k, v in S.items() if k != "overdue_count"}
    extra = {**S, "surprise": 1}
    assert code(reobs(u, missing))[1] == "INVALID_INPUT" and code(reobs(u, extra, sync_id="r2", revision=2))[1] == "INVALID_INPUT" and syncs(u) == []


def test_observation_times_must_keep_keys_be_numbers_and_move_forward(tmp_path):
    u = base(tmp_path)
    assert code(reobs(u, snap(u, obs=0)))[1] == "STATE_CONFLICT"                          # equal everywhere: no advance
    adv = lambda **kv: snap(u, obs={**{k: 1 for k in KEYS}, **kv})
    b = committed(u, 0); b["S"]["obs_t"] = dict(b["S"]["obs_t"])
    assert code(reobs(u, snap(u, obs={**{k: 1 for k in KEYS}, "cash": -1}), sync_id="r2", revision=2))[1] == "STATE_CONFLICT"   # one key moves back (0 -> -1)
    assert code(reobs(u, snap(u, obs={k: 1 for k in KEYS if k != "cash"}), sync_id="r3", revision=3))[1] == "INVALID_INPUT"     # key set changed
    assert code(reobs(u, snap(u, obs={**{k: 1 for k in KEYS}, "cash": "1"}), sync_id="r4", revision=4))[1] == "INVALID_INPUT"   # not a number
    assert code(reobs(u, snap(u, obs={**{k: 1 for k in KEYS}, "cash": True}), sync_id="r5", revision=5))[1] == "INVALID_INPUT" # bool is not a time
    assert code(reobs(u, {**snap(u), "obs_t": [1]}, sync_id="r6", revision=6))[1] == "INVALID_INPUT"
    assert syncs(u) == [] and adv() is not None


def test_stale_at_the_next_cycle_time_is_refused_and_the_limit_is_inclusive(tmp_path):
    u = base(tmp_path); advance_reads(u, 5)                                       # committed t is now 6; the seed observation times are still 0
    assert committed(u, u_last(u))["t"] == 6
    c = code(reobs(u, snap(u, obs={"cash": 6, "cash_hist": 0, "days_to_overdue": 0, "overdue_count": 1})))
    assert c[1] == "STATE_CONFLICT" and "cash_hist" in c[2] and "days_to_overdue" in c[2] and "cash," not in c[2] and syncs(u) == []   # names the stale keys only
    assert code(reobs(u, snap(u, obs=0.5), sync_id="r2", revision=2))[1] == "STATE_CONFLICT"                                         # age 5.5
    assert accepted(reobs(u, snap(u, obs=1), sync_id="r3", revision=3))                                                              # age exactly 5


def test_replay_of_an_identical_request_is_answered_from_the_record_before_and_after_apply(tmp_path):
    u = base(tmp_path); S = snap(u)
    assert reobs(u, S)[1]["result"]["status"] == "PENDING"
    again = reobs(u, S)
    assert accepted(again) and again[1]["result"]["status"] == "PENDING" and len(syncs(u)) == 1       # pending: same record, no second row
    kind, d = u.decide(u.propose("finance.read_ledger", {"account": "operating"}), clock=1100.0); u.finish(d["result"]["decision_id"], clock=1100.0)
    after = reobs(u, S)
    assert accepted(after) and after[1]["result"]["status"] == "ALREADY_APPLIED" and len(syncs(u)) == 1 and syncs(u)[0][1] == "APPLIED"
    c = code(reobs(u, snap(u, obs=2)))                                                                # same sync id, different bytes
    assert c[0] == "REFUSED" and len(syncs(u)) == 1


def test_a_different_sync_while_one_is_pending_is_still_refused_and_revision_must_rise(tmp_path):
    u = base(tmp_path); S = snap(u)
    assert accepted(reobs(u, S, sync_id="r1", revision=5))
    assert code(reobs(u, snap(u, obs=1.5), sync_id="r2", revision=6))[0] == "REFUSED"                  # only one pending
    kind, d = u.decide(u.propose("finance.read_ledger", {"account": "operating"}), clock=1100.0); u.finish(d["result"]["decision_id"], clock=1100.0)
    assert code(reobs(u, snap(u, obs=2), sync_id="r3", revision=4))[1] == "STATE_STALE"                # revision went backwards


def test_basis_argument_rules(tmp_path):
    u = base(tmp_path); S = snap(u)
    assert code(reobs(u, S, admission_ids=["x"]))[1] == "INVALID_INPUT"                                # HOST_REOBSERVATION takes an empty list
    assert code(reobs(u, S, basis=None, admission_ids=[]))[1] == "INVALID_INPUT"                       # no basis: an effect sync needs an id (as before)
    kind, r = u.call("STATE-SYNC", state=S, sync_id="r9", source_id="host-1", source_revision=9, observed_at=1.0, admission_ids=[], basis="OTHER")
    assert code((kind, r))[1] == "INVALID_INPUT" and syncs(u) == []


def test_effect_basis_is_unchanged_explicit_and_implicit(tmp_path):
    u = base(tmp_path); db = sqlite3.connect(u.store); adm = db.execute("SELECT admission_id FROM admissions").fetchone()[0]
    rep = FL.post_state(committed(u, 0)["S"], {})
    kind, r = u.call("STATE-SYNC", state=rep, sync_id="e1", source_id="host-1", source_revision=1, observed_at=1.0, admission_ids=[adm], basis="EFFECT")
    assert r["status"] == "OK" and r["result"]["status"] == "PENDING"
    row = json.loads(sqlite3.connect(u.store).execute("SELECT request_json FROM state_syncs WHERE sync_id='e1'").fetchone()[0])
    assert "basis" not in row and row["admission_ids"] == [adm]                                         # an effect sync is stored exactly as in Build 270
    # an identical effect request replays through the ordinary path (no early replay: see Addendum A, clarification 2)
    kind, r2 = u.call("STATE-SYNC", state=rep, sync_id="e1", source_id="host-1", source_revision=1, observed_at=1.0, admission_ids=[adm])
    assert r2["status"] == "OK" and len(syncs(u)) == 1


def test_an_effect_request_never_reaches_the_replay_branch(tmp_path, monkeypatch):
    from pvpp_runtime import api
    seen = []
    orig = api.Runtime._check_reobservation
    monkeypatch.setattr(api.Runtime, "_check_reobservation", lambda self, *a: (seen.append(a), orig(self, *a))[1])
    u = base(tmp_path); adm = sqlite3.connect(u.store).execute("SELECT admission_id FROM admissions").fetchone()[0]
    u.call("STATE-SYNC", state=FL.post_state(committed(u, 0)["S"], {}), sync_id="e1", source_id="host-1", source_revision=1, observed_at=1.0, admission_ids=[adm])
    assert seen == []                                                                                    # no re-observation check on an effect sync


def test_the_check_runs_at_acceptance_and_again_when_the_snapshot_is_applied(tmp_path, monkeypatch):
    from pvpp_runtime import api
    calls = []
    orig = api.Runtime._check_reobservation
    monkeypatch.setattr(api.Runtime, "_check_reobservation", lambda self, *a: (calls.append("check"), orig(self, *a))[1])
    u = base(tmp_path); assert accepted(reobs(u, snap(u))) and calls == ["check"]
    kind, d = u.decide(u.propose("finance.read_ledger", {"account": "operating"}), clock=1100.0)
    assert calls == ["check", "check"] and d["result"]["state"] == "SELECTED"                           # acceptance, then apply time (CR rule 9)


def test_adapter_without_the_hook_refuses(tmp_path, monkeypatch):
    monkeypatch.delattr(ReferencePack, "observation_freshness")
    u = base(tmp_path); c = code(reobs(u, snap(u)))
    assert c[1] == "STATE_CONFLICT" and "observation freshness" in c[2] and syncs(u) == []


def test_disagreeing_staleness_limits_refuse(tmp_path, monkeypatch):
    orig = ReferencePack.observation_freshness
    monkeypatch.setattr(ReferencePack, "observation_freshness", lambda self, t, s: {**orig(self, t, s), "limit": 7})
    u = base(tmp_path); c = code(reobs(u, snap(u)))
    assert c[1] == "STATE_CONFLICT" and "limits disagree" in c[2] and syncs(u) == []


def test_a_refusal_is_recorded_and_replays_without_staging(tmp_path):
    u = base(tmp_path); S = snap(u, cash=1)
    first_ = code(reobs(u, S))
    assert first_[1] == "STATE_CONFLICT" and syncs(u) == []
    again = code(reobs(u, S, sync_id="r2", revision=2))
    assert again[1] == "STATE_CONFLICT" and syncs(u) == []


# ------------------------------------------------------------------------------------------------------------------ protocol controls added after the first rehearsal (A1 v0.3 section 3 table)
def test_n3_n5_a_future_stamp_is_refused_and_a_later_observed_at_is_not_freshness(tmp_path):
    u = base(tmp_path); assert committed(u, u_last(u))["t"] == 1
    assert code(reobs(u, snap(u, obs={**{k: 1 for k in KEYS}, "cash": 2})))[1] == "STATE_CONFLICT" and syncs(u) == []               # N3: a stamp ahead of the cycle time
    advance_reads(u, 5)                                                                                                              # t = 6; the seed stamps are 0: age 6 > L = 5
    kind, r = u.call("STATE-SYNC", state=snap(u, obs=0.5), sync_id="n5", source_id="host-1", source_revision=1, observed_at=9.9e9, admission_ids=[], basis="HOST_REOBSERVATION")
    assert code((kind, r))[1] == "STATE_CONFLICT" and syncs(u) == []                                                                 # N5: observed_at is far in the future; the stamps are still stale


def test_n13_a_restart_between_the_refresh_and_the_next_call_keeps_the_staged_refresh(tmp_path):
    u = base(tmp_path); assert accepted(reobs(u, snap(u)))
    u.restart()
    kind, d = u.decide(u.propose("finance.read_ledger", {"account": "operating"}), clock=1100.0)
    assert d["result"]["state"] == "SELECTED"; u.finish(d["result"]["decision_id"], clock=1100.0)
    assert [r[1] for r in syncs(u)] == ["APPLIED"]


def test_n14_a_refresh_on_a_unit_with_no_committed_cycle_is_refused(tmp_path):
    st = first("A1")["state"]; u = Unit(tmp_path, "fin", st)
    S = copy.deepcopy(st); S["obs_t"] = {k: 0 for k in KEYS}
    kind, r = u.call("STATE-SYNC", state=S, sync_id="n14", source_id="host-1", source_revision=1, observed_at=1.0, admission_ids=[], basis="HOST_REOBSERVATION")
    assert not accepted((kind, r)) and syncs(u) == [], (kind, r)


def test_n15_the_shipped_governance_configuration_holds_no_staleness_cap():
    from pvpp_governor_service import _fixture as F
    types = {r.get("type") for r in F.governance()["restrictions"]}
    assert "STALENESS_CAP" not in types, types                                   # a capped configuration is outside the qualified recovery (A1 v0.3, Q18 boundary)


def test_c1_the_refresh_changes_only_obs_t_and_adds_no_trigger_or_selection_record(tmp_path, monkeypatch):
    from pvpp_runtime import api
    from pvpp_runtime.trace import sha as SHA
    u = base(tmp_path); b = committed(u, u_last(u)); S = snap(u)
    db = sqlite3.connect(u.store); n_cycles = db.execute("SELECT COUNT(*) FROM cycles").fetchone()[0]; n_state = db.execute("SELECT COUNT(*) FROM state").fetchone()[0]
    assert accepted(reobs(u, S))
    db = sqlite3.connect(u.store)
    assert db.execute("SELECT COUNT(*) FROM cycles").fetchone()[0] == n_cycles and db.execute("SELECT COUNT(*) FROM state").fetchone()[0] == n_state   # accepting adds no cycle and no state row
    seen = []; orig = api.Runtime._prepare_cycle
    def spy(self, **kw):
        out = orig(self, **kw); seen.append(out[0]); return out
    monkeypatch.setattr(api.Runtime, "_prepare_cycle", spy)
    kind, d = u.decide(u.propose("finance.read_ledger", {"account": "operating"}), clock=1100.0); u.finish(d["result"]["decision_id"], clock=1100.0)
    c = seen[0]
    assert c["pre_act"] == b["Act"] and c["initiating"]["prior_triggers"] == b["prior_triggers"] and c["initiating"]["carried_state"] == list(b["carry"]) and c["K_before"] == SHA(b["K"])
    assert c["S_before"] == S and {k: v for k, v in S.items() if k != "obs_t"} == {k: v for k, v in b["S"].items() if k != "obs_t"}


def test_n16_n18_the_host_binding_holds_for_a_reobservation_request(tmp_path):
    import rig_268 as R
    if not sys.platform.startswith("linux"): pytest.skip("the Gate's socket needs Linux peer credentials")

    class Rig2(R.Rig):
        def write_config(self):
            super().write_config(); cfg = json.load(open(self.cfg_path))
            cfg["principals"].append({"principal_id": "host-2", "certificate_sha256": "f" * 64, "role": "host", "units": ["com"], "source_id": "host-1"})
            json.dump(cfg, open(self.cfg_path, "w"))
    body = lambda **o: {"state": {"cash": 1, "obs_t": {"cash": 0}}, "sync_id": "x1", "source_id": "host-1", "source_revision": 1, "observed_at": 1.0, "admission_ids": [], "basis": "HOST_REOBSERVATION", **o}
    with Rig2(tmp_path / "g", units=("fin", "com")) as g:
        fp = lambda: [g.store_rows(u, f"select * from {t} order by 1") for u in ("fin", "com") for t in ("state_syncs", "cycles", "state")]
        before = fp()
        s16, b16 = g.call("POST", "/v1/units/fin/state-sync", body(), principal="host-2")                       # N16: a host principal scoped to another unit
        s17, b17 = g.call("POST", "/v1/units/fin/state-sync", body(source_id="host-9"), principal="host-1")     # N17: the payload source_id differs from the unit's
        others = [g.call("POST", "/v1/units/fin/state-sync", body(), principal=who) for who in ("agent-1", "prov-1", "rec-1", "probe-1")]   # N18: roles other than host
        assert (s16, b16.get("code")) == (403, "FORBIDDEN") and (s17, b17.get("code")) == (403, "FORBIDDEN"), (b16, b17)
        assert all((s, b.get("code")) == (403, "FORBIDDEN") for s, b in others), others
        assert fp() == before                                                                                    # nothing written by any of them
        s_ok, b_ok = g.call("POST", "/v1/units/fin/state-sync", body(), principal="host-1")                      # the bound host is not turned away as FORBIDDEN (it is judged on its content)
        assert b_ok.get("code") != "FORBIDDEN", (s_ok, b_ok)


def test_a_reobservation_posted_to_the_real_gate_reaches_the_runtime_with_its_basis(tmp_path):
    """The Gate and Host pass `basis` on (the mutation check showed the Host-level controls alone do not see the Gate's copy)."""
    import rig_268 as R
    from test_attacks_269 import Cyc
    if not sys.platform.startswith("linux"): pytest.skip("the Gate's socket needs Linux peer credentials")
    with R.Rig(tmp_path / "g", units=("fin",)) as g:
        Cyc(g).settle()
        S = json.loads(g.store_rows("fin", "select body from state order by idx desc limit 1")[0][0])["S"]
        S["obs_t"] = {k: 1 for k in S["obs_t"]}
        s, b = g.call("POST", "/v1/units/fin/state-sync", {"state": S, "sync_id": "gr1", "source_id": "host-1", "source_revision": 1, "observed_at": 1.0, "admission_ids": [], "basis": "HOST_REOBSERVATION"}, principal="host-1")
        assert s == 200 and b.get("state") == "PENDING", (s, b)
        row = g.store_rows("fin", "select request_json, admissions_json from state_syncs")
        assert len(row) == 1 and json.loads(row[0][0])["basis"] == "HOST_REOBSERVATION" and json.loads(row[0][1]) == []


# ------------------------------------------------------------------------------------------------------------------ kit: reobserve (K1)
@pytest.fixture
def kit(tmp_path, monkeypatch):
    from pvpp_beta_kit import __main__ as K
    from pvpp_mcp_connector import gate as CG
    d = tmp_path / "demo"; K.init(str(d))
    cfg = str(d / "connector.json")
    monkeypatch.setattr(K, "_host_state", lambda _d: json.loads(json.dumps({**K.SEED, "obs_t": {k: 3 for k in KEYS}})))
    calls = []
    def fake(code_=200, body=None, boom=None):
        def call(self, role, path, payload):
            calls.append((role, path, payload))
            if boom: raise boom
            return code_, (body if body is not None else {"state": "PENDING"})
        monkeypatch.setattr(CG.GateClient, "call", call)
    return K, cfg, d, calls, fake, CG


def _state(d): return json.load(open(d / "connector.state.json")) if (d / "connector.state.json").exists() else {"units": {}}


def test_kit_reobserve_success_sends_one_basis_request_saves_the_revision_and_removes_the_intent(kit, capsys):
    K, cfg, d, calls, fake, CG = kit; fake()
    assert K.reobserve(cfg) == 0
    (role, path, body), = calls
    assert role == "host" and path == "/v1/units/fin/state-sync" and body["basis"] == "HOST_REOBSERVATION" and body["admission_ids"] == [] and body["sync_id"] == "fin-1"
    assert _state(d)["units"]["fin"]["sync_revision"] == 1 and not (d / "connector.state.json.reobserve.intent.json").exists()
    assert oct((d / "connector.state.json").stat().st_mode & 0o777) == "0o600"
    ev = [json.loads(l)["event"] for l in capsys.readouterr().out.splitlines()]
    assert ev == ["REOBSERVE_STAGED", "REOBSERVE_OK"]


def test_kit_reobserve_gate_down_or_5xx_keeps_the_intent_and_the_retry_sends_the_same_bytes(kit):
    K, cfg, d, calls, fake, CG = kit; fake(boom=CG.GateDown("UNREACHABLE"))
    assert K.reobserve(cfg) == 75
    intent = d / "connector.state.json.reobserve.intent.json"; assert intent.exists() and oct(intent.stat().st_mode & 0o777) == "0o600"
    assert _state(d)["units"].get("fin", {}).get("sync_revision", 0) == 0                                 # nothing consumed yet
    fake(code_=503, body={"code": "NOT_READY"}); assert K.reobserve(cfg) == 75 and intent.exists()
    fake(); assert K.reobserve(cfg) == 0 and not intent.exists()
    assert calls[0][2] == calls[1][2] == calls[2][2]                                                         # the same request, byte for byte (same sync id, same observed_at)
    assert _state(d)["units"]["fin"]["sync_revision"] == 1


def test_kit_reobserve_resume_after_the_gate_accepted_but_before_the_save_is_one_idempotent_replay(kit, monkeypatch):
    K, cfg, d, calls, fake, CG = kit; fake()
    from pvpp_mcp_connector import store as CS
    real = CS.State.save
    def die(self): raise RuntimeError("cut off after the Gate accepted")
    monkeypatch.setattr(CS.State, "save", die)
    with pytest.raises(RuntimeError): K.reobserve(cfg)
    intent = d / "connector.state.json.reobserve.intent.json"; assert intent.exists() and len(calls) == 1
    monkeypatch.setattr(CS.State, "save", real)
    fake(body={"state": "ALREADY_APPLIED"}); assert K.reobserve(cfg) == 0
    assert calls[0][2] == calls[1][2] and _state(d)["units"]["fin"]["sync_revision"] == 1 and not intent.exists()


def test_kit_reobserve_a_definite_refusal_uses_up_the_revision_and_clears_the_intent(kit, capsys):
    K, cfg, d, calls, fake, CG = kit; fake(code_=409, body={"code": "STATE_CONFLICT", "message": "actual values differ"})
    assert K.reobserve(cfg) == 1
    assert _state(d)["units"]["fin"]["sync_revision"] == 1 and not (d / "connector.state.json.reobserve.intent.json").exists()
    assert json.loads(capsys.readouterr().out.splitlines()[-1])["event"] == "REOBSERVE_REFUSED"
    fake(); K.reobserve(cfg); assert calls[-1][2]["sync_id"] == "fin-2"                                      # the next attempt takes the next revision


def test_kit_reobserve_does_not_run_over_an_open_operation_a_held_lock_an_unreadable_state_or_a_damaged_intent(kit, capsys):
    import fcntl
    K, cfg, d, calls, fake, CG = kit; fake(); sp = d / "connector.state.json"
    sp.write_text(json.dumps({"version": 1, "units": {"fin": {"sync_revision": 4, "open": {"admission_id": "A-1"}}}}))
    assert K.reobserve(cfg) == 2 and calls == [] and json.loads(sp.read_text())["units"]["fin"]["sync_revision"] == 4
    sp.write_text("{not json"); assert K.reobserve(cfg) == 2 and calls == [] and sp.read_text() == "{not json"
    sp.write_text(json.dumps({"version": 1, "units": {}}))
    (d / "connector.state.json.reobserve.intent.json").write_text("{damaged"); assert K.reobserve(cfg) == 2 and calls == []
    os.unlink(d / "connector.state.json.reobserve.intent.json")
    fd = os.open(str(sp) + ".reobserve.lock", os.O_WRONLY | os.O_CREAT, 0o600); fcntl.flock(fd, fcntl.LOCK_EX)
    try: assert K.reobserve(cfg) == 2 and calls == []
    finally: os.close(fd)
    assert all(json.loads(l)["event"] == "REOBSERVE_NOT_RUN" for l in capsys.readouterr().out.splitlines())


def test_kit_demo_server_decline_option_leaves_the_ledger_alone(tmp_path):
    import subprocess
    st = tmp_path / "host.state.json"; json.dump({"cash": 100, "cash_hist": [1, 2, 3, 100], "obs_t": {"cash": 0}}, open(st, "w"))
    def run(extra):
        p = subprocess.run([sys.executable, "-m", "pvpp_beta_kit", "demo-server", "--state", str(st), *extra], input="".join(json.dumps(m) + "\n" for m in (
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "finance.pay_invoice", "arguments": {"amount": 40}}},)), capture_output=True, text=True, timeout=30,
                           env={**os.environ, "PYTHONPATH": os.pathsep.join(str(ROOT / d) for d in ("beta_kit_source", "connector_source", "authority_source", "service_source", "gate_source", "pack_source", "source"))})
        return json.loads(p.stdout.splitlines()[-1])["result"]
    r = run(["--decline-payments"]); assert r["isError"] is True and json.load(open(st))["cash"] == 100
    r = run([]); assert r["isError"] is False and json.load(open(st))["cash"] == 60                         # the stock server still executes the payment (the negative control)
