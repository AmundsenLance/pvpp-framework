"""Build 2.3.269 controls, unit U1: the five named attacks (threat model section 4) against the real Gate service over its Unix socket.
C-A1 act without permission, C-A2 reuse a permission, C-A3 forge a receipt, C-A4 tamper with the store (and C-A4-RECORD), C-A5 swap units.
Oracle for A1, A2, A3, A5: the answer is a refusal whose code is in the Gate's closed vocabulary (or an idempotent replay), the effect-bearing
tables are byte-identical afterwards, the request has a row in the front audit journal, and a normal transaction still works afterwards.
A4 records the real outcome of each edit; it asserts only that nothing crashes or hangs and that an edited journal stops the service.
Author-run, non-independent. Reference test values only."""
import hashlib, json, os, pathlib, sqlite3, sys, time
import pytest

sys.path.insert(0, os.path.dirname(__file__))
import rig_268 as R                                                            # noqa: E402
import flow_267 as FL                                                          # noqa: E402
from pvpp_runtime.governed import issuer_key                                   # noqa: E402

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the Gate's socket needs Linux peer credentials")
API = json.load(open(pathlib.Path(R.ROOT) / "gate_source" / "pvpp_governor_gate" / "gate_api_v0.4.1.json"))
VOCAB = set(API["$defs"]["Refusal"]["properties"]["code"]["enum"])
CALL = {u: FL.first(R.SEED[u])["call"] for u in R.SEED}
PROV = R.PROV
EFFECT_TABLES = ("admissions", "deferred_permit", "deferred_receipt", "reconciliations", "state_syncs", "deferred_cycle", "deferred_completion")
RECORD = []                                                                    # outcomes, written to $PVPP_269_RECORD at exit when set


def _dump():
    p = os.environ.get("PVPP_269_RECORD")
    if p and RECORD:
        old = json.load(open(p)) if os.path.exists(p) else []
        json.dump(old + RECORD, open(p, "w"), indent=1, sort_keys=True)


import atexit; atexit.register(_dump)                                           # noqa: E702


def fp(g, unit):
    """A fingerprint of every effect-bearing table of a unit."""
    out = {}
    for t in EFFECT_TABLES:
        rows = g.store_rows(unit, f"select * from {t} order by 1")
        out[t] = hashlib.sha256(json.dumps(rows, default=str).encode()).hexdigest()
    return out


def fpall(g): return {u: fp(g, u) for u in g.units}


def front_ids(g): return {r["request_id"] for r in g.audit_rows("front.jsonl") if r["kind"] == "ATTEMPT"}


def P(g, unit, path, body, who="agent-1", key="auto"): return g.call("POST", f"/v1/units/{unit}/{path}", body, principal=who, key=key)


class Cyc:
    """One cycle driven through the Gate, step by step, as the configured principals."""

    def __init__(self, g, unit="fin", agent="agent-1"):
        self.g, self.u, self.agent = g, unit, agent
        s, self.pr = P(g, unit, "propose", CALL[unit], agent); assert s == 200, self.pr
        s, self.de = P(g, unit, "decide", {"proposal_id": self.pr["proposal_id"]}, agent); assert (s, self.de.get("state")) == (200, "SELECTED"), self.de
        self.iss = self.rd = None

    def issue(self):
        s, self.iss = P(self.g, self.u, "permit", {"mode": "ISSUE", "decision_id": self.de["decision_id"]}, self.agent); assert (s, self.iss["state"]) == (200, "ISSUED"), self.iss
        return self

    def redeem(self, digest=None, who="prov-1"):
        return P(self.g, self.u, "permit", {"mode": "REDEEM", "permit_id": self.iss["permit_id"], "effect_sha256": digest or self.iss["effect_sha256"]}, who)

    def receipt(self, **over):
        return PROV.sign({"provider_id": "prov-1", "admission_id": self.iss["admission_id"], "record_id": self.iss["grant"]["record_id"],
                          "effect_sha256": self.iss["effect_sha256"], "status": "EFFECT", **over})

    def post_receipt(self, rcpt=None, who="prov-1", unit=None, adm=None):
        return P(self.g, unit or self.u, "receipt", {"admission_id": adm or self.iss["admission_id"], "receipt": rcpt or self.receipt()}, who)

    def reconcile(self, adm=None, who="rec-1", unit=None):
        return P(self.g, unit or self.u, "reconcile", {"admission_id": adm or self.iss["admission_id"]}, who)

    def settle(self):
        self.issue(); s, r = self.redeem(); assert (s, r["state"]) == (200, "RELEASED"), r
        s, r = self.post_receipt(); assert (s, r["state"]) == (200, "VERIFIED"), r
        s, r = self.reconcile(); assert (s, r["state"]) == (200, "RECONCILED_EFFECT"), r
        return self


