"""Build 2.3.267 test helpers: a Gate host running the reference pack with the reference issuer, driven one operation at a time.
Author-run, non-independent. Reference test values only."""
import copy, json, os, sqlite3, sys
sys.path.insert(0, os.path.dirname(__file__))
import pack_harness as H                                                   # noqa: E402,F401
from pvpp_governor_gate.host import Host                                   # noqa: E402
from pvpp_governor_gate.gate import _SCHEMA_SHA256                         # noqa: E402
from pvpp_domain_pack import service_factory as SF                         # noqa: E402
from pvpp_authority_ref import keygen                                      # noqa: E402

SHEET = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "golden", "derivation_sheet.json")))
SC = {s["id"]: s for s in SHEET["scenarios"]}
PROV = SF.F.PROV


def first(sid): return SC[sid]["cycles"][0]


class Unit:
    """One hosted unit: state seed, issuer key, store, Host. `restart()` builds a new Host on the same files."""

    def __init__(self, tmp, unit, state, make_key=True):
        self.unit, self.store = unit, str(tmp / f"{unit}.db")
        with open(self.store + ".state.json", "w") as f: json.dump(state, f)
        if make_key: keygen(self.store + ".issuer.key")
        self.n, self.log = 0, []
        self.host = None
        self.restart()

    def restart(self):
        try:
            pins = SF.pins(self.unit, self.store)
        except Exception:                                    # no usable key: the pins cannot be computed; the host must park
            pins = {"adapter_sha256": "0" * 64, "config_sha256": "0" * 64}
        self.cfg = {"unit_id": self.unit, "store_path": self.store, "schema_sha256": _SCHEMA_SHA256, **pins}
        self.host = Host(self.cfg, SF.factory)
        return self.host

    def call(self, op, **params):
        self.n += 1; k = f"k{self.n}"
        kind, r = self.host.handle({"ref": H.ref(op, k, k, self.unit), "operation": op, "params": params})
        self.log.append((op, kind, r))
        return kind, r

    def result(self, op, **params):
        kind, r = self.call(op, **params)
        assert kind == "RESULT" and r["status"] == "OK", (op, kind, r)
        return r["result"]

    def propose(self, action_type, arguments):
        return self.result("PROPOSE", action_type=action_type, arguments=arguments)["proposal_id"]

    def decide(self, proposal_id, clock=1000.0):
        return self.call("DECIDE", proposal_id=proposal_id, clock_sample=clock)

    def finish(self, decision_id, clock=1000.0):
        """ISSUE, REDEEM, RECEIPT, RECONCILE for one selected decision. Returns the admission id."""
        i = self.result("ISSUE", decision_id=decision_id, clock_sample=clock)
        self.result("REDEEM", permit_id=i["permit_id"], provider_id="prov-1", effect_sha256=i["effect_sha256"], clock_sample=clock + 1)
        adm = i["admission_id"]
        receipt = PROV.sign({"provider_id": "prov-1", "admission_id": adm, "record_id": i["grant"]["record_id"],
                             "effect_sha256": i["effect_sha256"], "status": "EFFECT"})
        self.result("RECEIPT", admission_id=adm, receipt=receipt)
        rc = self.result("RECONCILE", admission_id=adm, clock_sample=clock + 2)
        assert rc["state"] == "RECONCILED_EFFECT", rc
        return adm

    def sync(self, state, adm_ids, sync_id="s1", revision=1, observed=1010.0):
        return self.call("STATE-SYNC", state=state, sync_id=sync_id, source_id="host-1", source_revision=revision,
                         observed_at=observed, admission_ids=list(adm_ids))

    def rows(self, table):
        db = sqlite3.connect(self.store)
        try: return db.execute(f"SELECT * FROM {table}").fetchall()
        finally: db.close()

    def syncs(self):
        db = sqlite3.connect(self.store)
        try: return db.execute("SELECT sync_id,status,applied_cycle,target_cycle,body_sha256 FROM state_syncs ORDER BY rowid").fetchall()
        finally: db.close()


def post_state(state, delta):
    """The host's report after an effect: each key moved by delta, history rolled forward."""
    s = copy.deepcopy(state)
    for k, d in delta.items(): s[k] = s[k] + d
    if "cash_hist" in s: s["cash_hist"] = s["cash_hist"][1:] + [s["cash"]]
    return s
