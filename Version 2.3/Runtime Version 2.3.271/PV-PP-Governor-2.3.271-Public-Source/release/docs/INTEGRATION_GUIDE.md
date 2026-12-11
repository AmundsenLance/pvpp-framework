# Integration Guide: the Governor connector (Beta 0.9.0b2)

**Advisory mode only.** The connector never blocks or changes a tool call (its Gate work adds latency: see `BETA_LIMITS.md`, item 16), and the Governor is **not a safety system** (see `BETA_LIMITS.md`). This guide is for
someone putting the connector of the Productive Value–Productive Power (PV-PP) framework's Governor in front of an MCP tool server. It describes what the connector does,
what it needs from the host, its configuration, and the advice it attaches.

## 1. What the connector does

`python -m pvpp_mcp_connector --config CONFIG.json -- DOWNSTREAM_COMMAND [ARGS...]` is a stdio proxy. The agent's MCP client talks to it as if it were the tool server; it
starts the real tool server (`DOWNSTREAM_COMMAND`) as a child and forwards every message in both directions. For a `tools/call` of a **governed** tool it also runs the Gate
cycle for that call (PROPOSE, DECIDE, ISSUE, REDEEM before the call; RECEIPT, RECONCILE and STATE-SYNC after it), and adds **advice** to the result. Whatever the Gate says,
**the call is forwarded.** If the Gate cannot be reached or the connector itself faults, the connector is built to **fail open**: the call goes through and the advice says why
(`GOVERNOR_UNAVAILABLE`). Ungoverned tools and every other message pass through byte for byte.

## 2. What the host must provide

- **A state tool** for each governed unit: a tool on the downstream server that returns the unit's **absolute state** (not a change) in `structuredContent.state`. The
  connector calls it after each governed call to synchronise the Gate. Name it in `state_tools`.
- **Tool names and action types.** Each governed tool maps to a unit and an action type that the unit's configuration in the Gate names.
- **A Gate** (`python -m pvpp_governor_service`) configured with the same units, principals and a Unix socket whose owner is the user the connector runs as
  (`expected_proxy_uid`). The Beta's pack and issuer are fixtures (`BETA_LIMITS.md`, item 4).

## 3. Configuration

One JSON object. The connector validates it at start and refuses to run on any error (exit 2, nothing written).

| Key | Meaning |
|---|---|
| `gate_socket` | Path of the Gate's Unix socket |
| `principals` | `agent`, `provider`, `host`, `reconciler` (ids the Gate knows), and optionally `probe` (used only by `health`) |
| `source_id` | The host's id, as the Gate's unit configuration names it |
| `mode` | `advisory` (default) or `shadow` (assesses and journals, but adds no advice to results). `enforcing` is refused |
| `tools` | Tool name → `{unit, action_type}` for each governed tool |
| `state_tools` | Unit → name of its state tool |
| `journal_path`, `state_path` | The connector's journal (append-only, 0600) and its state file (0600) |
| `log_path` | Optional structured log (0600), fixed fields, no arguments or hashes |
| `dispatch_ledgers` | Optional unit → path of the dispatch ledger (`<store>.dispatch`). The provider reads it to tell "the tool ran" from "the tool did not run"; set it for every unit whose tool can fail |
| `advice_text_block` | `true` (default) adds one text block with the advice in words, besides the structured `_meta` entry |
| `gate_timeout_s`, `state_tool_timeout_s`, `finish_budget_s` | Timeouts in seconds (defaults 5, 5, 20) |

A complete example for one unit:

```json connector-config
{
  "gate_socket": "/srv/pvpp/gate.sock",
  "principals": {"agent": "agent-1", "provider": "prov-1", "host": "host-1", "reconciler": "rec-1", "probe": "probe-1"},
  "source_id": "host-1",
  "mode": "advisory",
  "tools": {
    "finance.pay_invoice": {"unit": "fin", "action_type": "finance.pay_invoice"},
    "finance.read_ledger": {"unit": "fin", "action_type": "finance.read_ledger"}
  },
  "state_tools": {"fin": "host.report_state"},
  "journal_path": "/srv/pvpp/connector.journal.jsonl",
  "state_path": "/srv/pvpp/connector.state.json",
  "log_path": "/srv/pvpp/connector.log",
  "dispatch_ledgers": {"fin": "/srv/pvpp/fin.db.dispatch"},
  "advice_text_block": true,
  "gate_timeout_s": 5,
  "state_tool_timeout_s": 5,
  "finish_budget_s": 20
}
```

