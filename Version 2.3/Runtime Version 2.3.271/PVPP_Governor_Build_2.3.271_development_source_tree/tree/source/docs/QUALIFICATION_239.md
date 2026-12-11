# Build 2.3.239 qualification record

**Status: candidate build; production release NO-GO.** Build 2.3.239 addresses the independent review of 2.3.238 by making recovery require exact state-source event identity and first-event ordering, detecting malformed or duplicate source evidence, testing successful recovery with a valid pending host snapshot, and comparing durable records before and after refusal.

## Review disposition

The user-supplied review recommended proceeding with bounded hardening and identified no confirmed blocker in the four 2.3.238 rejection cases. It identified missing positive recovery coverage, missing `STATE_SOURCE` operator validation, event-variant coverage gaps, incomplete lifecycle and refusal-preservation testing, and a one-way file-inventory comparison.

Build 2.3.239 addresses these points with a positive saved-cycle recovery case, exact event identity and sequence validation, candidate detection through event markers or snapshot metadata shape, rejection tests for duplicate/malformed/unexpected events and lifecycle records, complete persistent-table snapshots around refusal, and bidirectional inventory/content equality checks for the frozen core and conformance files. The original 2.3.238 package was independently integrity-verified and its 502 source tests, 127 wheel tests, and conformance distributions were reproduced before modification.

## Hypothesis and controls

**Hypothesis:** a valid checkpoint carrying a pending host state sync remains recoverable and commits the correct state once; malformed, duplicated, misidentified, misplaced, stale, applied, or corrupted sync evidence is refused before provider lookup, with all durable rows left unchanged.

Changed: recovery evidence classification and identity checks; build version/release documentation; the ten Build 239 qualification tests and their runner/matrix.

Held fixed: 2.3.238 host synchronization API; governance policy and provider receipt semantics; decision core; owner records and conformance inputs; host identity and truthfulness assumptions; fixture semantics except injected recovery/checkpoint/row corruption. No framework semantic change was made.

## Implementation

Recovery now classifies possible source events by `STATE_SOURCE` operator identity, `state_snapshot` stage, or snapshot metadata shape. A synchronized checkpoint requires exactly one candidate event, with phase `EXTERNAL`, stage `state_snapshot`, operator `STATE_SOURCE`, and sequence zero. It then checks the durable pending row, snapshot metadata and value, hashes, cycle binding, and effective pre-state as in 2.3.238. Candidate events with altered markers cannot silently fall outside the check. The validation runs while opening the recovery session, before provider lookup.

## Build 239 test cases

HS239-01 demonstrates valid recovery and commit, correct snapshot application, transition of the row to APPLIED for cycle 1, retirement of the checkpoint, no pending row, and no second durable provider effect. HS239-02 through HS239-06 reject wrong operator, phase, stage, duplicate source event, and noninitial event ordering. HS239-07 through HS239-09 reject an already-applied row, a wrong-cycle row, and malformed durable snapshot JSON. HS239-10 rejects malformed source metadata. Every rejection test compares all user tables before and after the attempt and confirms no provider lookup.

## Reproduced results

- Build 2.3.238 baseline before modification: 502 source tests passed; 127 installed-wheel qualification tests passed; conformance distributions reproduced exactly.
- Build 2.3.239 full source suite: 512 passed, zero failed/errors/skipped.
- Build 2.3.239 focused Build 238/239 suite: 14 passed, zero failed; one inherited AnyIO/pytest deprecation warning.
- Build 2.3.239 installed-wheel qualification: 137 passed, zero failed/errors/skipped; runtime import resolved to the isolated installed wheel.
- Wheel runtime payload: byte-identical to qualified source runtime package.
- Frozen decision-core and conformance inventories and contents: byte-identical to 2.3.238; both directions of file inventory were checked (20 core files and 6 conformance files).
- Conformance: frozen 429 PASS / 15 FAIL / 9 ERROR / 16 NOT_RUN; inherited 446 PASS / 7 FAIL / 16 NOT_RUN; owner-aligned 453 PASS / 16 NOT_RUN. These outcomes reproduce prior distributions and remain open.
- MODEL CLI smoke invocation completed; this is not a new MODEL qualification.

## Qualification disposition

| Area | Disposition |
|---|---|
| MODEL | Regression only; no new MODEL qualification claim |
| GOVERNED | Bounded recovery success, event identity, and lifecycle component evidence |
| Complete host deployment | NOT QUALIFIED |
| Production-supported release | NO-GO |

This build still cannot authenticate whether the host-submitted snapshot is truthful. The evidence is not an external independent review of 2.3.239 and does not establish target-host operation, security, operations, or production reliability. Independent review, resolution or accepted disposition of the retained conformance cases, and complete host deployment qualification remain required.
