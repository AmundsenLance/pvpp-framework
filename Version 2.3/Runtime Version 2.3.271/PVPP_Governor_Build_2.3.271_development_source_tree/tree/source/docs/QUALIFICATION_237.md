# Build 2.3.237 qualification record

**Status: candidate build; production release NO-GO.** Build 237 adds a host-authoritative state synchronization boundary for GOVERNED permission-required execution. It lets a trusted host stage an absolute Layer 1 snapshot obtained after a verified late receipt. The runtime applies it before the next decision and consumes it atomically with cycle commit. Reconciliation itself remains journal-only (`layer1_handoff: false`).

## Change boundary

The public addition is `Runtime.synchronize_state(state, sync_id, source_id, source_revision, observed_at, admission_ids)`. A complete finite-JSON snapshot must retain all existing Layer 1 fields. The linked admission must be committed, `RECONCILED_EFFECT`, and backed by a verified signed-receipt row. An accepted snapshot is durable, single-pending, revision-monotonic and idempotent for an identical request. A conflict, stale base, malformed snapshot, unsettled admission, or unfinished recovery checkpoint is refused.

The previous cycle result, state and content-addressed invocation records are not rewritten. The snapshot is logged as an external source input. The next decision runs against the full supplied Layer 1 state. Snapshot consumption and cycle writes share one SQLite transaction. Recovery uses the same commit path. Replay checks the snapshot hash, prior-state binding, durable sync record and applied cycle before reconstructing the effective pre-state.

The `pvpp_runtime.core` decision engine, framework owner documents, governance semantics and conformance registers are unchanged from build 2.3.236. MODEL behavior is unchanged when the API is unused. Host identity and the truth of the host's source-of-record readback are trusted integration inputs; this build does not authenticate or qualify them.

## Evidence

Run `reproduce.py` from the package root to repeat the checks. The retained reference run is under `evidence/reproduction/`.

| Check | Result |
|---|---:|
| Full source suite, inherited plus Build 237 | 498 passed, 0 failed |
| Installed-wheel targeted suite | 123 passed, 0 failed |
| Frozen conformance | 429 PASS, 15 FAIL, 9 ERROR, 16 NOT_RUN |
| Inherited conformance | 446 PASS, 7 FAIL, 16 NOT_RUN |
| Owner-aligned conformance | 453 PASS, 16 NOT_RUN |
| Frozen decision-core files vs 2.3.236 | Byte-identical |
| Conformance files vs 2.3.236 | Byte-identical |
| Installed wheel origin | Isolated target directory verified |
| Wheel payload vs source package | Byte-identical |
| MODEL CLI | Pass |

The 22 executed Build 237 test cases have stable IDs HS237-01 through HS237-16, with parameterized cases for invalid inputs. They cover actual provider timeout and signed late receipt, reference-host ledger readback, pre-decision application, prior-cycle immutability, replay, process death after staging and before commit, process death during and after commit, SQLite rollback, recovery consumption, exact duplicate and conflicting IDs, stale revision, missing/unknown/unsettled/no-effect admissions, malformed and incomplete state, checkpoint refusal and the unchanged MODEL boundary.

The nonpassing conformance results above reproduce the build 2.3.236 baseline exactly. This work neither fixes nor reclassifies those cases. Sixteen owner-aligned cases remain NOT_RUN.

## Qualification disposition

| Qualification layer | Disposition |
|---|---|
| MODEL | Regression evidence only; no new MODEL qualification claim |
| GOVERNED | Bounded component evidence for the new host synchronization boundary; no claim that an independent host deployment is qualified |
| Complete host deployment | NOT QUALIFIED |
| Production-supported release | NO-GO |

Production support still requires a defined supported-use scope, independent review, host authentication and source-of-record controls, target deployment validation, security and reliability evidence, operational recovery procedures, and a representative pilot. Regression success alone does not close those gates.

## Reproduction

From the package root, build the wheel and run `python reproduce.py --out <new-empty-results-directory>`. The script verifies frozen core and register identity, runs the full source suite, reproduces conformance outcomes, installs the wheel into an isolated target, runs the targeted suite, checks wheel origin and source payload identity, and runs the MODEL CLI. The parent package and prior build artifacts are included for lineage.