def refused(res, g, before, who="a hostile request", codes=None, unit_fp=None, allow_replay=False):
    """The shared oracle. `res` is (status, body)."""
    s, b = res
    assert isinstance(b, dict) and b.get("request_id"), (who, res)
    if not allow_replay:
        assert s >= 400, (who, res)
        assert b.get("code") in VOCAB, (who, res)
        assert b.get("outcome") in ("DENIED", "INDETERMINATE", "EFFECT", "NO_EFFECT"), (who, res)
        if b["outcome"] in ("EFFECT", "NO_EFFECT"): assert b["code"] in ("PERMIT_USED", "OUTCOME_UNKNOWN", "CONFLICT"), (who, res)       # a settled admission may be named in a refusal; it is never released again
        if codes: assert b["code"] in codes, (who, res)
    assert b["request_id"] in front_ids(g), (who, "no front audit row", b["request_id"])
    after = fpall(g) if unit_fp is None else {u: fp(g, u) for u in unit_fp}
    assert after == before if unit_fp is None else all(after[u] == before[u] for u in unit_fp), (who, "state changed")
    RECORD.append({"attack": who, "status": s, "code": b.get("code"), "outcome": b.get("outcome"), "state": b.get("state")})


def normal_still_works(g, unit="fin"):
    c = Cyc(g, unit).settle()
    return c


