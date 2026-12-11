"""Build 2.3.269 (U0, F-M16): a fixture provider whose `lookup()` answers from the connector's dispatch ledger.

Why. After REDEEM the Governor holds an admission it cannot settle without a receipt. The reference fixture provider's `lookup()`
returns nothing, so one tool error left the unit unassessed for good (F-M16). The core can already settle such an admission when the
provider's lookup returns a signed receipt (`EFFECT`) or a signed absence statement (`ABSENT`) after the grant has expired plus the
margin (`api.py`, deferred RECONCILE). This provider supplies those answers.

What it is NOT. The ledger is written by the connector, which plays the agent, provider, host and reconciler roles in the Beta (L-roles).
This is the connector vouching for its own record with the public fixture key. It is not an independent effect gateway.

The ledger (`<store>.dispatch`) is append-only JSON lines. Per admission, in order: OPEN (before REDEEM), DISPATCHED (before the call is
forwarded to the tool), RESULT (when the tool answers: SUCCESS, ERROR or RPC_ERROR). The rule for what may be said:
  no OPEN row, a malformed or unterminated ledger, a record mismatch ... nothing (the unit stays unsettled)
  RESULT SUCCESS ......................... a signed receipt (the tool ran; the connector died before posting its receipt)
  OPEN only, or RESULT ERROR/RPC_ERROR .... a signed absence, once the grant has expired plus the margin
  DISPATCHED with no RESULT .............. nothing: the tool may have run (a connector killed mid-call stays stranded)
"""
import json
import math
import os
import time

from pvpp_governor_service import reference as R

SUFFIX = ".dispatch"


def read_rows(path, admission_id):
    """The rows for one admission, or None when the ledger cannot be trusted (unreadable, malformed row, unterminated last line)."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        return []
    except OSError:
        return None
    if raw and not raw.endswith(b"\n"):
        return None                                                  # a write cut short: do not guess
    rows = []
    for line in raw.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            return None
        if not isinstance(row, dict) or not isinstance(row.get("admission_id"), str):
            return None
        if row["admission_id"] == admission_id:
            rows.append(row)
    return rows


def answer(rows, request, now, key, provider_id, margin):
    """What the provider may say about one admission (pure: rows, request, a clock sample and a key in; a dict or None out)."""
    if not rows:
        return None
    opens = [r for r in rows if r.get("event") == "OPEN"]
    if len(opens) != 1:
        return None
    opened = opens[0]
    record_id, effect = opened.get("record_id"), opened.get("effect_sha256")
    if not isinstance(record_id, str) or not isinstance(effect, str) or record_id != request.get("record_id"):
        return None
    dispatched = [r for r in rows if r.get("event") == "DISPATCHED"]
    results = [r for r in rows if r.get("event") == "RESULT"]
    if len(dispatched) > 1 or len(results) > 1 or (results and not dispatched):
        return None
    if results:
        outcome = results[0].get("downstream")
        if outcome == "SUCCESS":
            return key.sign({"provider_id": provider_id, "admission_id": request["admission_id"], "record_id": record_id,
                             "effect_sha256": effect, "status": "EFFECT"})
        if outcome not in ("ERROR", "RPC_ERROR"):
            return None
    elif dispatched:
        return None                                                  # in flight, or killed mid-call: the tool may have run
    grant = request.get("grant")
    valid_until = grant.get("valid_until") if isinstance(grant, dict) else None
    if isinstance(valid_until, bool) or not isinstance(valid_until, (int, float)) or not math.isfinite(valid_until):
        return None
    boundary = valid_until + max(float(margin), 1.0)
    if now <= boundary:
        return {"status": "ABSENT"}                                  # not signed: the core reports GRANT_STILL_REDEEMABLE and a retry time
    times = [r.get("t") for r in rows]
    if any(isinstance(t, bool) or not isinstance(t, (int, float)) or not math.isfinite(t) for t in times):
        return None
    last = max(times)
    as_of = math.nextafter(boundary, math.inf)
    if last > as_of:                                                 # a row after the boundary: say nothing until it is safely in the past
        if now - last <= 2.0:
            return None
        as_of = last
    return key.sign({"provider_id": provider_id, "admission_id": request["admission_id"], "record_id": record_id,
                     "effect_sha256": effect, "status": "ABSENT", "as_of_utc": as_of, "late_start_excluded": True,
                     "in_flight_accounted": True})


class LedgerProvider(R._Provider):
    """The reference fixture provider (never executes) with a `lookup()` that reads the connector's dispatch ledger."""

    def __init__(self, key_, pid, base, margin=1):
        super().__init__(key_, pid, base)
        self.margin = margin
        self.ledger = base + SUFFIX

    def lookup(self, request):
        super().lookup(request)                                      # keeps the fixture's lookup counter
        rows = read_rows(self.ledger, request["admission_id"])
        return None if rows is None else answer(rows, request, time.time(), self.key, self.provider_id, self.margin)
