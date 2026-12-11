# Productive Value–Productive Power (PV-PP) framework runtime, V2.3.259

The single-unit decision engine of Framework 2.3, MODEL and GOVERNED profiles. The engine (`pvpp_runtime.core`) is the Phase 3 reference
model; the runtime adds the canonical cycle of the Runtime and Execution Specification v0.5, persistence, the invocation
log and replay.

- `docs/API_REFERENCE.md`: the external API (the only documented surface).
- `docs/RELEASE_NOTES.md`: contents, test results, runtime readings, limitations.
- `examples/household_food.json`: a complete scenario.
- `LICENSE`, `NOTICE`: Apache License, Version 2.0; copyright 2026 Lance Amundsen.

```
pip install .            # or the wheel
pvpp-runtime run examples/household_food.json --store run.sqlite
python3 -m pytest -q     # internal tests, conformance register, end-to-end cycle tests
```

Build 232 optimizes repeated OBJECTIVES branch validation. See docs/RELEASE_NOTES.md
and the qualification evidence in the accompanying build package.

Build 233 hardens qualification exit status and package discovery only. Candidate; not production qualified.

Historical build 234 rejects nonfinite or malformed authority times and provider timing configuration. It adds 70 authorization/effect-boundary tests and a real durable-ledger reference host. Read docs/QUALIFICATION_234.md before deployment. **Candidate: production NO-GO.**

Build 235 adds explicit receipt-only recovery for interrupted governed cycles with durable checkpoints. See docs/QUALIFICATION_235.md. Candidate; production NO-GO.

Build 236 enables full recovered-cycle replay from the saved pre-state and recorded signed lookup, without provider dispatch. It also pins a release boundary: a late receipt can settle an admission after an uncertain cycle, but is not handed to Layer 1 or applied to the next cycle. See docs/QUALIFICATION_236.md. Candidate; production NO-GO.

Build 237 adds a governed host-authoritative state synchronization boundary. The host supplies a complete versioned Layer 1 state snapshot after receipt reconciliation and before the next decision; the prior cycle remains immutable. See docs/QUALIFICATION_237.md. Candidate; production NO-GO.

Build 238 binds a host-state synchronization checkpoint to its durable pending record and logged state-source event before recovery can inspect provider receipts. Build 240 requires exact STATE_SOURCE event identity and ordering, rejects malformed or duplicate source evidence and stale lifecycle records, and adds a positive valid-recovery case. See docs/QUALIFICATION_239.md. Candidate; production NO-GO.


Build 242 corrects host synchronization provenance after explicit recovery: both normal reconciliation and recovery-verified signed receipts are accepted. The HDP241 local process deployment suite exposed this compatibility defect in Candidate 241. The frozen core and conformance inputs are unchanged. See docs/QUALIFICATION_242.md. Production remains NO-GO.
