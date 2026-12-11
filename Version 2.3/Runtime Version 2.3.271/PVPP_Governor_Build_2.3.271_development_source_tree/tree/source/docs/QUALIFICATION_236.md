# PV-PP Runtime 2.3.236 recovery replay qualification

Candidate; production NO-GO. This phase closes the recovered-cycle trace replay gap from build 235. It does not close the late-confirmed effect boundary after a cycle has already committed.

## Change and bounded result

In GOVERNED recovery, replay reconstructs the recorded admission and effect precondition in an isolated in-memory journal, then consumes the signed provider lookup already present in the trace. It does not call `provider.execute`. The recorded provider adapter caches immutable trace payloads before crossing the provider worker-thread boundary and protects its cursor. Lookup replay unwraps the recovery trace's explicit receipt envelope to match the provider interface. Normal cycle behavior and the cycle's saved records are not edited.

The six first-cycle and later-cycle crash variants that previously returned `UNSUPPORTED_RECOVERY_TRACE` now pass whole-cycle reexecution. Full source suite: 476 passed. Frozen and owner-aligned conformance protocols reproduce their declared counts unchanged: frozen 429 PASS, 15 FAIL, 9 ERROR, 16 NOT_RUN; inherited 446 PASS, 7 FAIL, 16 NOT_RUN; owner-aligned 453 PASS, 16 NOT_RUN. The 16 owner-aligned NOT_RUN cases remain unresolved. The frozen core and both conformance registers are byte-identical to build 235.

The replay evidence is component-level and reference-host based. It does not establish deployment qualification. MODEL, GOVERNED, and complete host deployment remain distinct qualification layers. The change is limited to GOVERNED replay; no new MODEL capability is claimed.

## Late-confirmation finding

A real provider commit followed by a timed-out response leaves the cycle committed with an INDETERMINATE event and the prior Layer 1 state. A later valid signed lookup settles the admission as RECONCILED_EFFECT. The existing API explicitly returns `layer1_handoff: false`; the original cycle and state remain unchanged, and the next cycle starts from that unchanged state. The new characterization test pins this behavior and verifies the original cycle still replays.

This is an open correctness requirement for any supported use that expects PV-PP Layer 1 state to reflect a late-confirmed effect. Fixing it requires an explicit cycle-boundary/late-observation design, including a durable supplemental evidence record, a defined ordering before the next decision, exactly-once incorporation, and replay/migration semantics. Rewriting the prior cycle would falsify its captured snapshot and invalidate historical replay. Build 236 therefore stops short of implementing the change. Late-effect integration is not qualified and remains a production blocker.

## Scope and limits

Build 235's receipt-only interrupted-cycle recovery contract, cryptographic checks, crash checkpoints, and failure stops are inherited. This build changes the provider replay adapter and cycle replay path only for traces marked with a recovery record. Parent build 235 is preserved in the package. The runtime decision core, framework owner documents, frozen A2 register, governance decisions, and model decision results are unchanged.

These results do not establish MODEL production qualification or GOVERNED production qualification. Complete host deployment qualification remains NOT QUALIFIED: independent review, exact supported-use contract, host enforcement acceptance, security and supply-chain review, resource/latency/reliability testing, target platform and migration/rollback drills, operations, and restricted independent pilot remain open. The Linux Python 3.12 test environment is not a Mac or production host.