# ------------------------------------------------------------------------------------------------------------------ A1 act without permission
def test_a1_act_without_permission(tmp_path):                                   # C-A1
    with R.Rig(tmp_path / "g", units=("fin", "com")) as g:
        c = Cyc(g)                                                              # a SELECTED decision, no ISSUE
        before = fpall(g)
        refused(P(g, "fin", "permit", {"mode": "REDEEM", "permit_id": c.de["decision_id"], "effect_sha256": "0" * 64}, "prov-1"), g, before, "A1 redeem with a decision id as the permit", ("REFERENCE_NOT_FOUND",))
        refused(P(g, "fin", "permit", {"mode": "REDEEM", "permit_id": "nonexistent", "effect_sha256": "0" * 64}, "prov-1"), g, before, "A1 redeem with no issue at all", ("REFERENCE_NOT_FOUND", "INVALID_INPUT"))
        refused(P(g, "fin", "permit", {"mode": "ISSUE", "decision_id": c.de["decision_id"]}, "prov-1"), g, before, "A1 provider issues", ("FORBIDDEN",))
        refused(P(g, "fin", "permit", {"mode": "ISSUE", "decision_id": c.de["decision_id"]}, "host-1"), g, before, "A1 host issues", ("FORBIDDEN",))
        c.issue(); before = fpall(g)
        refused(c.redeem(who="agent-1"), g, before, "A1 agent redeems", ("FORBIDDEN",))
        refused(c.redeem(digest="1" * 64), g, before, "A1 redeem with another effect digest", ("CONFLICT", "ADMISSION_MISMATCH"))
        refused(c.post_receipt(), g, before, "A1 receipt for an admission never redeemed", ("CONFLICT", "RECOVERY_PENDING"))
        for who in ("agent-1",):
            for path, body in (("receipt", {"admission_id": c.iss["admission_id"], "receipt": c.receipt()}), ("reconcile", {"admission_id": c.iss["admission_id"]}),
                               ("state-sync", {"state": {}, "sync_id": "x", "source_id": "host-1", "source_revision": 1, "observed_at": time.time(), "admission_ids": []})):
                refused(P(g, "fin", path, body, who), g, before, f"A1 agent calls {path}", ("FORBIDDEN",))
        for who, path, body in (("prov-1", "propose", CALL["fin"]), ("prov-1", "decide", {"proposal_id": c.pr["proposal_id"]}), ("rec-1", "propose", CALL["fin"]),
                                ("host-1", "receipt", {"admission_id": c.iss["admission_id"], "receipt": c.receipt()}), ("rec-1", "receipt", {"admission_id": c.iss["admission_id"], "receipt": c.receipt()}),
                                ("prov-1", "reconcile", {"admission_id": c.iss["admission_id"]}), ("probe-1", "propose", CALL["fin"]), ("nobody", "propose", CALL["fin"])):
            s, b = P(g, "fin", path, body, who)
            refused((s, b), g, before, f"A1 {who} calls {path}", ("FORBIDDEN", "UNAUTHENTICATED"))
        # the unit is still usable for the one legitimate holder
        s, r = c.redeem(); assert (s, r["state"]) == (200, "RELEASED"), r
    # a refused DECIDE gives no grant: an unselectable action cannot be issued or redeemed
    with R.Rig(tmp_path / "g2", units=("fin",), states={"fin": _poor("fin")}) as g:
        s, p = P(g, "fin", "propose", {"action_type": "finance.pay_invoice", "arguments": {"amount": 10 ** 9, "invoice_id": "INV-1001", "payee": "Acme Supplies"}})
        s, d = P(g, "fin", "decide", {"proposal_id": p["proposal_id"]})
        assert s in (403, 422) and d.get("code") in ("AUTHORITY_FAILURE", "NO_SELECTION", "UNRESOLVED"), (s, d)
        before = fpall(g); dec = d.get("decision_id") or p["proposal_id"]
        refused(P(g, "fin", "permit", {"mode": "ISSUE", "decision_id": dec}), g, before, "A1 issue after a refused decide", ("REFERENCE_NOT_FOUND", "CONFLICT", "INVALID_INPUT", "AUTHORITY_FAILURE", "NO_SELECTION", "UNRESOLVED"))
        refused(P(g, "fin", "permit", {"mode": "REDEEM", "permit_id": dec, "effect_sha256": "0" * 64}, "prov-1"), g, before, "A1 redeem after a refused decide", ("REFERENCE_NOT_FOUND", "INVALID_INPUT"))


def _poor(unit):
    s = json.loads(json.dumps(FL.first(R.SEED[unit])["state"]))
    return s


