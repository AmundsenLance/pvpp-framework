# Build 2.3.240 qualification note

## Scope

Build 240 hardens recovery checkpoint handling after the external 2.3.239 review. Runtime API, decision core, governed execution logic, host trust boundary, and frozen conformance inputs are unchanged. Recovery loading now normalizes unexpected ordinary validation exceptions to `RecoveryBlocked('CHECKPOINT_EVIDENCE_INVALID')`, preserving the cause.

## Added qualification cases

Seven test cases cover: refusing a second recovery after successful recovery; OS process death inside the recovery SQLite commit followed by rollback and one successful retry; process death after commit and refusal of repeated recovery; rejection when the source event's operator, phase, stage, and metadata fingerprint are altered together; and malformed checkpoint context, event sequence, and JSON blob evidence. Refusal assertions compare all SQLite user-table rows, provider lookup observations, SQLite integrity, and transaction state.

## Disposition

MODEL: regression-only; no new MODEL qualification.

GOVERNED: bounded recovery-component evidence only. The reference host is synthetic and in-process; this does not qualify independent host deployment, host identity, source authenticity, tenant isolation, or operational controls.

Conformance: the frozen and inherited distributions and nonpassing cases are retained unchanged; 16 cases remain NOT_RUN under the existing register.

Complete host deployment: NOT QUALIFIED. Production release: NO-GO.