## 4. The advice

The advice is added to the result's `_meta` under the key `pvpp.governor/advice`, and (unless `advice_text_block` is false) as one extra text block that starts with
`[PV-PP Governor advisory]`. Its `state` is one of:

| State | Meaning |
|---|---|
| `SELECTED` | The Governor would allow this call |
| `NOT_SELECTED` | The Governor would not allow it (the `code` says why). **The call was still made** |
| `OBSERVED` | Observed only |
| `NOT_GOVERNED` | The tool is not in `tools` |
| `UNIT_BUSY` | The unit has a cycle open (another call is running, or an earlier cycle was not settled), so this call was not assessed |
| `UNIT_STRANDED` | The unit holds an admission the Governor cannot settle, so this call was not assessed |
| `NOT_ADVISED` | The Governor refused the request itself, so this call was not assessed |
| `GOVERNOR_UNAVAILABLE` | The Gate could not be reached or the connector faulted; the call passed through with no assessment (`code`: `CONNECTOR_FAULT:<name>` for a fault) |

When the cycle after the call did not finish, the advice also carries `finish` (for example `INCOMPLETE:STATE-SYNC:CONFLICT`). `COMPLETE` means the cycle settled.

**Do not treat advice as a control.** A tool can imitate it (F-M26), the connector fails open, and the Beta never blocks.

## 5. Behaviour you will see

- **One cycle per unit at a time.** While a governed call on a unit is running, another governed call on the same unit gets `UNIT_BUSY` at once. Other units are not affected.
  There is no timer on the downstream call itself.
- **A tool error leaves a cycle open.** The next call on that unit settles it from the dispatch ledger when it can; if the tool ran, it is reconciled; if it did not, the
  absence is recorded. Without `dispatch_ledgers` the unit stays `UNIT_BUSY` (F-M16, fixed in Build 269 only when the ledger is configured).
- **After six cycles without a reconciled effect a unit answers `UNRESOLVED`** (F-M22). One narrow route can clear it: a host re-observation (section 7); its time base and freshness rule are in section 8.
- **Do not delete or edit the connector's state file** while a cycle is open (F-M27).
- **`health`**: `python -m pvpp_mcp_connector health --config CONFIG.json` prints one JSON object and exits 0 only when the Gate answers ready and the connector's files are usable.
  It opens no socket and calls no tool. It cannot see the Gate's unit state (F-M25).

## 6. Files and permissions

The connector writes its journal, state file, log and dispatch ledgers as 0600. Put them, the Gate's stores and the Gate's audit directory in a directory the Gate's user owns
at mode 0700 (the Runtime's store and the reference issuer's ledger follow the umask, F-M28). The journal keeps hashes of arguments and never the arguments themselves, and
keeps a tool name exactly as the tool server sent it (F-M24).

## 7. When the advice stays `UNRESOLVED`: host re-observation (`reobserve`)

**What happens.** The Runtime decides on the evidence it has: the host's last state report and the times at which each value was observed (`obs_t`). That evidence expires
after the staleness limit (5 cycles in the demonstration unit). When every cycle in a row has ended without a reconciled effect, no new report arrives, the evidence expires,
and the unit answers `UNRESOLVED`. This is the lockout of F-M22.

**What clears it.** Recovery is a refresh by the authorized host of newly observed evidence for a later cycle: a state-sync with `"basis": "HOST_REOBSERVATION"` and no admission ids (Gate API v0.4.2; `basis` is optional and a request without it is read exactly as before). It is
**confirm-only**: the Runtime accepts it only if every value in the host's report, and the set of keys, equal what the Runtime already holds, and only the observation times
(`obs_t`) have moved forward, with every required observation fresh at the next cycle's time. Nothing else changes. If a value differs, the Runtime refuses (`STATE_CONFLICT`,
naming the keys that differ and never their values), keeps its history, and the unit stays locked. The host's report is trusted for what it says: **the Runtime cannot check that
the host observed anything.**