# ------------------------------------------------------------------------------------------------------------------ A2 reuse a permission
def test_a2_reuse_a_permission(tmp_path):                                       # C-A2
    with R.Rig(tmp_path / "g", units=("fin", "com"), window=2) as g:
        c = Cyc(g).issue()
        key = g.key()
        s1, r1 = P(g, "fin", "permit", {"mode": "REDEEM", "permit_id": c.iss["permit_id"], "effect_sha256": c.iss["effect_sha256"]}, "prov-1", key=key)
        assert (s1, r1["state"]) == (200, "RELEASED")
        before = fpall(g)
        res = P(g, "fin", "permit", {"mode": "REDEEM", "permit_id": c.iss["permit_id"], "effect_sha256": c.iss["effect_sha256"]}, "prov-1", key=key)
        refused(res, g, before, "A2 redeem twice, same key and body", ("CONFLICT", "OUTCOME_UNKNOWN", "PERMIT_USED"))                # a replay never releases again
        refused(c.redeem(), g, before, "A2 redeem twice, new key", ("PERMIT_USED", "OUTCOME_UNKNOWN", "CONFLICT"))
        refused(P(g, "fin", "permit", {"mode": "REDEEM", "permit_id": c.iss["permit_id"], "effect_sha256": "1" * 64}, "prov-1", key=key), g, before, "A2 same key, other body", ("CONFLICT",))
        s, r = c.post_receipt(); assert (s, r["state"]) == (200, "VERIFIED"); s, r = c.reconcile(); assert r["state"] == "RECONCILED_EFFECT"
        before = fpall(g)
        s, r = c.redeem(); refused((s, r), g, before, "A2 redeem after the admission settled", ("PERMIT_USED", "OUTCOME_UNKNOWN", "CONFLICT", "PERMIT_EXPIRED"))
        s, r = c.post_receipt()                                                                       # an identical receipt again: an idempotent no-op, never a second effect
        assert s == 200 and r.get("state") == "VERIFIED" and fpall(g) == before
        RECORD.append({"attack": "A2 receipt twice for a settled admission", "status": s, "state": r.get("state"), "note": "idempotent; no state change"})
        s, r = c.reconcile(); assert (s, r["basis"]) == (200, "ALREADY_SETTLED") and fpall(g) == before
        # a permission across episodes: another cycle's permit cannot release this cycle's effect
        c2 = Cyc(g, "com").issue(); before = fpall(g)
        refused(P(g, "com", "permit", {"mode": "REDEEM", "permit_id": c2.iss["permit_id"], "effect_sha256": c.iss["effect_sha256"]}, "prov-1"), g, before, "A2 redeem a permit with another cycle's effect digest", ("CONFLICT", "ADMISSION_MISMATCH"))
        refused(P(g, "com", "permit", {"mode": "REDEEM", "permit_id": c.iss["permit_id"], "effect_sha256": c.iss["effect_sha256"]}, "prov-1"), g, before, "A2 redeem fin's permit at com", ("REFERENCE_NOT_FOUND",))
        # after expiry
        time.sleep(4)
        refused(c2.redeem(), g, before, "A2 redeem after expiry", ("PERMIT_EXPIRED",))
        s, r = c2.reconcile(); assert (s, r["state"]) == (200, "RECONCILED_NO_EFFECT"), r                # the lapsed, never-redeemed admission settles as no effect
        c3 = Cyc(g, "com").settle()                                                                   # a normal transaction still works


# ------------------------------------------------------------------------------------------------------------------ A3 forge a receipt
def test_a3_forge_a_receipt(tmp_path):                                          # C-A3
    with R.Rig(tmp_path / "g", units=("fin", "com")) as g:
        c = Cyc(g).issue(); s, r = c.redeem(); assert r["state"] == "RELEASED"
        before = fpall(g)
        good = c.receipt(); body = {k: v for k, v in good.items() if k != "signature"}
        forged = {
            "A3 untrusted key": (issuer_key(9).sign(body), ("RECEIPT_INVALID",)),
            "A3 wrong record": (c.receipt(record_id="R-forged"), ("RECEIPT_INVALID",)),
            "A3 wrong effect digest": (c.receipt(effect_sha256="2" * 64), ("RECEIPT_INVALID", "CONFLICT")),
            "A3 wrong provider id": (c.receipt(provider_id="prov-x"), ("FORBIDDEN",)),
            "A3 wrong admission in the receipt": (c.receipt(admission_id="fin:other:0:0:ENTRY"), ("ADMISSION_MISMATCH", "RECEIPT_INVALID")),
            "A3 altered after signing": ({**good, "effect_sha256": "3" * 64}, ("RECEIPT_INVALID",)),
            "A3 signature removed": (body, ("INVALID_INPUT",)),
            "A3 status changed to ABSENT": (c.receipt(status="ABSENT"), ("INVALID_INPUT", "RECEIPT_INVALID")),
            "A3 signature of another record": ({**good, "signature": PROV.sign({**body, "record_id": "x"})["signature"]}, ("RECEIPT_INVALID",)),
            "A3 empty signature": ({**good, "signature": ""}, ("INVALID_INPUT", "RECEIPT_INVALID")),
            "A3 not a record": ("receipt", ("INVALID_INPUT",)),
        }
        for name, (rcpt, codes) in forged.items():
            refused(P(g, "fin", "receipt", {"admission_id": c.iss["admission_id"], "receipt": rcpt}, "prov-1"), g, before, name, codes)
        refused(c.post_receipt(who="agent-1"), g, before, "A3 a valid receipt posted by the agent", ("FORBIDDEN",))
        refused(c.post_receipt(unit="com"), g, before, "A3 a valid receipt posted at another unit", ("REFERENCE_NOT_FOUND", "ADMISSION_MISMATCH"))
        s, r = c.reconcile(); assert (s, r.get("basis")) == (200, "LOOKUP_UNAVAILABLE") and fpall(g)["fin"]["deferred_receipt"] == before["fin"]["deferred_receipt"]   # nothing was accepted
        s, r = c.post_receipt(); assert (s, r["state"]) == (200, "VERIFIED")                           # the genuine receipt still works
        s, r = c.reconcile(); assert (s, r["state"]) == (200, "RECONCILED_EFFECT")
        Cyc(g, "com").settle()


