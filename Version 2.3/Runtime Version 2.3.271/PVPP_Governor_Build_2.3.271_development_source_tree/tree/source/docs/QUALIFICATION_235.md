# PV-PP Runtime 2.3.235 recovery qualification

Candidate; production NO-GO. This phase addresses interrupted cycles, not late effects in already completed cycles. See the complete engineering report, PROTOCOL.md and qualification register in the enclosing package.

## API and execution contract

`Runtime.open_recovery(path, governance, provider, adapter=None, learn=default_learn, remember=default_remember)` returns a recovery-only session. `session.recover_cycle(now)` verifies the saved checkpoint and signed effect receipts, finishes the saved Layer 1 transition, and commits the cycle. `session.close()` releases the connection. Reopen the completed runtime with its original applied configuration and normal `resume=True` for fresh cycles. Normal execution still refuses unfinished checkpoints; recovery is never an implicit retry.

The host must supply the original governance configuration and the same pure trailing adapter, learning and memory behavior. Only adapter.begin and derive_avs are called in recovery, not upstream evidence, policy, environment or authority methods. These callbacks must be side-effect-free and reproducible. Their identity is a host obligation, not cryptographically enforced. No provider.execute call occurs in recovery. The provider must return durable signed receipts under the originally pinned key.

Before dispatching governed effects, the runtime persists a hashed checkpoint containing the cycle's captured observations, decision/execution state, admission bindings, pre-state, original configuration, elapsed interval and invocation records. The elapsed interval is now read before governed effect dispatch rather than at cycle completion; it must be stable for that cycle. MODEL timing behavior remains unchanged. No core decision operator or framework owner is edited.

The additive recovery_checkpoint SQLite table is created by Store, including when an older store is opened. Existing schemas and rows remain; rollback to earlier binaries with an unfinished checkpoint is NOT supported. The checkpoint is retired in the same transaction that saves the completed cycle/state. Its hashes detect changes, not a malicious actor capable of changing both data and hashes. This remains trusted, single-owner in-process code.

## Recovery acceptance and refusal

Only effects with matching journal identity, valid original grant signature, exact intended-effect digest and a valid signed receipt can enter the recovered realized bundle. ENTERING admissions are settled to RECONCILED_EFFECT. OBSERVED and properly settled admissions are checked again through signed lookup. Unknown, empty, malformed, unavailable or timed-out lookup does not mean no effect. Recovery stops without a cycle commit. Earlier receipt settlements may remain and safely survive another recovery attempt.

Unattempted RESERVED effects stop recovery. Pre-checkpoint crashes and legacy journals lack sufficient saved cycle evidence and remain blocked. Recovery does not make a fresh decision, create another admission, execute a remaining effect, or repair a missing observation. An already committed recovered cycle has no checkpoint; repeat recovery refuses, preventing a second state application. A failed atomic commit leaves the checkpoint and old state available.

475 source tests pass, including30 new recovery tests and445 unchanged inherited cases except version pin. Actual subprocess crashes cover first/later cycles after provider commit, after OBSERVED update, before runtime commit, after recovery settlement, before recovery commit and after recovery commit. Recovered full loop state equals an uninterrupted control. A fresh governed cycle follows; the test explicitly rotates the ephemeral provider key at the next snapshot. Additional tests cover missing/corrupt evidence and SQLite transaction failure. These are real SQLite effects with synthetic scenario evidence, not an independent external deployment pilot.

Recovered trace audit: integrity, orchestration, operators and Layer1 state-transition checks pass. Whole-cycle reexecution reports match=false and status=UNSUPPORTED_RECOVERY_TRACE because the actual trace contains provider lookup, not provider execution. Normal-cycle replay tests remain passing. Do not present the recovered trace as fully replay-qualified.

## Remaining release gates

Interrupted-cycle recovery is now demonstrated within this bounded reference host. Legacy journal-only recovery, partial/unattempted effect recovery, late effects in already committed uncertain cycles, general multi-effect completion, recovery trace reexecution, hostile in-process isolation, callback identity guarantees, prolonged hung lookups, concurrency/multi-owner safety, power-loss behavior, workload SLO/soak, target platform testing, migration/rollback drills and independent host review remain open or unsupported. Do not silently narrow a promised production contract to hide these exclusions.

Operational rule: on interruption, stop normal dispatch, retain both ledgers and the original config/keys, preserve consistent backups, and use explicit recovery only when its contract is met. Never reset a journal or start a new store to force an uncertain effect to retry. A lookup timeout does not cancel its thread. No repeated unattended recovery loop is qualified. If recovery blocks, retain evidence and resolve the specific missing fact before retrying. Production release still requires an accepted support contract, operational evidence, independent review and owner approval.
