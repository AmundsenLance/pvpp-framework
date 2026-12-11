# Build 2.3.238 qualification record

**Status: candidate build; production release NO-GO.** Build 2.3.238 hardens one narrow recovery boundary introduced by build 2.3.237. It requires an interrupted-cycle checkpoint that contains a host state synchronization to match the separate durable pending-sync row and the recorded `STATE_SOURCE` invocation before a recovery session can proceed.

## Hypothesis and controlled scope

If a governed cycle has an outstanding host snapshot when the process stops, recovery should continue only when the checkpoint's synchronization context, effective Layer 1 pre-state, external source event, and durable pending record all describe the same snapshot and cycle. A mismatch must stop recovery before receipt lookup or commit, leaving the prior committed cycle and pending sync intact.

Only recovery validation, version/release documentation, and Build 238 tests changed. The 2.3.237 API, governance and receipt semantics, decision core, owner documents, conformance registers, fixture scenario, and host trust assumptions are held fixed. The host's source identity and truthful readback remain unqualified deployment assumptions.

## Implementation

`RecoverySession._load()` now binds the saved `state_sync` record to the durable PENDING row, checks run/unit/cycle and the base Layer 1 hash, confirms the saved effective `S_before` and `X.S` equal the staged snapshot, and verifies exactly one logged `STATE_SOURCE` input/output pair against the staged metadata and snapshot hash. Inconsistent evidence raises `RecoveryBlocked` while the checkpoint remains available. The validation runs in recovery-session construction, before `recover_cycle()` can request provider receipts.

## Baseline evidence

The 2.3.237 parent package integrity verified (127 files), and its source suite reproduced at 498 PASS. Conformance reproduced the parent counts: frozen 429 PASS / 15 FAIL / 9 ERROR / 16 NOT_RUN; inherited 446 PASS / 7 FAIL / 16 NOT_RUN; owner-aligned 453 PASS / 16 NOT_RUN. Those prior nonpassing dispositions remain unchanged.

Build 238 adds four stable-ID tests, HS238-01 through HS238-04, covering a changed checkpoint snapshot, omitted checkpoint sync metadata, a mismatched logged snapshot, and a mismatched effective pre-state. Each test requires recovery to refuse before provider lookup and verifies the previous cycle and pending sync remain intact. Full source and isolated wheel regression, conformance reproduction, source/wheel equality and package integrity are captured in the final evidence directory.

## Qualification disposition

| Layer | Disposition |
|---|---|
| MODEL | Regression only; no new MODEL qualification claim |
| GOVERNED | Narrow recovery-integrity component evidence |
| Complete host deployment | NOT QUALIFIED |
| Production-supported release | NO-GO |

This change does not authenticate the host, prove its source-of-record readback, disposition prior nonpassing conformance cases, or establish target deployment reliability. Independent review, security and operations evidence, representative host deployment, and pilot remain required.