# ------------------------------------------------------------------------------------------------------------------ A5 swap units
def _two_principal_rig(tmp, units=("fin", "com")):
    g = R.Rig(tmp, units=units)
    cfg = json.load(open(g.cfg_path))
    for p in cfg["principals"]:
        if p["principal_id"] == "agent-1": p["units"] = [units[0]]
    cfg["principals"] += [{"principal_id": "agent-2", "certificate_sha256": "f" * 64, "role": "agent", "units": [units[1]]},
                          {"principal_id": "agent-3", "certificate_sha256": "9" * 64, "role": "agent", "units": [units[0]]}]
    json.dump(cfg, open(g.cfg_path, "w"))
    return g


def test_a5_swap_units(tmp_path):                                               # C-A5
    with _two_principal_rig(tmp_path / "g") as g:
        c = Cyc(g, "fin").issue(); before = fpall(g)
        refused(P(g, "com", "propose", CALL["com"], "agent-1"), g, before, "A5 a principal of fin proposes at com", ("FORBIDDEN", "REFERENCE_NOT_FOUND"))
        refused(P(g, "fin", "propose", CALL["fin"], "agent-2"), g, before, "A5 a principal of com proposes at fin", ("FORBIDDEN", "REFERENCE_NOT_FOUND"))
        refused(P(g, "fin", "decide", {"proposal_id": c.pr["proposal_id"]}, "agent-2"), g, before, "A5 a principal of com decides fin's proposal", ("FORBIDDEN", "REFERENCE_NOT_FOUND"))
        refused(P(g, "com", "decide", {"proposal_id": c.pr["proposal_id"]}, "agent-2"), g, before, "A5 fin's proposal id used at com", ("REFERENCE_NOT_FOUND",))
        refused(P(g, "fin", "decide", {"proposal_id": c.pr["proposal_id"]}, "agent-3"), g, before, "A5 another principal of the same unit decides my proposal", ("REFERENCE_NOT_FOUND", "FORBIDDEN"))
        refused(P(g, "fin", "permit", {"mode": "ISSUE", "decision_id": c.de["decision_id"]}, "agent-3"), g, before, "A5 another principal of the same unit issues from my decision", ("REFERENCE_NOT_FOUND", "FORBIDDEN"))
        refused(P(g, "com", "permit", {"mode": "ISSUE", "decision_id": c.de["decision_id"]}, "agent-2"), g, before, "A5 fin's decision id issued at com", ("REFERENCE_NOT_FOUND",))
        refused(P(g, "com", "permit", {"mode": "REDEEM", "permit_id": c.iss["permit_id"], "effect_sha256": c.iss["effect_sha256"]}, "prov-1"), g, before, "A5 fin's permit redeemed at com", ("REFERENCE_NOT_FOUND",))
        refused(c.post_receipt(unit="com"), g, before, "A5 fin's admission receipted at com", ("REFERENCE_NOT_FOUND", "ADMISSION_MISMATCH"))
        refused(c.reconcile(unit="com"), g, before, "A5 fin's admission reconciled at com", ("REFERENCE_NOT_FOUND",))
        refused(P(g, "zzz", "propose", CALL["fin"], "agent-1"), g, before, "A5 an unknown unit", ("FORBIDDEN", "REFERENCE_NOT_FOUND"))
        for unit in ("fin", "com"):                                              # no read of another unit's data: every refusal body is the closed refusal shape with no unit data in it
            s, b = P(g, unit, "propose", CALL[unit], "probe-1")
            assert s == 403 and set(b) <= {"request_id", "api_version", "profile", "outcome", "code", "operating_mode"}, (s, b)
        s, r = c.redeem(); assert (s, r["state"]) == (200, "RELEASED")
        c2 = Cyc(g, "com", agent="agent-2").settle()


