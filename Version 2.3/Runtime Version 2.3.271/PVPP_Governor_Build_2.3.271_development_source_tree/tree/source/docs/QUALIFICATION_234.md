# PV-PP Runtime 2.3.234 — supported-use candidate and qualification record

Status: DEVELOPMENT / QUALIFICATION CANDIDATE. No production-supported release is declared.

## Changes and compatibility

Build 233 accepted some signed NaN/infinite validity bounds. Full-runtime witnesses recorded one real SQLite ledger effect with a NaN valid_until and one with NaN revoked_at. NaN reconciliation time incorrectly allowed a no-effect settlement before the finite grant deadline. Build 234 rejects malformed/nonfinite grant intervals, classifies invalid current/revocation times as unresolved, and rejects invalid reconciliation clocks before changing the journal. Finite endpoints remain inclusive; exact rational runtime clocks remain supported. Provider timeout must be finite and >0; expiry margin finite and >=0. Signed grant bounds remain the existing int/float contract, excluding bool; this does not redefine the framework's time ontology. Invalid issuer ids and malformed authority-evidence containers fail closed.

Core decision files, owner specifications, and frozen A2 inputs are byte-identical to the previous candidate. Only governed.py changes runtime behavior. Metadata/version, release notes, qualification tools and tests also change. Existing 375 tests remain; the version-pinned assertion advances to 234. No tests are removed or skipped. Changes intentionally reject previously accepted malformed times; there is no new persistence schema. Old journals containing invalid grant times cannot be automatically settled by the new reconciler.

## Evidence and bounded interpretation

445 source tests pass (375 inherited + 70 new). A real transactional ledger provider uses random Ed25519 keys, atomically persists its effect and signed receipt, and enforces admission-id uniqueness. Decisions and projections are synthetic scenario fixtures. Ledger commits and subprocess crashes are real. The provider verifies issuer signature/identity; runtime owns decision, permission verification, admission and effect gating. This trusted test host is not a separately secured production service.

The frozen register remains 429 PASS / 15 FAIL / 9 ERROR / 16 NOT_RUN. Inherited completions give 446 / 7 / 0 / 16. The explicitly separate owner-aligned successor gives 453 PASS / 16 NOT_RUN: four G.ub typed-null fixture completions; three owner-backed assertion corrections. The amendment ledger preserves every before/after record. The 16 unexecuted process/Layer 4A cases are not waived. No claim of complete framework conformance follows.

## Proposed boundary — not yet a supported release contract

MODEL: synchronous single-unit decision/cycle library with trusted, correctly typed adapters, SQLite persistence and replay. MODEL supplies no external authorization or host security boundary.

GOVERNED: the same runtime with pinned issuer/provider keys, independent authority evidence, B1/B2/B3, one admission per governed effect, receipt verification and journal reconciliation. One runtime owner per database; finite timing configuration; trusted in-process code; bounded reversible ledger effects in this experiment. It does not isolate hostile Python code, prevent direct provider access, or qualify arbitrary remote effects. The host must correctly tag episode effects and supply complete observations; policy-only effects may be ambiguous when multiple episodes exist. No automatic retries.

Integrated deployment: not qualified. No real customer workload, deployed authority infrastructure, secret rotation process, host account isolation, service-level target or independent penetration test has been accepted.

## Recovery limitations and operator instructions

The tested second-cycle crash after a durable provider commit preserves the prior cycle and an ENTERING admission. Signed-receipt reconciliation establishes the effect without another provider call. Re-running the interrupted cycle refuses duplicate admission; successful continuation/state repair is NOT demonstrated. Reconciliation returns layer1_handoff=false: it does not repair domain state.

A first-cycle crash after provider commit leaves one effect, zero completed cycles and an ENTERING journal. Runtime.from_scenario(resume=True) refuses this store; the ordinary public Runtime reconciliation path is unavailable. This is an OPEN production blocker. Do not interpret the constructor's 'use a new store' text as permission to repeat an uncertain effect. Preserve both databases and configuration, stop execution, and escalate for supervised recovery. Never delete or edit the journal to force progress.

A provider timeout does not cancel its worker thread or prove no effect. Stop automatic dispatch/retry, preserve evidence and wait for an authoritative lookup. A no-receipt answer is safe for expired-grant reconciliation only when the provider guarantees no pending/later commit for that admission; a concurrent empty lookup alone is insufficient. The reference timeout test commits before delaying its response. Hung lookup and worker exhaustion are not yet qualified.

For an incident: quiesce the runtime and provider, retain admission ids, signed grants/receipts, trace hashes and configuration identifiers, and make consistent database backups (SQLite backup API or a stopped, checkpointed pair). Do not copy live files independently as a consistent snapshot. Preserve keys securely; no private keys are included here. Do not roll back into build 233 for GOVERNED operation with malformed inputs. Reconcile uncertain external effects before any store migration or new run. Rollback/restore drills remain open; these instructions are a provisional runbook.

## Release gates

1. Supported-use boundary: proposed above; final deployment scope and owner acceptance OPEN.
2. Conformance: historical residue disposition and successor protocol recorded; 16 NOT_RUN remain unqualified.
3. Authority/effect boundary: 70 targeted tests PASS; host bypass/privilege separation not qualified.
4. Recovery: second-cycle receipt reconciliation PASS; initial-cycle recovery and post-reconciliation state continuation OPEN.
5. Adversarial/supply-chain: tampering controls PASS; independent review, vulnerability assessment, provenance verification and dependency locking OPEN.
6. Reliability: 100 duplicate provider dispatches across 8 threads result in one effect; this is not runtime concurrency or a soak/SLO test. Resource exhaustion and workload SLO OPEN.
7. Packaging: Linux Python 3.12 source/wheel tested; macOS and remaining declared Python range NOT TESTED. Cross-version migration/rollback OPEN.
8. Operations: provisional runbook only; telemetry/alerting, key rotation and restore drills OPEN.
9. Independent restricted-host pilot: NOT RUN; independent hostile review and owner release acceptance REQUIRED.

The immediate engineering priority is a safe journal-only recovery path and explicit Layer 1 reconciliation/handoff, preserving the existing refusal against silent replay. Define its protocol before changing it. Do not conceal the recovery gap by narrowing the claim after testing.

## Provenance

Inherited runtime development and evidence are preserved. Build 233-234 analysis, edits, tests and this report were produced with OpenAI ChatGPT for Lance Amundsen. They are new executable checks, not independent external certification. A different organization/person or independent review process must assess the release candidate. Owner H file of record and live Projection Service v1.3 are included; the H manifest discrepancy remains disclosed in the parent v0.3 reconciliation package.
