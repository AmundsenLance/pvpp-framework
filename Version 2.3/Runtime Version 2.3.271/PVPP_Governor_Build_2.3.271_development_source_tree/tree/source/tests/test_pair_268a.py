"""Build 2.3.268A controls C-PAIR-*: the core's pairing of a realized effect to its admission (F-M14).
Names and intent pinned before any change to the core (protocol v0.1, section 6). Author-run, non-independent (D-10).
Flows run in-process through the Gate host with the Build 267 helpers; the synthetic cases call the pairing functions directly."""
import copy, json, os, sqlite3, sys
import pytest
sys.path.insert(0, os.path.dirname(__file__))
import pack_harness as H                                                   # noqa: E402,F401
import flow_267 as FL                                                      # noqa: E402
import mcp_harness_268 as MH                                               # noqa: E402
from flow_267 import Unit, first                                           # noqa: E402
from test_flow_267 import committed, host_report, run_first                # noqa: E402
from pvpp_runtime import governed as G                                     # noqa: E402

PAY = lambda n: ("finance.pay_invoice", {"amount": n, "invoice_id": "INV-1001", "payee": "Acme Supplies"})        # noqa: E731


def adm(policy, point, start, t=1000.0, unit="fin"):
    episode = f"{policy}@{start}"
    return {"admission_id": f"{unit}:{episode}:{t}:{point}", "unit": unit, "episode": episode, "policy": policy, "point": point, "t": t,
            "record_id": "r", "grant": {"record_id": "r"}, "phase": "RESERVED"}


def phases(u):
    db = sqlite3.connect(u.store)
    try: return {a: p for a, p in db.execute("SELECT admission_id, phase FROM admissions")}
    finally: db.close()


def run_plan(tmp_path, plan):
    """Payments one after another; plan is a list of (amount, flat, extra): `extra` is cash the host loses behind the Governor's back
    during that payment and `flat` makes its cash history flat at the new value. Returns the unit and the (kind, answer) of each decision."""
    s = MH.fin_state(90000); u = Unit(tmp_path, "fin", s); cur = s; clock = 1000.0; out = []
    for i, (a, flat, extra) in enumerate(plan):
        kind, d = u.decide(u.propose(*PAY(a)), clock=clock); out.append((kind, d))
        if d["status"] != "OK": break
        admission = u.finish(d["result"]["decision_id"], clock=clock); clock += 5
        n = copy.deepcopy(cur)
        n["cash"] = cur["cash"] - a - extra
        n["cash_hist"] = [n["cash"]] * 4 if flat else cur["cash_hist"][1:] + [n["cash"]]
        cur = n
        assert u.sync(cur, [admission], sync_id=f"s{i + 1}", revision=i + 1, observed=clock)[1]["status"] == "OK"
    return u, out


def four_payments(tmp_path, amounts=(1000, 1002, 1003, 1004)):
    return run_plan(tmp_path, [(a, i == 2, 83495 if i == 2 else 0) for i, a in enumerate(amounts)])


# ---- the identical repeat: two admissions fit the policy id; the ENTRY is the right one
def test_pair_repeat_an_identical_call_while_its_episode_is_open_is_decided_and_runs_to_reconcile(tmp_path):
    u, st, call, adm0 = run_first(tmp_path, "com", "A2")
    assert u.sync(host_report(committed(u, 0)), [adm0])[1]["status"] == "OK"
    kind, d = u.decide(u.propose(call["action_type"], call["arguments"]), clock=1100.0)
    assert d["status"] == "OK" and d["result"]["state"] == "SELECTED", d
    second = u.finish(d["result"]["decision_id"], clock=1100.0)            # ISSUE, REDEEM, RECEIPT, RECONCILE (the settlement pairing site)
    assert second != adm0 and second.endswith(":ENTRY")
    assert phases(u)[second] == "RECONCILED_EFFECT"


def test_pair_repeat_the_paired_admission_is_the_entry_of_the_new_episode(tmp_path):
    u, st, call, adm0 = run_first(tmp_path, "com", "A2")
    assert u.sync(host_report(committed(u, 0)), [adm0])[1]["status"] == "OK"
    kind, d = u.decide(u.propose(call["action_type"], call["arguments"]), clock=1100.0)
    db = sqlite3.connect(u.store)
    row = db.execute("SELECT record FROM deferred_cycle WHERE decision_id=?", (d["result"]["decision_id"],)).fetchone()
    paired = json.loads(row[0])["admission_id"]
    assert paired != adm0 and paired.endswith(":ENTRY") and "@1:" in paired, paired