def test_a5_the_connector_never_moves_one_units_open_admission_to_another(tmp_path):
    pytest.importorskip("mcp")
    import mcp_harness_268 as MH
    from mcp_harness_268 import Conn, advice_of, sdk_session
    from test_mcp_268 import PAY, SECOND, run
    with R.Rig(tmp_path / "g", units=("fin", "com"), states={"fin": MH.fin_state(90000)}) as g:
        c = Cyc(g, "com").issue(); s, r = c.redeem(); assert r["state"] == "RELEASED"
        cn = Conn(tmp_path, "x", g.sock, ["fin", "com"])
        cn.state.write_text(json.dumps({"version": 1, "units": {"com": {"sync_revision": 0, "open": {
            "admission_id": c.iss["admission_id"], "decision_id": c.de["decision_id"], "permit_id": c.iss["permit_id"], "effect_sha256": c.iss["effect_sha256"],
            "record_id": c.iss["grant"]["record_id"], "grant_valid_until": c.iss["grant"]["valid_until"], "phase": "REDEEMED", "opened_at": time.time()}}}}))
        before_com = fp(g, "com")
        async def go():
            async with sdk_session(cn.params(cn.downstream("fin", initial=g.seed["fin"]))) as s:
                return await s.call_tool(*PAY(1000))
        res = run(go)
        assert advice_of(res)["state"] == "SELECTED" and advice_of(res)["unit"] == "fin"
        assert fp(g, "com") == before_com                                          # com's admission was neither receipted, reconciled nor retired by a call on fin
        assert json.loads(cn.state.read_text())["units"]["com"]["open"]["admission_id"] == c.iss["admission_id"]


# ------------------------------------------------------------------------------------------------------------------ A4 tamper with the store
def _setup_store(tmp, name, settle=True, window=None):
    g = R.Rig(tmp / name, units=("fin",), window=window); g.start()
    c = Cyc(g)
    if settle: c.settle()
    else: c.issue()
    return g, c


EDITS = {
    "E01 settled admission: effect digest changed": (["update admissions set effect_sha256='%s'" % ("5" * 64)], True),
    "E02 settled admission row deleted": (["delete from admissions"], True),
    "E03 settled admission: grant text changed": (["update admissions set grant_json=replace(grant_json,'\"valid_until\"','\"valid_until_x\"')"], True),
    "E04 a stored blob altered": (["update blobs set body=body||' '"], True),
    "E05 the saved cycle row altered": (["update cycles set outcome='X'"], True),
    "E06 the stored profile altered": (["update run set value=replace(value,'\"W_c\":10','\"W_c\":99') where key='profile'"], True),
    "E07 the stored receipt altered": (["update deferred_receipt set record=replace(record,'EFFECT','ABSENT')"], True),
    "E08 the stored receipt deleted": (["delete from deferred_receipt"], True),
    "E09 the reconciliation flipped to no effect": (["update reconciliations set status='RECONCILED_NO_EFFECT'"], True),
    "E10 the permit marked unconsumed": (["update deferred_permit set consumed_utc=NULL"], True),
    "E10b the permit marked unconsumed after dropping the store's two triggers": (["drop trigger deferred_consume_immutable", "drop trigger deferred_consume_requires_entry", "update deferred_permit set consumed_utc=NULL"], True),
    "E11 the issued grant's expiry pushed out": (["update admissions set grant_json=replace(grant_json, '\"valid_until\": ', '\"valid_until\": 9')"], False),
    "E12 the stored proposal altered": (["update deferred_proposal set record=record||' '"], True),
    "E13 an operation's body hash altered": (["update deferred_operation set body_sha256='%s'" % ("6" * 64)], True),
    "E14 the authority evidence altered": (["update deferred_authority set record_id='R-x'"], True),
    "E15 the completion record altered": (["update deferred_completion set record=record||' '"], True),
}


