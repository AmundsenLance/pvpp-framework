"""The Gate cycle for one governed tool call, in advisory mode. The connector advises and never blocks: every path here ends with the call
being forwarded. It fails open: if the Governor cannot answer, the call goes through with no grant and the advice says why."""
import hashlib, json, threading, time

from . import signer as S
from .gate import GateDown
from .ledger import Ledgers

SETTLED = ("RECONCILED_EFFECT", "RECONCILED_NO_EFFECT")


class FetchError(Exception):
    pass


class Ctx:
    """One MCP tool call as the connector sees it."""

    def __init__(self, seq, tool, args):
        self.seq, self.tool, self.args = seq, tool, args if isinstance(args, dict) else {}
        self.unit = self.action_type = None
        self.advice = None
        self.visible = True
        self.cycle = None                                           # the open admission when this call holds the unit
        self.steps = []                                             # Gate steps taken since the last journal row
        self.request_ids = []
        self.finish = None
        self.forwarded = False


def args_hash(args):
    return hashlib.sha256(json.dumps(args, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class Governor:
    def __init__(self, cfg, gate, state, journal, signer=None):
        self.cfg, self.gate, self.state, self.journal = cfg, gate, state, journal
        self.signer = signer
        self.inflight = {}                                          # unit -> seq of the call that holds it
        self.lock = threading.Lock()
        self.shadow = cfg["mode"] == "shadow"
        self.ledgers = Ledgers(cfg.get("dispatch_ledgers"))                  # optional: absent means no ledger and the old behavior

    # ------------------------------------------------------------------------------------------------------------ helpers
    def _step(self, ctx, step, role, path, body, recovery=False):
        """One Gate request. Returns (status, body); raises GateDown. Every request is recorded on the context for the journal."""
        try:
            status, js = self.gate.call(role, path, body)
        except GateDown as e:
            ctx.steps.append({"step": step, "http": None, "error": e.code, "code": None, "state": None, "outcome": None, "request_id": None,
                              **({"recovery": True} if recovery else {})})
            raise
        if js.get("operating_mode") == "SHADOW": self.shadow = True
        elif js.get("operating_mode") == "ADVISORY": self.shadow = False
        rid = js.get("request_id")
        if rid: ctx.request_ids.append(rid)
        ctx.steps.append({"step": step, "http": status, "outcome": js.get("outcome"), "code": js.get("code"),
                          "state": js.get("state"), "request_id": rid, **({"recovery": True} if recovery else {})})
        return status, js

    def _advice(self, ctx, state, code=None, **extra):
        a = {"version": 1, "state": state, "code": code, "mode": "SHADOW" if self.shadow else "ADVISORY", "unit": ctx.unit,
             "action_type": ctx.action_type, "passed_through": True, "advisory": True, "request_ids": list(ctx.request_ids)}
        a.update({k: v for k, v in extra.items() if v is not None})
        ctx.advice = a
        ctx.visible = not self.shadow
        return a

    def _unavailable(self, ctx, e):
        return self._advice(ctx, "GOVERNOR_UNAVAILABLE", e.code)

    def _refused(self, ctx, status, js):
        code = js.get("code")
        if status >= 500 or status == 429: return self._advice(ctx, "GOVERNOR_UNAVAILABLE", code or f"HTTP_{status}")
        return self._advice(ctx, "NOT_ADVISED", code or f"HTTP_{status}")

    def _persist(self, unit, **open_fields):
        with self.state.lock:
            u = self.state.unit(unit)
            if open_fields.get("clear"): u["open"] = None
            else:
                u["open"] = {**(u["open"] or {}), **open_fields}
            self.state.save()

    # ------------------------------------------------------------------------------------------------------------ before the call
    def before_call(self, ctx, fetch_state):
        """PROPOSE, DECIDE and (if selected) ISSUE and REDEEM. Sets ctx.advice. Never raises; the call is forwarded afterwards."""
        m = self.cfg["tools"].get(ctx.tool)
        if m is None:
            ctx.visible = not self.shadow
            ctx.advice = {"version": 1, "state": "NOT_GOVERNED", "code": None, "mode": "SHADOW" if self.shadow else "ADVISORY", "unit": None,
                          "action_type": None, "passed_through": True, "advisory": True, "request_ids": []}
            return
        ctx.unit, ctx.action_type = m["unit"], m["action_type"]
        with self.lock:
            if ctx.unit in self.inflight:
                self._advice(ctx, "UNIT_BUSY", "CONNECTOR_CYCLE_OPEN")
                return
            self.inflight[ctx.unit] = ctx.seq
        keep = False
        try:
            blocked = self._recover(ctx, fetch_state)
            if blocked: return
            keep = self._admit(ctx)
        except GateDown as e:
            self._unavailable(ctx, e)
        except Exception as e:                                      # a connector fault must not stop the call
            self._advice(ctx, "GOVERNOR_UNAVAILABLE", "CONNECTOR_FAULT:" + type(e).__name__)
        finally:
            if not keep:
                with self.lock: self.inflight.pop(ctx.unit, None)

    def _admit(self, ctx):
        """Returns True when this call now holds an admission (the caller keeps the unit claimed until the result is finished)."""
        s, pr = self._step(ctx, "PROPOSE", "agent", f"/v1/units/{ctx.unit}/propose", {"action_type": ctx.action_type, "arguments": ctx.args})
        if s != 200 or not pr.get("proposal_id"):
            self._refused(ctx, s, pr); return False
        s, de = self._step(ctx, "DECIDE", "agent", f"/v1/units/{ctx.unit}/decide", {"proposal_id": pr["proposal_id"]})
        if s == 200 and de.get("state") == "OBSERVED":
            self._advice(ctx, "OBSERVED", None); return False         # shadow: the Gate gives no verdict to a caller
        if s == 200 and de.get("state") == "SELECTED" and de.get("decision_id"):
            pass
        elif s in (403, 422) and de.get("code") in ("AUTHORITY_FAILURE", "NO_SELECTION", "UNRESOLVED"):
            self._advice(ctx, "NOT_SELECTED", de.get("code"), decision_id=de.get("decision_id")); return False
        elif s == 409 and de.get("code") == "UNIT_BUSY":
            self._advice(ctx, "UNIT_BUSY", "UNIT_BUSY"); return False
        else:
            self._refused(ctx, s, de); return False
        did = de["decision_id"]
        s, iss = self._step(ctx, "ISSUE", "agent", f"/v1/units/{ctx.unit}/permit", {"mode": "ISSUE", "decision_id": did})
        if s != 200 or iss.get("state") != "ISSUED":
            self._refused(ctx, s, iss); return False
        grant = iss.get("grant") if isinstance(iss.get("grant"), dict) else {}
        op = {"admission_id": iss["admission_id"], "decision_id": did, "permit_id": iss["permit_id"], "effect_sha256": iss["effect_sha256"],
              "record_id": grant.get("record_id"), "grant_valid_until": grant.get("valid_until"), "phase": "ISSUED", "opened_at": time.time(),
              "tool": ctx.tool, "action_type": ctx.action_type, "seq": ctx.seq}
        self._persist(ctx.unit, **op)
        ctx.cycle = op
        self.ledgers.write(ctx.unit, op["admission_id"], "OPEN", record_id=op["record_id"], effect_sha256=op["effect_sha256"])      # before REDEEM
        s, rd = self._step(ctx, "REDEEM", "provider", f"/v1/units/{ctx.unit}/permit",
                           {"mode": "REDEEM", "permit_id": op["permit_id"], "effect_sha256": op["effect_sha256"]})
        if s != 200 or rd.get("state") != "RELEASED":
            self._refused(ctx, s, rd)
            ctx.cycle = None                                        # still ISSUED on disk: retired through the Gate after it lapses
            return False
        self._persist(ctx.unit, phase="REDEEMED")
        ctx.cycle["phase"] = "REDEEMED"
        self._advice(ctx, "SELECTED", None, decision_id=did, admission_id=op["admission_id"])
        return True

    # ------------------------------------------------------------------------------------------------------------ leftovers
    def _recover(self, ctx, fetch_state):
        """An admission left open by an earlier call or an earlier process. Returns True when the unit is not free (advice is set)."""
        u = self.state.unit(ctx.unit); op = u.get("open")
        if not op: return False
        try:
            if op["phase"] == "RECONCILED":
                return self._sync(ctx, op, fetch_state, recovery=True)
            s, rc = self._step(ctx, "RECONCILE", "reconciler", f"/v1/units/{ctx.unit}/reconcile", {"admission_id": op["admission_id"]}, recovery=True)
        except GateDown as e:
            self._unavailable(ctx, e); return True
        if s == 200 and rc.get("state") in SETTLED:
            if rc["state"] == "RECONCILED_EFFECT" and op["phase"] in ("REDEEMED", "RECEIPTED"):
                self._persist(ctx.unit, phase="RECONCILED")
                return self._sync(ctx, {**op, "phase": "RECONCILED"}, fetch_state, recovery=True)
            self._persist(ctx.unit, clear=True)
            return False
        basis = rc.get("basis") or rc.get("code")
        if s == 200 and basis == "LOOKUP_UNAVAILABLE": self._advice(ctx, "UNIT_STRANDED", basis, admission_id=op["admission_id"])
        else: self._advice(ctx, "UNIT_BUSY", basis or f"HTTP_{s}", admission_id=op["admission_id"])
        return True

    # ------------------------------------------------------------------------------------------------------------ after the call
    def after_result(self, ctx, outcome, fetch_state):
        """RECEIPT, RECONCILE, STATE-SYNC for a call that held an admission. Sets ctx.finish. Never raises. Releases the unit."""
        try:
            if ctx.cycle is None: return
            if outcome != "SUCCESS":
                ctx.finish = "NO_RECEIPT:" + outcome; return                    # the tool did not succeed: nothing to vouch for; the admission stays open
            op, deadline = ctx.cycle, time.monotonic() + self.cfg["finish_budget_s"]
            try:
                rcpt = S.receipt(self.signer, self.cfg["provider_id"], op["admission_id"], op["record_id"], op["effect_sha256"])
                s, js = self._step(ctx, "RECEIPT", "provider", f"/v1/units/{ctx.unit}/receipt", {"admission_id": op["admission_id"], "receipt": rcpt})
                if s != 200 or js.get("state") != "VERIFIED":
                    ctx.finish = f"INCOMPLETE:RECEIPT:{js.get('code') or s}"; return
                self._persist(ctx.unit, phase="RECEIPTED")
                if time.monotonic() > deadline: ctx.finish = "INCOMPLETE:BUDGET"; return
                s, js = self._step(ctx, "RECONCILE", "reconciler", f"/v1/units/{ctx.unit}/reconcile", {"admission_id": op["admission_id"]})
                if s != 200 or js.get("state") != "RECONCILED_EFFECT":
                    ctx.finish = f"INCOMPLETE:RECONCILE:{js.get('basis') or js.get('code') or s}"; return
                self._persist(ctx.unit, phase="RECONCILED")
                if time.monotonic() > deadline: ctx.finish = "INCOMPLETE:BUDGET"; return
                self._sync(ctx, {**op, "phase": "RECONCILED"}, fetch_state, recovery=False)
            except GateDown as e:
                ctx.finish = f"INCOMPLETE:GATE:{e.code}"
        except Exception as e:
            ctx.finish = "INCOMPLETE:CONNECTOR_FAULT:" + type(e).__name__
        finally:
            if ctx.finish is None: ctx.finish = "COMPLETE"
            if ctx.unit:
                with self.lock: self.inflight.pop(ctx.unit, None)

    def _sync(self, ctx, op, fetch_state, recovery):
        """STATE-SYNC from the host's own report. Returns True if this is a recovery that left the unit not free (it does not, so False)."""
        tool = self.cfg["state_tools"].get(ctx.unit)
        if not tool:
            self._persist(ctx.unit, clear=True)
            if not recovery: ctx.finish = "COMPLETE:NO_STATE_TOOL"
            return False
        try:
            st = fetch_state(ctx.unit, tool)
        except FetchError as e:
            if not recovery: ctx.finish = f"INCOMPLETE:STATE_REPORT:{e}"
            else: self._advice(ctx, "UNIT_BUSY", "STATE_REPORT_UNAVAILABLE", admission_id=op["admission_id"]); return True
            return False
        rev = self.state.unit(ctx.unit)["sync_revision"] + 1
        try:
            s, js = self._step(ctx, "STATE-SYNC", "host", f"/v1/units/{ctx.unit}/state-sync",
                               {"state": st, "sync_id": f"{ctx.unit}-{rev}", "source_id": self.cfg["source_id"], "source_revision": rev,
                                "observed_at": time.time(), "admission_ids": [op["admission_id"]]}, recovery=recovery)
        except GateDown as e:
            if not recovery: ctx.finish = f"INCOMPLETE:GATE:{e.code}"
            else: self._unavailable(ctx, e); return True
            return False
        if s == 200 and js.get("state") in ("PENDING", "ALREADY_APPLIED"):
            with self.state.lock:
                self.state.unit(ctx.unit)["sync_revision"] = rev
            self._persist(ctx.unit, clear=True)
            return False
        if s >= 500 or s == 429:                                   # try again on a later call
            if not recovery: ctx.finish = f"INCOMPLETE:STATE-SYNC:{js.get('code') or s}"
            else: self._advice(ctx, "UNIT_BUSY", js.get("code") or f"HTTP_{s}", admission_id=op["admission_id"]); return True
            return False
        # a refusal that will not change on retry (a second pending sync, a stale revision, an incomplete snapshot): record it and let the unit go
        with self.state.lock:
            self.state.unit(ctx.unit)["sync_revision"] = rev
        self._persist(ctx.unit, clear=True)
        if not recovery: ctx.finish = f"INCOMPLETE:STATE-SYNC:{js.get('code') or s}"
        return False