# ---- the drain: the framework selects WAIT while the earlier episode continues
def test_pair_drain_a_selected_wait_with_a_continuing_episode_is_a_clean_refusal_not_an_internal_failure(tmp_path):
    u, out = four_payments(tmp_path)
    assert [d["status"] for _, d in out[:3]] == ["OK", "OK", "OK"]
    kind, d = out[3]
    assert d["status"] == "REFUSED" and d["refusal"]["code"] == "AUTHORITY_FAILURE" and "reason" not in d, d   # the WAIT naming (F-M6) is unchanged


def test_pair_drain_the_continuing_admission_is_settled_no_effect_and_earlier_effects_stay_settled(tmp_path):
    u, out = four_payments(tmp_path)
    ph = phases(u)
    entries = [a for a in ph if a.endswith(":ENTRY")]
    assert len(entries) == 3 and all(ph[a] == "RECONCILED_EFFECT" for a in entries), ph
    continuations = [a for a in ph if a.endswith(":CONTINUATION")]
    assert len(continuations) == 1 and ph[continuations[0]] == "RECONCILED_NO_EFFECT", ph


def test_pair_drain_the_unit_still_decides_afterwards_it_is_not_left_failing(tmp_path):
    u, out = four_payments(tmp_path)
    assert out[3][1]["status"] == "REFUSED"
    # a refusal is a terminal decision: a later proposal gets a decision of its own, never an internal failure
    kind, d = u.decide(u.propose(*PAY(1005)), clock=1200.0)
    assert d.get("refusal", {}).get("code") != "INTERNAL_FAILURE" and d.get("reason") != "ADMISSION_PAIRING_AMBIGUOUS", d


# ---- a selected WAIT is never paired with an admission (found while probing the drain; added after the first pinned set)
def test_pair_wait_one_open_episode_of_the_same_policy_does_not_turn_a_wait_into_a_selected_decision(tmp_path):
    u, out = run_plan(tmp_path, [(1003, True, 86000), (1003, False, 0)])
    assert out[0][1]["status"] == "OK"
    kind, d = out[1]
    assert d["status"] == "REFUSED" and d["refusal"]["code"] == "AUTHORITY_FAILURE" and "reason" not in d, d       # never "SELECTED" for a WAIT


def test_pair_wait_two_open_episodes_of_the_same_policy_are_a_clean_refusal_not_an_ambiguity(tmp_path):
    u, out = run_plan(tmp_path, [(1000, False, 0), (1003, True, 83495), (1003, False, 0), (1003, False, 0)])
    assert [d["status"] for _, d in out[:3]] == ["OK", "OK", "OK"]
    kind, d = out[3]
    assert d["status"] == "REFUSED" and d["refusal"]["code"] == "AUTHORITY_FAILURE" and "reason" not in d, d


# ---- the pairing function itself
def test_pair_ambig_two_entries_for_one_event_still_refuse_closed():
    p = "finance-pay_invoice:aa:EXEC"
    assert G._match_effect_admissions([{"policy": p}], [adm(p, "ENTRY", 1), adm(p, "ENTRY", 2)]) == []


def test_pair_ambig_two_continuations_for_one_event_still_refuse_closed():
    p = "finance-pay_invoice:aa:EXEC"
    assert G._match_effect_admissions([{"policy": p}], [adm(p, "CONTINUATION", 1), adm(p, "CONTINUATION", 2)]) == []


def test_pair_g5_a_policy_only_effect_is_still_ambiguous_when_an_entry_and_a_continuation_of_one_policy_are_admitted():
    """Ruling G-5 (qualified), pinned also by tests/e2e/test_e2e_223.py: the core does not guess. The fix is not in the core."""
    p = "finance-pay_invoice:aa:EXEC"
    new, old = adm(p, "ENTRY", 1), adm(p, "CONTINUATION", 0)
    assert G._match_effect_admissions([{"policy": p}], [new, old]) == []
    assert G._match_effect_admissions([{"policy": p}], [old, new]) == []