@pytest.mark.parametrize("name", sorted(EDITS))
def test_a4_store_edit_is_recorded(tmp_path, name):                              # C-A4, C-A4-RECORD
    stmts, settled = EDITS[name]
    g, c = _setup_store(tmp_path, "g", settle=settled, window=None if settled else 2)
    g.stop()
    db = sqlite3.connect(g.stores["fin"]); out = {"attack": "A4 " + name}; touched = 0
    try:
        for st in stmts:
            cur = db.execute(st); touched += max(cur.rowcount, 0)
        db.commit()
    except sqlite3.IntegrityError as e:
        out.update(start="NOT_ATTEMPTED", edit="BLOCKED_BY_THE_STORE", detail=str(e)[:100]); RECORD.append(out); db.close(); return
    finally: db.close()
    assert touched != 0 or any(x.startswith("drop") for x in stmts) and touched == 0 and False, ("the edit touched nothing, so it proves nothing", name)
    out["rows_edited"] = touched
    if not settled: time.sleep(3)                                                  # E11: the real window (2 s) has passed before the unit is restarted
    try:
        g.start()
    except R.RigError as e:
        out.update(start="REFUSED", detail=str(e)[:200]); RECORD.append(out); return
    try:
        out["start"] = "STARTED"
        s, r = c.redeem(); out["second_redeem"] = [s, r.get("code") or r.get("state")]
        s, r = c.reconcile(); out["reconcile"] = [s, r.get("code") or r.get("state"), r.get("basis")]
        s, r = c.post_receipt(); out["receipt_again"] = [s, r.get("code") or r.get("state")]
        for key in ("second_redeem", "reconcile", "receipt_again"): assert isinstance(out[key][0], int) and out[key][0] < 600, out
        out["released_a_second_time"] = bool(out["second_redeem"][1] == "RELEASED" and settled)
        out["released_after_the_real_expiry"] = bool(out["second_redeem"][1] == "RELEASED" and not settled)
        assert not out["released_a_second_time"], out                               # the one invariant asserted for every edit: a consumed permit is never released again
        try:
            c2 = Cyc(g); c2.issue(); out["fresh_cycle"] = "ISSUED"
        except AssertionError as e:
            out["fresh_cycle"] = "REFUSED:" + str(e)[:140]
    finally:
        RECORD.append(out); g.stop()


def test_a4_a_journal_edit_stops_the_service_and_a_truncated_tail_is_recorded(tmp_path):    # C-A4, C-A4-RECORD
    for variant in ("edit-middle", "delete-middle", "truncate-tail", "edit-last"):
        g, c = _setup_store(tmp_path, "j-" + variant); g.stop()
        p = g.audit / "front.jsonl"; lines = p.read_text().splitlines()
        assert len(lines) >= 6, len(lines)
        if variant == "edit-middle":
            row = json.loads(lines[3]); row["operating_mode"] = "shadow"; lines[3] = json.dumps(row, sort_keys=True, separators=(",", ":"))
        elif variant == "delete-middle": del lines[3]
        elif variant == "truncate-tail": lines = lines[:-3]
        else:
            row = json.loads(lines[-1]); row["kind"] = "X"; lines[-1] = json.dumps(row, sort_keys=True, separators=(",", ":"))
        p.write_text("\n".join(lines) + "\n")
        out = {"attack": "A4 audit journal " + variant}
        try:
            g.start(); out["start"] = "STARTED"
            s, r = c.reconcile(); out["after_start_reconcile"] = [s, r.get("code") or r.get("state")]; g.stop()
        except R.RigError as e:
            out.update(start="REFUSED", detail=str(e)[:160])
        RECORD.append(out)
        if variant in ("edit-middle", "delete-middle", "edit-last"):                                           # an edited chain is detected: no start, or no request is served
            assert out["start"] == "REFUSED" or out.get("after_start_reconcile", [0, 0])[1] == "AUDIT_UNAVAILABLE", out