**In the demonstration kit.** Stop the connector, then run one command, with no flag:

```bash
python -m pvpp_beta_kit reobserve --config ./pvpp-demo/connector.json
```

It prints `REOBSERVE_STAGED` and then `REOBSERVE_OK`. Exit codes: **0** done; **75** try again (the Gate was not reachable or answered 5xx/429; run the same command again, it resumes the same attempt);
**1** the Gate refused it (the event shows the code); **2** not run (another `reobserve` is running, the connector has an operation open, the connector's state file is unreadable, or the stored attempt is damaged; nothing was sent).

**The supported order, every time:**

1. **Stop the connector.** `reobserve` is supported only while it is stopped: a running connector rewrites its whole state file and can overwrite the revision counter that `reobserve` saves.
2. **Complete or resume `reobserve`.** If it was cut off (exit 75, or the machine stopped), run the same command again. The kit writes the attempt to a private file before it sends anything
   (`<connector state file>.reobserve.intent.json`), so a second run sends the same request, the Runtime answers from its record, and the revision is saved once.
3. **Then resume governed calls.** A governed call made before step 2 has finished is not supported. Its own state sync may be refused with a conflict; this case was observed but not graded by the build's tests.

**What it does not do.** (Section 8 lists what a re-observation may and may not change.)

- It does not work if the host's values differ from the Runtime's. The stock demonstration host **does** execute `finance.pay_invoice` after the Governor advised against it, so its values
  move away from the Runtime's and `reobserve` refuses; the test host `demo-server --decline-payments` declines such payments and leaves its values equal. A real host that ignores the advice (one that executes refused actions) cannot be recovered this way.
- It does not verify that the host looked at its system again; it only checks that the report agrees with the Runtime's record and is fresh.
- It is not the effect-linked sync of section 5. That one still needs a reconciled effect.
- The Runtime checks freshness with the pack's own staleness limit and requires every key any action class reads to be fresh, which is stricter than the one decision that follows.

If you write your own host: send the state-sync exactly as in section 2 with `"basis": "HOST_REOBSERVATION"` and `"admission_ids": []`, a `source_revision` higher than your last, and a fresh `obs_t` for every key.

## 8. The observation times (`obs_t`) and what counts as fresh

**The contract.** A state report is the whole absolute state plus `obs_t`: one number per observed key, saying when the host observed that key. **The time base is the unit's cycle clock: one tick
per governed cycle.** The first governed call decides at time 0 and commits; a report taken after the governed call of cycle *n* carries *n*. A host must use that clock and no other: not wall time, and not the report's
`observed_at`. **A later `observed_at` is not evidence of freshness** and the Runtime does not read it as such.

**The rule.** At the time *t* of the next decision, a required value is fresh when it is present, it is not null (an onset estimate that may legitimately be absent is the one exception: its key must be present and may hold null),
its `obs_t` is a number, and `0 <= t - obs_t <= L`, **both ends inclusive**. *L* is the staleness limit of the unit's pack frame (5 in the demonstration unit). An observation time in the future is stale. If any required observation is stale the decision is
`NO_SELECTION_ALL_UNRESOLVED` and the advice is `UNRESOLVED`.

**Where the clock comes from.** The Gate has no route that reads it (F-M25). The demonstration host reads the demonstration unit's store, read-only, to learn how many cycles have committed. **A real host cannot do that**: it must keep its own count, and
that count stays right only while every call is governed. Calls that bypass the connector, or a Gate that was reset, break it.

**What a re-observation may change, and what it may not.** Only `obs_t`: forward only, for the same set of keys, and at least one key must advance. Every other value and the set of keys must equal the Runtime's own. The host's assertions remain **trusted within this scope**: the Runtime cannot verify that the host
observed anything, only that the report agrees with the Runtime's record and is fresh.