def test_pair_an_effect_that_names_its_episode_pairs_with_that_entry_even_when_a_continuation_of_the_policy_is_admitted():
    p = "finance-pay_invoice:aa:EXEC"
    new, old = adm(p, "ENTRY", 1), adm(p, "CONTINUATION", 0)
    pairs = G._match_effect_admissions([{"policy": p, "episode": new["episode"]}], [old, new])
    assert [a["admission_id"] for a, e in pairs] == [new["admission_id"]]


def test_pair_pack_the_environment_names_the_episode_of_a_new_entry_as_policy_at_t():
    import test_pack_266 as T
    from pvpp_domain_pack.pack import PackEnvironment
    o, pack = T.run("fin", T.FIN, T.PAY)
    realized = PackEnvironment(pack).realize(7, [], {"S": T.FIN})["realized"]
    assert len(realized) == 1 and realized[0]["policy"] == pack.mapping_result["exec_id"]
    assert realized[0]["episode"] == f"{pack.mapping_result['exec_id']}@7" and realized[0]["event"] == "invoice_paid"
    assert PackEnvironment(pack).realize(7, [], {"S": {}})["realized"] == []          # nothing is invented when the effect cannot be computed


def test_pair_a_continuation_alone_still_pairs_with_a_policy_only_event():
    p = "finance-pay_invoice:aa:EXEC"
    old = adm(p, "CONTINUATION", 0)
    assert [a["admission_id"] for a, e in G._match_effect_admissions([{"policy": p}], [old])] == [old["admission_id"]]


def test_pair_cross_an_effect_never_pairs_with_another_policys_or_another_episodes_admission():
    p, q = "finance-pay_invoice:aa:EXEC", "finance-pay_invoice:bb:EXEC"
    assert G._match_effect_admissions([{"policy": p}], [adm(q, "ENTRY", 1), adm(q, "CONTINUATION", 0)]) == []      # another policy
    a0, a1 = adm(p, "CONTINUATION", 0), adm(p, "ENTRY", 1)
    pairs = G._match_effect_admissions([{"policy": p, "episode": a0["episode"]}], [a0, a1])                         # an event that names its episode
    assert [a["admission_id"] for a, e in pairs] == [a0["admission_id"]]
    assert G._match_effect_admissions([{"policy": p, "episode": f"{p}@9"}], [a0, a1]) == []                         # an episode with no admission


def test_pair_d1_repeated_effects_in_one_cycle_still_pair_one_to_one_by_policy():
    p, q = "finance-pay_invoice:aa:EXEC", "finance-pay_invoice:bb:EXEC"
    ap, aq = adm(p, "ENTRY", 1), adm(q, "ENTRY", 1)
    pairs = G._match_effect_admissions([{"policy": p}, {"policy": q}], [ap, aq])
    assert [a["admission_id"] for a, e in pairs] == [ap["admission_id"], aq["admission_id"]]
    pairs = G._match_effect_admissions([{"policy": p}, {"policy": p}], [ap])        # one admission, two events: both pair (the gate then spends it once)
    assert len(pairs) == 2 and all(a is ap for a, e in pairs)


# ---- the other sites use the same rule
class _Store:
    def __init__(self): self.entered = []
    def enter(self, admission_id, e, digest): self.entered.append(admission_id)
    def set_phase(self, *a): pass


class _Provider:
    def execute(self, adm, e): return {"outcome": "NO_RECEIPT"}


class _Binding:
    def __init__(self, admissions): self.admissions = {a["episode"]: a for a in admissions}


def test_pair_sites_the_gate_step_pairs_the_named_entry_and_still_refuses_an_unnamed_ambiguity():
    p = "finance-pay_invoice:aa:EXEC"
    new, old = adm(p, "ENTRY", 1), adm(p, "CONTINUATION", 0)
    st = _Store()
    realized, unknown, records = G.gate([{"event": "invoice_paid", "policy": p, "episode": new["episode"]}], _Binding([old, new]), _Provider(), st, {})
    assert st.entered == [new["admission_id"]] and records[0]["status"] != "REFUSED_AMBIGUOUS_EPISODE", records
    st2 = _Store()                                                       # unnamed: G-5, refused
    realized, unknown, records = G.gate([{"event": "invoice_paid", "policy": p}], _Binding([old, new]), _Provider(), st2, {})
    assert st2.entered == [] and records[0]["status"] == "REFUSED_AMBIGUOUS_EPISODE", records
