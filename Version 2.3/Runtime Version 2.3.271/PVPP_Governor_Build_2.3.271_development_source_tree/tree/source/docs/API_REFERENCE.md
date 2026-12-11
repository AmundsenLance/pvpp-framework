# Build 235 recovery addition

`Runtime.open_recovery(path, governance, provider, adapter, learn, remember)` opens a recovery-only session. `session.recover_cycle(now)` completes a saved interrupted cycle from verified receipts without provider execution. Read QUALIFICATION_235.md for required original pure callbacks, supported checkpoint scope, refusals and audit limitations. Close the session, then resume normally after successful recovery.

---
title: "Runtime 2.3 API Reference"
subtitle: "Productive Value–Productive Power (PV-PP) framework · runtime V2.3.253 (MODEL and GOVERNED profiles, single unit)"
author: "Inherited runtime: Claude (Anthropic); successor builds 232–253: OpenAI ChatGPT Codex; release authority: Lance Amundsen"
date: "10 November 2026"
---

This reference documents the external surface of the Productive Value–Productive Power (PV-PP) framework runtime, line V2.3, build 254. It documents nothing else. Everything not listed here is internal and may change without notice, including the decision engine in `pvpp_runtime.core` (the Phase 3 reference model) and the modules `decision`, `execution`, `audit`, `contract`, `trace` and `store`.

# 1. Surface

| Item | Where | Purpose |
|--|--|----|
| `Runtime` | `pvpp_runtime` | Runs cycles, holds the loop state, replays logged cycles |
| Domain adapter protocol | `pvpp_runtime.adapter` | Supplies a domain's evidence and execution context |
| Environment protocol | `pvpp_runtime.environment` | Supplies realized events (EnvReal) |
| Governance configuration, authority source, effect provider | `pvpp_runtime.governed` | The GOVERNED profile (section 10) |
| Scenario format | `FixtureAdapter`, `FixtureEnvironment` | A complete run written as data, for tests and examples |
| Cycle result | return value of `run_cycle` | The cycle's outcome, ε results, state change and trace |
| Exceptions | `pvpp_runtime.errors`: `AdapterError`, `RuntimeDefect`, `SpecificationFinding`, `RecordIntegrityError`; `pvpp_runtime.governed.ReconciliationUnknown` | Conditions the runtime will not paper over |
| Command line | `pvpp-runtime` or `python -m pvpp_runtime` | Run a scenario file; replay a stored cycle |

Not carried into V2.3: the 2.1 kernel API, the `framework22_*` modules and the experimental issuer modules of V2.2.217. Getting Started and the Programmer's Guide document the 2.1 line and will be revised separately.

# 2. Runtime

```python
from pvpp_runtime import Runtime
rt = Runtime(unit, profile, adapter, environment, initial_state, store=None, resume=False,
             learn=default_learn, remember=default_remember, governance=None, authority=None, provider=None,
             overwrite=False)
```

| Argument | Meaning |
|--|----|
| `unit` | The deciding unit's identifier. The snapshot identity of the cycle at time t is `"<unit>-t<t>"` |
| `profile` | The declared decision profile (Symbol Table §4D). Required keys: `risk_tolerance`, `staleness_limit` (null means none declared: effective zero), `W_c`, `planning_depth_by_regime`, `priority_profile`, `fallback_priority_profile`, `override_coefficients`. Optional: `relaxable_classes_by_regime`. Fixed for the run |
| `adapter` | A domain adapter (section 3) |
| `environment` | An environment (section 4) |
| `initial_state` | `{"S": {key: value}, "Com": [...]}`; `Com` is optional |
| `store` | A SQLite file path, `":memory:"` or None. Required for `replay`. One run per store: a fresh run (`resume=False`) on a store that holds cycles raises ValueError unless `overwrite=True`. A store that holds an admission journal but no cycles (a GOVERNED run whose first cycle failed after the effect gate, RD-225-01) is refused for any run, with or without `resume` or `overwrite` |
| `resume` | With a store holding earlier cycles, continue that run from its last stored state. The unit, the profile and the governance configuration must equal the stored run's (the configuration it last applied: none for MODEL), or ValueError and nothing is written; a configuration change after a restart is made with `configure` (section 10, Restart). On a store without cycles a fresh run starts, unless the store holds an admission journal (refused, as above) |
| `overwrite` | With `resume=False` on a store that holds cycles: remove the stored run's cycles, states, defects and metadata and start a fresh run. The overwrite is logged in the store's metadata (`overwrites`: the previous run's identity, cycle count and version). Refused (ValueError) when the store holds an admission journal (section 10), which is never overwritten. `resume` and `overwrite` exclude each other |
| `learn`, `remember` | Replacements for the minimal learning and memory defaults (section 6) |
| `governance`, `authority`, `provider` | The GOVERNED profile's configuration, authority source and effect provider (section 10). Without a configuration the profile is MODEL and the binding is the identity |

| Method or attribute | Returns |
|--|----|
| `run_cycle()` | One canonical cycle (Runtime and Execution Specification v0.5 §4, steps 1–11); the cycle result (section 5). The loop state is committed only when the cycle completes and passes step 9 (section 8) |
| `run(n=None)` | A list of cycle results: n cycles, or every remaining cycle a fixture adapter offers |
| `replay(index)` | `{"integrity", "orchestration", "reexecution", "operators", "decision", "execution", "transition"}`, each with `match` and its problems (section 7) |
| `state` | The loop state x_i(t) (section 6) |
| `run_id` | The identity of the run in the store (section 7); None without a store |
| `Runtime.from_scenario(scenario, store=None, resume=False, governance=None, authority=None, provider=None, overwrite=False)` | A runtime over a fixture adapter and environment built from a scenario dict |
| `configure(config)` | A governance configuration change, effective at the next snapshot and traced there with its direction (section 10), including `configure(None)`, which returns the run to MODEL. The constructor's prerequisites are checked at the call: a configuration that requires permission needs an effect provider (ValueError, nothing applied); without a store, an in-memory store is opened |
| `reconcile(admission_id, now=None)` | Operator reconciliation of an INDETERMINATE admission (section 10) |
| `Runtime.open(path, learn=…, remember=…)` | A runtime over an existing store, for replay and audit only; pass the learning and memory functions the run used |

# 3. Domain adapter

The operators consume typed evidence records, not raw world state. The adapter is where a domain's perception, model and projection service live. The runtime wires every field an upstream operator produces; the adapter supplies only what the owners leave to the domain.

| Method | Called | Returns |
|--|--|----|
| `evidence(snapshot_id, t, state)` | Step 2, once per cycle | `{stage: evidence}` for the stages below, bound to `snapshot_id` |
| `refresh(snapshot_id, t, stage, failure, state)` | When the rebuild token is used | Revised evidence for the stages from `stage` on (merged over the first evidence) |
| `policy(candidate_id)` | For each Π candidate | The policy record Π populates (Active Policy State §4), or None (an integrity failure at Π Completeness) |
| `framing_evidence(request, substitute)` | For each framing-evidence request, inside the Framing stage | The projection service's reply (Shared Projection Service §10): `reply` (SUPPORTED_LOCAL, NOT_PRESERVING_LOCAL, FRAMING_EVIDENCE_UNRESOLVED), the four preservation booleans for SUPPORTED_LOCAL, and the echoed `request_id`, `purpose`, `tested_policy`, `substitute`. A missing or inconsistent field is an integrity failure |
| `context(policy_id, check, t, state)` | For each ε check (`ENTRY`, `CONTINUATION`, `COMPLETION`) | ε's current execution context. ENTRY and CONTINUATION are required; None is an `AdapterError`, never a default. COMPLETION, when given, states `at_completion_point` (true or false) and the completion facts (`completion_condition_met`, `staged`, `stage_boundary_complete`, `milestones_reached`); it is required when a stop (EXIT, ABORT_RETURN) ends an episode. The runtime owns `in_hold` and, for a stop, the termination cause; a stated value that contradicts the runtime's record is an `AdapterError` |
| `derive_avs(state)` | After the transition (optional) | The derived AVS record, or None |
| `begin(index)`, `dt()` | Optional | Cycle positioning and the time step (default 1) |

**Evidence by stage.** Fields the runtime wires are not supplied by the adapter.

| Stage | The adapter supplies | The runtime wires |
|--|----|----|
| PHI | `domains` with per-domain φ, evidence and severity profile | — |
| H | `window`, `revision`, `domains` with branches, revisions and source | — |
| G | `window`, `unit_id`, candidate `domains`, `interruptions`, `dependencies` | `h` and `h_revision` from H; `severity` from Φ; `gb_excluded_care_relations` (empty in MODEL) |
| R | `chi`, `breach_reversibility`, `thresholds`, revision checks, `scope` | G's output, severity, current H revision; `rpers` from the persisted regime record (from build 230 including `holding`, section 6) |
| GRAPH | `transformations`, `family_evidence` (annotations optional) | `regime` |
| PI | `seeds`, `conditional_constraints`, `objectives` | `regime`, G's output, ℛ's basis, prior-cycle triggers, the profile's class map |
| PI_COMPLETENESS | `substrate`, `contamination_removed_families`, `families`, `continuation_spans` | `regime`, `G_empty`, candidates (Π's, with each policy record's family, hold and exit field and stop binding) |
| CONSTRAINTS | `records` keyed by every Π candidate, exactly | `regime`, candidate ids, the class map |
| CRIT | `structures` | `G_empty`, members, `pi_completeness_passed`, `frame_locked` (false then true: provisional, final) |
| FRAMING | `domains`, `upstream_evidence`, `framing_evidence_requests` (each: `substitute`, `policy`, `preliminary_domain`, `conditioning`, `model`, `L_P`, `evidence_method`), optional `snapshot_ok`. Never `substitutes` or `framing_requests` | The request records (purpose, identity, snapshot, unit, feasible-set identity, G/Graph/Π/Constraints lineage), the service calls, the substitutes from the replies, `token_available` |
| OBJECTIVES | `objectives`; `resp` keyed by every valid candidate, exactly | — |
| PROJECTION | `snapshot_id` (must equal the cycle's), identities, `L_term`, `protocol`, `required_branches`, `raw` and `coverage` keyed by every valid candidate, exactly, `domains_meta` | `regime`, `planning_depth_by_regime`, `gb` (null limits in MODEL), `eligible`, `flags_in` from Π Completeness, `acute_members` |
| ADEQUACY | `domains_meta` | Everything else, from Projection, G, Framing's locked frame, the profile and Π |
| SIGMA | `domains_meta`; optional `order_index`, `correspondence`, `crit_damage` | Everything else, from Adequacy, Objectives, the profile and final criticality |

A keyed record set that does not cover its upstream set exactly, or a projection record bound to another snapshot, is an integrity failure of the consuming stage and uses the rebuild token like any other.

# 4. Environment

`realize(t, attempts, state)` returns `{"realized": [event], "projected_only": [event], "unknown": [event]}`. An event is `{"event": name, "delta": {state_key: change}}`. A realized event must declare `"source"`: `OWN`, `OTHER` or `TESTIMONY` (Expectation §4); an undeclared source is an `AdapterError`. Optional: `"transfer_conditions"`, `"source_reliability"` and `"rows"` (typed effect rows, Symbol Table §5A). Only realized events enter the bundle and the transition. `attempts` lists the episodes instantiated or continuing this cycle.

# 5. Cycle result

| Field | Content |
|--|----|
| `cycle`, `t`, `snapshot_id`, `profile`, `version` | Identity |
| `outcome`, `subtype`, `failing_stage` | Ω_i(t): `SELECTED`, `NO_SELECTION_INVALID_INPUT` (with its subtype and the stage whose failure ended the cycle) or `NO_SELECTION_ALL_UNRESOLVED` |
| `selected`, `regime`, `h_G_ub`, `classes` | Σ's selection; ℛ's regime and h_G,ub; each candidate's adequacy class |
| `rebuild` | None, or `{used, requested_by, from, subtype, result}` with result `REPAIRED`, `PERSISTED` or `TERMINAL` |
| `route` | `{kind, elapsed, bound}`: `ORDINARY`, `INVALID_INPUT` (bound = staleness limit) or `ALL_UNRESOLVED` (bound = min(limit, h_G,ub), moving only forward) |
| `entry`, `continuation`, `completion`, `ended` | ε's entry result; continuation results by episode (cause, action, state entered, flags); completion results; episodes that ended, with status, result and termination cause |
| `attempts`, `bundle`, `typed_effects` | Attempt; realized event names, events excluded as projected, effects kept typed uncertain; typed effect rows |
| `S_before`, `S` | S_i(t) and S_i(t+1) |
| `record` | NoNewSelection_t for a no-selection cycle, else None |
| `decision` | Summary: G's members, regime and basis, Π candidates, the Π Completeness gate, constraint removals, framing dispositions, adequacy classes and flags, Σ's selection, basis, deciding stage and flags |
| `initiating`, `perception`, `learning` | Prior-cycle triggers and carried state; the evidence reference; observations with source types, K versions, memory entries |
| `validation` | Always empty in a returned result (a violation raises `RuntimeDefect`, section 8) |
| `invocations` | The invocation log, in order: every owner invocation (phases DECIDE, REALIZE, TRANSITION), the rebuild included, the framing-evidence service calls with their purpose-scoped identity `K_frame`, and every call to the adapter and environment (phase EXTERNAL), each with input and output references. The input of a state-dependent external call (evidence, refresh, context, derive_avs, realize) holds `state`, the reference to the exact state view passed |
| `decision_hash` | SHA-256 over the decision's output references and outcome |

# 6. Loop state

`state` holds `t`, `cycle`, `S`, `AVS`, `K`, `M`, `Com`, `Act` (episodes by id, `"<policy>@<t>"`), `history` (ended episodes), `rpers` (the regime persistence record: `prior_regime`, `prior_h_G_ub`, `scope` and, from build 230, `holding`, the ℛ §6 condition labels that hold the regime and the levels below it: the conditions that hold now, the labels of every level still held above the current mapping, and every horizon label not yet certified away (from build 231), closed under X_a ⇒ S_a ⇒ Stab_a; ℛ uses it to decide de-escalation per condition, ℛ §7 item 2. ℛ rejects a supplied record that is not closed, or that lacks the horizon label the persisted `prior_h_G_ub` proves, as CORRUPT), `au_route`, `iu_start`, `last_valid_t`, `prior_triggers` (Π's typed triggers for the next snapshot) and `carry` (ε's next-cycle state and re-evaluation triggers).

The defaults for learning and memory classify each realized observation by source, record no prediction error (no prior expectation is modelled) and keep memory as a trace store. Replace them with `learn(K, observations) -> K` and `remember(M, entry) -> M`.

# 7. Store and replay

The store keeps the run metadata, the pre-state of cycle 0 (index -1), each committed cycle's result, the loop state after each cycle, every content-addressed record of the invocation log, and the cycles rejected in step 9 (`store.defects()`). A store holds one run, identified by `run_id` in its metadata; each committed cycle records the run it belongs to. A cycle's records, result, post-state, run record and metadata are written in one transaction at step 11: if the write fails, nothing is stored and the runtime object is unchanged (section 8). Every content-addressed record is accepted only if the SHA-256 of its canonical body equals its reference; a mismatch raises `RecordIntegrityError` and the record is not used. `replay(index)` is read-only and reports these checks separately:

| Check | What it establishes |
|--|----|
| `integrity` | Every record the cycle references (each invocation's input and output, and every state view referenced by an external call) is present and hashes to its reference, and the cycle belongs to the store's run (not checked for cycles written before V2.3.225: in a store without a `run_id`, or below `run_id_assigned_at_cycle` in a store that resume gave one) |
| `orchestration` | The logged sequence meets the cycle contract: the stack order and its invocation points (provisional criticality before the frame lock, final after it; framing evidence inside the Framing stage), the rebuild boundaries (one extra pass per rebuild, starting at the earliest affected stage), the ε checks owed to the selection and to each episode, one transition after them |
| `reexecution` | Replay capability 1: the whole cycle re-run on the stored pre-state over the recorded external inputs reproduces the complete invocation log and the cycle result. A recorded external output is served only if the call matches its record, including the reference to the reconstructed state view. An omitted or altered invocation, or a state that differs from the recorded one, fails here |
| `operators` (`decision`, `execution`) | Each logged operator invocation re-executed from its logged input reproduces its logged output record (reference and content) |
| `transition` | Replay capability 2: the logged bundle re-applied to the logged pre-state reproduces the post-state, and the pre-state is the stored state |

Capability 3, audit of external inputs, is the EXTERNAL entries themselves (adapter, environment, and in GOVERNED the authority source and the effect provider); they are never recomputed. Replay of a GOVERNED cycle uses a scratch journal and never writes to the stored run.

The cycle result records the runtime version, and `reexecution` compares the whole result, so a store replayed under a build other than the one that wrote it reports `reexecution` false ("cycle result differs") even when every content check matches; replay a store with the build that wrote it. Earlier builds behave the same (checked: a V2.3.225 store replayed under V2.3.226), and V2.3.230 does not change it. A store written before V2.3.230 can be resumed under 230 or 231: its `rpers` has no `holding`, so ℛ treats every level being left as held by a horizon condition (the pre-230 rule). Under 231 the record stays unknown until the regime returns to Mission (checked: a V2.3.229 store resumed under V2.3.230 and V2.3.231).

A missing record is reported, not raised: `integrity` names it and the check that needed it (`operators`, `transition`) does not match. A replay succeeds only when every check matches. The guarantee is content-addressed integrity: a record that no longer matches its reference is detected. It is not cryptographic authenticity: an actor able to rewrite a record and every reference to it is not detected, which would need an independently trusted commitment or an authenticated journal.

# 8. Exceptions and step 9

| Exception | Raised when |
|--|----|
| `AdapterError` | The adapter or environment did not supply a record the runtime needs (a continuation context, completion facts for an ended episode, an event source), or supplied one that contradicts the runtime's record (for example `in_hold` false for a held episode) |
| `RuntimeDefect` | Step 9 found a structural-invariant or orchestration violation, or an operator rejected a record the runtime built. `violations` lists them; `result` is the rejected cycle, also kept in `store.defects()` |
| `SpecificationFinding` | An operator reported that the owner text does not determine the result (SPEC_GAP or SPEC_DEFECT) |
| `RecordIntegrityError` | A stored content-addressed record no longer hashes to its reference |

Each leaves the loop state as it was before the cycle; a rejected cycle never becomes a continuation baseline. A failure of the store write at step 11 (an `sqlite3` error) does the same: the loop state, the applied configuration and a pending configuration change are unchanged, and nothing of the cycle is stored. In the GOVERNED profile the effect gate writes its admissions, and the provider executes, before steps 9 and 11; they keep their records (L-222-3 in the release notes). An admission's identifier is fixed by the cycle, so after a rejection or a failed commit of a cycle that wrote admissions, the re-run of that cycle on the same object, or after resume, collides with them (`sqlite3.IntegrityError` on `admission_id`); a new runtime on a store that holds a journal and no cycles is refused at construction (ValueError). No effect is executed twice, and the run cannot continue on that store (known defect RD-225-01).

# 8a. Reference-contract deltas

`pvpp_runtime.contract.DELTAS` lists where the runtime's loaded copy of STAGE_FIELD_SCHEMA v1.3 follows an owner that differs from it. The schema file itself is unchanged. Build 231 has three deltas (231 adds none):
- RCF-218-01: Σ's `candidates[].flags` accepts Adequacy's VIOLATING_CANDIDATE flag (Restoration Adequacy §9);
- RCF-222-01: Π, Π Completeness and the Constraint System accept `relaxable_classes_effective`, the declared class map minus governed removals (Governance Binding §4). The reference class-map read validates the declared map as before and uses the effective map only as a per-regime subset of it;
- RCF-230-01: ℛ accepts `R.rpers.holding` (optional), the condition labels that held the prior regime (ℛ §2: Rpers; ℛ §7 item 2: de-escalation per condition). Absent or null means not recorded, and ℛ then applies the pre-230 rule.

# 9. Command line

```
pvpp-runtime run SCENARIO.json [--store RUN.sqlite] [--full]
pvpp-runtime replay RUN.sqlite INDEX
pvpp-runtime version
```

`run` prints one summary line per cycle (`--full`: the complete cycle result). A scenario or store the runtime refuses, such as a `--store` file that already holds a run, is reported as one `pvpp_runtime: error: …` line on standard error with exit status 2, and nothing is written; the command line neither continues nor replaces a stored run. `replay` prints the replay report and exits non-zero on a mismatch. A scenario file is `{"unit", "profile", "initial_state", "cycles": [{"evidence", "policies", "context", "environment", "rebuild", "dt"}]}`; `examples/household_food.json` is a complete example.

# 10. GOVERNED profile

Given a governance configuration, the runtime runs the Governance Binding (Interface Specification v0.1) at its three points and nowhere else. The binding restricts declared inputs and execution; it never selects, ranks, repairs or executes.

**Configuration** (`pvpp_runtime.governed.check_config` validates it):

| Key | Content |
|--|----|
| `configuration_id` | Identity, traced with every binding call |
| `trusted_issuers` | `{issuer_id: Ed25519 public key, base64}`, pinned by the deployment |
| `roles` (optional) | `{"B1": role, "B2": role}`: the role an authority record must carry |
| `restrictions` | B1 restrictions: `{id, type, target, value, required, authority_ref?}` with type RISK_CAP (target `domain:class`), STALENESS_CAP, WC_FLOOR, DEPTH_FLOOR (target regime), COMP_LIMIT (target regime), EXCLUDE_CARE (target relation), PROFILE_REMOVE (target `{"profile": "fallback", "pair": [a, b]}`), RELAX_CLASS_REMOVE (target regime, value classes). A restriction with `authority_ref` rests on an authority record (purpose RESTRICT, scope = configuration id, subject = restriction id) |
| `permission_required` | Whether B2 requires a permission (an authority record with purpose EXECUTE, bound to the unit, the decision snapshot and the policy) |
| `advisories` | B3 advisories: `[{"kind": REPORT_ONLY | REFER_EXTERNAL_AUTHORITY | REQUEST_NEW_DECISION_CYCLE}]` |
| `provider` | Effect gate: `trusted_keys` (provider receipt keys), `timeout_seconds` (L-217-13), `expiry_margin` |

**Calls.** B1 at the snapshot: each restriction applied by its parameter-specific rule and traced with declared, effective and direction. A required restriction that cannot be verified uses the rebuild token: the authority source is refreshed and B1 is verified once more. If it still fails, the outcome is NO_SELECTION_INVALID_INPUT, subtype GOVERNANCE_CONFIGURATION. An optional one is not applied, and this is recorded. B2 at ε entry and at each continuation check, only after ε's sufficiency, fresh each time. B3 after a no-selection cycle or a FALLBACK or TERMINAL selection. Every call is logged in phase GOVERN with its configuration and time.

**Authority source** (duck-typed): `records(point, subject, unit, snapshot_id, scope_id, t)` returns the records offered; `evidence(record, t)` returns the independent evidence `{"issuer_standing", "delegation", "revocation": {"status", "revoked_at"}}`; `refresh()` (optional) refreshes it for the rebuild. Verification (`verify_authority`, GB §7) returns VALID, INVALID (MALFORMED, FABRICATED, SCOPE_MISMATCH, REVOKED, NOT_YET_VALID, EXPIRED) or UNRESOLVED (standing, delegation or revocation status not established; an issuer with no pinned key). Only VALID supports a permission.

**Configuration changes.** `result["governance"]["configuration_change"]` lists each changed parameter (restriction type and target) with its from and to values and its direction by the §4 row's own rule: a lower cap or a higher floor NARROWS, a larger set of removed classes NARROWS, a planning-depth floor change is NOT_MONOTONE, a computational limit is MODEL_LIMITATION, care exclusions and precedence removals are DEPLOYMENT_INTERVENTION. A required/optional change, and a change of `permission_required`, are directional. The overall direction is NARROWS, WIDENS, MIXED or UNCHANGED, otherwise NOT_MONOTONE or NON_DIRECTIONAL. Restriction ids carry no meaning in the comparison. A change between MODEL and GOVERNED is traced too: adding governance part-way through a run is recorded in the first GOVERNED cycle (from None, NARROWS), and removing it in the first MODEL cycle (to None, WIDENS), each with a `profile` parameter change; a configuration that restricts nothing gives UNCHANGED. The configuration a run starts with is not a change.

**Effect gate and journal.** Each B2 PASS under a required permission reserves an admission in the store's journal (phases RESERVED, ENTERING, OBSERVED, or reconciled; the journal never moves back). A realized event that names a `policy` (and optionally an `episode`) is that episode's own external effect. It must belong to exactly one admitted episode this cycle: an event naming only a policy that two admitted episodes share is refused as ambiguous. An admission is used for one effect; a second effect under it is refused. The intended effect (its complete canonical record and the SHA-256 of that record) is recorded in the journal when the admission moves to ENTERING, before the provider is called. The effect passes only on a provider receipt that verifies against a pinned provider key, the admission, its grant and that recorded effect. An event without an admission is refused. A timeout, a provider error or a receipt that fails verification is INDETERMINATE: the event stays typed uncertain in the bundle and is never retried. **Effect provider** (duck-typed): `execute(admission, effect)` returns a signed receipt; `lookup(admission)` returns the receipt or None.

**Reconciliation.** `rt.reconcile(admission_id, now=None)` never executes anything. It first verifies the journaled grant's signature (L-217-14); a failure raises `ReconciliationUnknown`. The outcomes:
- RECONCILED_EFFECT, on a provider receipt that verifies against the effect recorded in the journal (if no effect was recorded the result is UNKNOWN, EFFECT_IDENTITY_NOT_RECORDED; an altered effect record raises EFFECT_RECORD_INTEGRITY);
- RECONCILED_NO_EFFECT, when native entry was never recorded, or the grant expired more than the margin ago and the provider's lookup returns no receipt (evidence of non-execution, not proof of it);
- UNKNOWN, with a retry time, while the grant is still redeemable.

The settled phase and its reconciliation row are written in one transaction. An admission already settled is reported with its phase and basis ALREADY_SETTLED, or SETTLED_ROW_MISSING when it was settled by reconciliation but has no reconciliation row (a store written before V2.3.225, or changed outside the runtime); nothing is written. A reconciled effect is not applied to state (`layer1_handoff: false`).

Other failures: `reconcile` raises ValueError outside the GOVERNED profile or for an unknown admission, and KeyError when the configuration has no `provider` section (allowed when permission is not required). The provider's `lookup` is called without the gate's timeout, and an exception from it propagates.

**Restart.** The store keeps the configuration the run last applied (metadata `governance_applied`; `profile_kind` is the profile of the last committed cycle) and the admission journal. A host that restarts a run passes `resume=True` with the same configuration, and again its authority source and effect provider, which are not stored. A missing or different configuration is refused (ValueError), so that no restart can change the profile or the configuration untraced. The comparison is exact on the validated configuration: key order does not matter, but list order does, so restrictions or advisories given in another order count as a different configuration (refused). To change or remove governance after a restart, the host resumes with the stored configuration and calls `configure`. The binding defines no authority for configuration changes (GB §4 rule 5 requires that they be traced), and the runtime asks for none. `reconcile` needs the GOVERNED profile in effect: after governance is removed, a journal can be reconciled again only once a cycle has run under a configuration.

**Results.** `result["profile"]` is GOVERNED, and `result["governance"]` carries:
- the configuration and any configuration change, with its direction;
- B1 (trace, labels, not-applied restrictions, authority states);
- B3 where called;
- the effects and admissions.

A result computed under a deployment intervention or a model limitation is labelled and `reported_as_agent_decision` is false.

In MODEL, `result["governance"]` is None, except in the first MODEL cycle after governance was removed: it carries `configuration` None, `configuration_id` None, the `previous_configuration` and the `configuration_change`.

**Fixtures.** `FixtureAuthority`, `FixtureProvider` and `issuer_key(n)` (deterministic keys, for tests only). The `cryptography` package is needed only in GOVERNED (`pip install pvpp_runtime[governed]`).

# 11. Governed host state synchronization (build 237)

`Runtime.synchronize_state(state, sync_id, source_id, source_revision, observed_at, admission_ids)` is an additive integration API for a trusted host using GOVERNED permission-required execution. The host must obtain the complete absolute Layer 1 state from its own system of record after receipt reconciliation; the runtime does not infer state from a receipt or effect delta. The supplied JSON object must include all existing Layer 1 fields and finite JSON values. Each linked admission must be committed, `RECONCILED_EFFECT`, and backed by a verified signed-receipt reconciliation row.

The API stages one immutable snapshot for the next cycle and returns `PENDING`. An exact duplicate sync ID and request is idempotent. Conflicting reuse, a second pending snapshot, stale source revision, an invalid admission, a pending recovery checkpoint, or a stale runtime base fails closed. Staging does not mutate Layer 1 or rewrite any committed cycle.

The next cycle logs the snapshot as an external `STATE_SOURCE` invocation and uses it as `S_before` before the adapter and decision calls. Cycle state and snapshot consumption commit in one transaction. A failed cycle leaves the synchronization pending; recovery from a saved checkpoint can consume it in the recovered-cycle commit. Replay verifies the invocation records, the durable synchronization entry, the pre-state binding and the snapshot hash. This component does not authenticate the host or establish that its source data is authoritative; those are deployment responsibilities. Reconciliation itself remains journal-only and reports `layer1_handoff: false`.

# 12. Recovery binding for host state snapshots (build 238)

Before a recovery session can inspect provider receipts, build 238 cross-checks a checkpoint's staged synchronization context against the durable PENDING state-sync row, including run, unit, target cycle, base-state hash, complete snapshot, source identity/revision and linked admissions. It also requires exactly one logged `STATE_SOURCE` event whose metadata and output snapshot match that row, and verifies the effective pre-state in the saved cycle context equals the snapshot. Missing, altered or inconsistent sync evidence raises `RecoveryBlocked`; the checkpoint and pending snapshot remain available for diagnosis. Checkpoints without a host synchronization record continue through the existing recovery validation path. This is recovery-integrity hardening and does not authenticate the host.

# 13. Recovery event identity and ordering (build 239)

Build 239 further requires the one state synchronization source event to use phase `EXTERNAL`, stage `state_snapshot`, operator `STATE_SOURCE`, and sequence zero. Candidate source events are identified by any of those event markers or by the snapshot metadata shape, so changing one marker alone does not hide the event. Duplicate and malformed source-event evidence is rejected before provider receipt lookup. A valid pending-sync checkpoint continues through the regular saved-cycle recovery path; this does not prove host-source authenticity.


# 14. Recovery error normalization and interruption boundaries (build 240)

During RecoverySession checkpoint loading, semantic RecoveryBlocked errors retain their reason. Unexpected ordinary exceptions from checkpoint shape, content-address, and evidence validation are exposed as `RecoveryBlocked('CHECKPOINT_EVIDENCE_INVALID')`, with the original exception chained as the cause. This normalization applies to checkpoint loading; errors raised later while completing recovery retain their existing behavior. Recovery commit remains atomic: process death before transaction completion is expected to roll back; process death after successful commit leaves the cycle committed and checkpoint retired. Build 240 tests these two interruption boundaries with subprocess termination.


# 15. Host state sync after explicit recovery

Build 242 accepts admissions in RECONCILED_EFFECT with a most recent reconciliation basis of either PROVIDER_SIGNED_RECEIPT_VERIFIED or RECOVERY_SIGNED_RECEIPT_VERIFIED. Both paths verify the provider signed receipt. Existing run/cycle, pending checkpoint, snapshot, source revision and admission checks continue to apply. This accepts verified recovery provenance; it does not authenticate host snapshot truth.


# Qualified baseline path extension in 2.3.244

This is a versioned runtime input extension under the benchmark D28 reading. It is not text added to canonical H v1.9. See RUNTIME_READINGS.md and O-3. The host supplies it in the adapter's H evidence at domains[].branches[].qualified_path, and marks that branch evidence=PREFIX_QUALIFIED, model=SOLVER, solver_valid=true. PREFIX_QUALIFIED without the path, or a path with legacy OK/MISSING evidence, is an integrity refusal. Legacy OK without a path retains legacy behavior. The host must never relabel incomplete evidence OK to avoid the marker.

The runtime loads schema v1.5; v1.3 and v1.4 are preserved historical artifacts. Arbitrary censor_bound or per-branch window shortcuts remain rejected. Global H/G evaluation window W is unchanged. H derives each prefix endpoint from the declared samples.

| Path field | Type and required meaning |
|--|--|
| domain_id, branch_id, snapshot_id | Nonempty identities matching the actual enclosing record and current H snapshot |
| domain_revision, threshold_revision, h_revision | Nonnegative integers matching enclosing domain/threshold/H revisions |
| source | PERCEIVED, matching the enclosing source |
| model_id, model_revision, continuation_id | Required nonempty model/continuation IDs and nonnegative model revision; host must bind these to its actual model and continuation |
| window, sample_step | Finite positive numbers; window equals W, and W/sample_step is an integer |
| complete | true explicitly attests that the host disclosed the complete scheduled samples |
| samples | Nonempty ordered records described below |

Each sample has a unique id, finite nonnegative time on the declared grid, phase (SNAPSHOT, ATOMIC, AFTER_REALIZATION, BOUNDARY), status (IN, OUT, UNRESOLVED), and a nonempty evidence_refs list. Exactly one sample at time0 is the SNAPSHOT. Every grid time through W must appear; later groups must finish with BOUNDARY, ordered ATOMIC then AFTER_REALIZATION then BOUNDARY. Multiple boundary samples at a time are allowed and all participate: one OUT/UNRESOLVED is never discarded in favor of an IN peer. The runtime cannot prove that the host disclosed every event or that references resolve to true evidence. Evidence refs are not dereferenced or authenticated by H.

A fully IN group extends the supported prefix. An unknown tail after positive prefix k yields RIGHT_CENSORED k, never EXACT_FINITE k. If k=0, H returns UNRESOLVED. Unknown at snapshot or at/before an asserted later crossing remains UNRESOLVED. An exact crossing requires qualified independent solver support, a matching first supported OUT sample, and window_supports_crossing=true. This extension represents exact discrete-model grid crossings only; samples do not justify interpolation or a continuous first-exit time. Use finer qualified model resolution or remain unresolved rather than round an unqualified crossing.

An exact branch plus a sibling censored before that crossing sets unresolved_branch_could_cross_earlier=true. This prevents G from promoting its lower bound to the exact time and prevents R from using an unsupported certificate for de-escalation. Equal/later censoring does not introduce an earlier-crossing flag. Build245 extends the same check to UNBOUNDED_UNDER_STATED_ASSUMPTIONS peers: coverage ending before the earliest exact crossing also prevents certification. Equal/later coverage remains sufficient against an earlier sibling crossing. This corrects RR-244-U1; it is not a claim of complete H qualification.

All path inputs are journaled and replayed by the existing cycle protocol. Replay proves deterministic execution of supplied inputs, not their factual correctness. The current M15 adapter must adopt the marker/path together and bind real snapshot, model, continuation and evidence identities. Diagnostic archived-PRE identities are not actual run identities. A new runtime wheel alone does not complete D28 or authorize scientific P0/P1/M2.


# Certificate terminology and build245

G.certified identifies the membership type (for example EARLIEST_FINITE versus PRECAUTIONARY). It is not R.h_G_cert and must not be used as a substitute. An exact envelope can still have could-cross-earlier uncertainty, leaving G.certified true while the actual R horizon certificate is absent. Read the R record for h_G_cert and its absence reason. UNRESOLVED_PEER is an existing generic diagnostic label for the envelope uncertainty flag; its use does not imply that every sibling has the literal UNRESOLVED status.


# Build 2.3.246 mixed non-exact coverage correction

When a domain has no exact, unresolved or breached branch, its censored and conditional UNBOUNDED branches compete by their supported lower bound. If the shortest conditional coverage is strictly shorter than the shortest censor, H returns UNBOUNDED_UNDER_STATED_ASSUMPTIONS with that coverage. Otherwise it retains RIGHT_CENSORED with the shortest censor bound; ties retain the legacy censored status. A shorter conditional claim therefore remains precautionary in G and may retain the Stab_d floor under the existing R threshold. Coverage alone is not a horizon certificate. The exact-envelope flags from 244/245 remain unchanged.


# Build 2.3.247 descriptive structural alignment API

Import evaluate_alignment from pvpp_runtime or pvpp_runtime.scaling. This pure function implements only the alignment predicate and network measures of preserved Layer 4A v1.10 sections 3–4. It is outside the single-unit operator pipeline. No Layer 4A stage is added to the frozen dispatcher or schema. No result is a regime, selection, licence, adequacy result or evidence of real live-set qualification.

Request contract version 1:
- Top-level exact fields: protocol (record), relationships (list).
- Protocol exact fields: declared (bool), tau_c (finite rational in [0,1]), rule (one of the two strings below).
- Each relationship exact fields: pair, live_ij, live_ji, compat, representations.
- pair is two distinct unit identifiers separated by one hyphen. Unit identifiers cannot contain hyphens or surrounding whitespace. Reverse duplicates count as the same undirected relationship and are refused, as are self-pairs.
- Live lists contain distinct nonempty class strings without leading or trailing whitespace. Padding refuses; it is never stripped or normalized. Case remains exact-match. They are caller assertions that the units actually qualified these classes through their own Graph/Pi/Constraints/Adequacy under current commitments and state. This function does not establish that qualification.
- compat maps common live classes to TRUE, FALSE or UNRESOLVED. Missing class evidence stays UNRESOLVED. Extra compatibility-class keys are refused.
- representations is a map from the pair's unit identifiers to maps of live-class strings to nonempty representation strings without leading or trailing whitespace. Missing unit/class representation is permitted and remains unknown when the protocol needs it.

DECLARED_VALUES consumes compatibility attestations supplied by an application protocol declared before evaluation. Each TRUE attests all owner conditions: meaning, expectations/confidence, and applicable constraints/commitments. This API does not independently verify the protocol declaration, provenance, identity, truth or completeness of those attestations.

SAME_TERMS_SECURITY_CONDITIONS is a bounded runtime protocol for the preserved shared-label counterexample. For this bounded protocol, representation strings are canonical term/security/condition identifiers supplied under the declared application protocol, not free-text semantic descriptions. Distinct identifiers denote incompatible forms under that protocol; this API does not verify that binding. Different supplied representation identifiers therefore disprove meaning compatibility only under that declared contract. An explicit TRUE attestation conflicting with different representations refuses. When a representation is missing, an explicit FALSE attestation remains FALSE because it decides the conjunction; absent, TRUE or UNRESOLVED attestations remain UNRESOLVED. Equal representations do not establish the other conditions: an explicit compatibility attestation is still required. This protocol is not a general semantic-equivalence solver.

Without a declared protocol, supplied compatibility values cannot resolve common classes. The empty intersection is NOT_ALIGNED; any TRUE common class is ALIGNED; otherwise an UNRESOLVED common class keeps UNRESOLVED. Output common lists and relationship maps are sorted. Counts derive from unique relationships. A_lo, A_hi, coverage and resolved_fraction are exact Fraction values. Use pvpp_runtime.trace.dumps for canonical rational serialization. N=0 gives NOT_APPLICABLE fractions/threshold; no resolved-only denominator gives NOT_REPORTED. Thresholds use the whole interval, never the resolved-only fraction.

Invalid requests return only integrity with stage L4A, subtype, kind and field; there are no partial metrics or threshold claims. The request shape and integrity contract are runtime-defined, separate from the unchanged Stage Field Schema v1.5. Calls do not mutate or persist input, verify actual source/evidence bindings, or authorize external effects.

The twelve historical T8 fixtures are covered by a separately labelled supplemental component qualification. Historical 469-case protocols retain their 16 NOT_RUN results. Full Layer 4A, complete MODEL/GOVERNED and host deployment remain unqualified.


# Build 2.3.248 descriptive protocol corrections

D1 preserves explicit FALSE despite missing representation evidence. D2 refuses padding in live-class and representation identifiers, matching the canonical identifier contract. Exact case is preserved. Pair syntax is still exactly two distinct identifiers with one separator; hyphens inside unit identifiers are not supported and refuse. No identifiers are trimmed. This is not a change to real protocol/evidence-binding duties or the bounded descriptive scope. Full Layer4A and production gates remain open.


# Build 2.3.249 identifier format boundary

RR-248-R1: Unicode format characters (category Cf in Python unicodedata) refuse with INVALID_FIELD_TYPE, without partial metrics. The guard covers live classes, representation identifiers, pair/unit identifiers and identifier mapping keys. It applies anywhere in each identifier, including the interior; no character is silently removed. Existing leading/trailing whitespace refusal, case-sensitive comparison and permitted inner spaces remain unchanged.

Caller obligation: identifiers must conform to the protocol’s declared positive identifier profile: NFC; no Cc, Cf, Cs, Co or Cn; no default-ignorable code points; no whitespace other than U+0020; and no padding. These are integration obligations. The evaluator checks only Cf and padding; acceptance does not attest profile conformance. The evaluator compares exact code points. It performs neither NFC normalization nor NFC validation; NFC/NFD equivalence and alias resolution are caller/protocol responsibilities. Acceptance does not attest canonical provenance or real semantic identity. Future external-source integration must enforce that boundary before deriving results from such identifiers.

D1/D2 remain closed in the independent248 closeout. The component remains accepted only at its bounded descriptive scope, not full Layer4A, MODEL/GOVERNED, host or production qualification. See IMPLEMENTATION_PROVENANCE.md for correction origins.


# Build 2.3.250 pinned candidate evidence binding

Import bind_candidate_evidence and BindingRefused from pvpp_runtime.alignment_binding.

bind_candidate_evidence(store_path, source_pin, registry) opens an existing SQLite file in read-only mode, takes one read transaction, and returns bounded candidate evidence or raises BindingRefused without a partial export. It never creates a missing store or invokes the original provider, adapter, learn or remember callbacks.

Supported source scope is deliberately narrow: latest committed cycle, current runtime version, MODEL profile without governance context or admission history, no checkpoint/pending synchronization/recovery/rebuild, SELECTED outcome, complete orchestration and deterministic replay with the fixed pure default callbacks. Latest means highest committed index in the read snapshot, not wall-clock freshness or synchronized counterpart time. Unsupported sources refuse. This is not a migration or GOVERNED binding API.

source_pin has exactly: unit_id, run_id, cycle, snapshot_id, cycle_sha256, pre_state_sha256, post_state_sha256 and profile_sha256. Requests are defensively snapshotted before validation and replay. snapshot_id is nonempty ASCII of at most 160 characters. cycle is a nonnegative integer, run_id is the runtime's lowercase 32-hex UUID, and the four hashes are lowercase SHA-256. Pins must come from a caller-trusted source and are checked against committed records, metadata and cycle-run identity. Hash consistency is not source authentication. The pin includes full loop states, not only Layer1 values.

registry has exactly: identifier_profile, registry_id, revision and registrations. identifier_profile must be ASCII_OPAQUE_V1; revision is a positive integer. Each registration has exactly class_id, candidate_id and counterparty_id. Class IDs are unique in this initial contract; self-counterparties and unknown candidates refuse.

ASCII_OPAQUE_V1 permits only [A-Za-z][A-Za-z0-9_]{0,63} for class, registry and unit/counterparty identifiers. ASCII_REFERENCE_V1 permits [A-Za-z][A-Za-z0-9_-]{0,63} for exact legacy candidate references. These positive profiles are runtime contracts, not claims of UAX31, PRECIS or UTS39 compliance. They are inherently NFC, exclude all non-ASCII/default-ignorable characters, and forbid all whitespace, including U+0020. Case is exact. Aliases/confusables are never guessed or normalized; semantic registry associations remain caller-declared.

The export records PI membership, Graph-family presence, Constraints validity and Adequacy class. It retains adequacy flags and input/output references for Graph, PI, PI Completeness, Constraints, Projection and Adequacy, plus digests of source S/K/M/Com/Act context. Qualification is true only for a recorded family, valid Constraints membership and ROBUSTLY_ADEQUATE or RISK_TOLERANT_ADEQUATE status. Removed or inadequate candidates remain unqualified. This condition is a bounded candidate-evidence filter, not an amendment of owner liveness semantics.

Output scope is CANDIDATE_EVIDENCE_ONLY. The class-to-policy and counterparty associations are not semantically verified. Graph-family presence is not proof of a particular policy-to-transformation edge; recorded context digests do not independently validate actual PP/SPV, memory or commitments. The export is not a D87 live set, compatibility, joint feasibility, alignment, selection, authority or authenticated host evidence. No result is fed to the governing pipeline. Full integration selection-firewall enforcement remains open.

The export hash identifies its canonical record and provides consistency, not a signature. Source failures normalize to BindingRefused with chained diagnostic exceptions. Full MODEL/GOVERNED, host, multi-agent lifecycle, consolidated NOT_RUN successor and production qualification remain open.

## Build 2.3.251 request types and read transaction

Both source_pin and registry accept only exact built-in JSON types recursively, including plain str keys, dict objects and list objects. Subclasses are refused with BindingRefused before source validation. The defensive request snapshot contains only these plain values; the export source_pin equals the validated plain pin.

The call holds a shared SQLite read lock for its duration in rollback-journal mode, including replay, so concurrent writers wait and may reach their lock timeout. Bind against a quiescent unit or a SQLite backup copy. Pins bind record content, not file location or host; a byte-identical copy can satisfy the same pin.

# Build 2.3.252 pinned protocol registry

Import bind_protocol_registry and RegistryRefused from pvpp_runtime.alignment_registry. Call bind_protocol_registry(store_path, source_pin, registry, declaration, trusted_anchor). The accepted alignment_binding module and descriptive evaluate_alignment API are unchanged. No evaluator-feeding path is implemented; RR-249-R1 remains OPEN there.

This additive API verifies a caller-trusted, exact protocol declaration and its association with recorded local candidate evidence. It does not verify semantic truth, issuer standing/delegation/revocation, counterpart stores, full live sets, compatibility or selection. It is not GOVERNED VerifyAuthority. The authority ID names a caller-trusted declaration source, not a runtime-granted role or permission.

trusted_anchor exact fields: authority_id, protocol_id, protocol_revision, registry_id, registry_revision, declaration_sha256. The deployment must obtain this anchor independently of untrusted declarations, authorize the issuer and select the currently valid revision. Supplying an anchor computed from untrusted input defeats this trust boundary. The API has no global latest-revision database, time validity or revocation source. Changed approved declarations require a new trusted pin.

declaration exact fields: authority_id, protocol_id, protocol_revision, rule, unit_id, registry_sha256, classes, bindings. Source pin and registry have their unchanged 251 shapes. Revisions are positive exact integers; hashes are lowercase SHA-256 under pvpp_runtime.trace.sha canonicalization. authority/protocol identities and revision match the anchor; the registry hash matches the exact registry; the source pin is independently validated by the unchanged 251 binder; registry identity/revision match the anchor. rule is SAME_TERMS_SECURITY_CONDITIONS only, naming the existing bounded protocol without computing compatibility.

Each classes row has exactly class_id, terms_id, security_id and conditions_id. These are protocol-scoped identifiers for authority-declared definitions, not natural-language interpretation or proof that two real contracts agree. Each bindings row has exactly class_id, candidate_id, counterparty_id, pi_candidate_sha256 and definition_sha256. Catalogue and binding class inventories must match the validated registry exactly, without duplicates, omissions or extras. Each row binds the exact registered candidate and declared counterparty to sha(class_definition) and sha(recorded_Pi_candidate). The latter covers the actual Pi record (id, family, addressed domains, violated constraint), not a complete executable policy or a Graph transformation edge.

All new identifiers follow ASCII_OPAQUE_V1; candidate references follow ASCII_REFERENCE_V1. All request containers, keys and scalar types are snapshotted using the unchanged exact-built-in discipline. No normalization, aliases or Unicode equivalence is guessed. A separate read-only transaction retrieves the content-verified Pi record; it refuses if the pinned cycle changed or a newer cycle appeared between the source export and this read. As with the accepted binder, read locks can delay concurrent writers; use a quiescent unit or a SQLite backup copy. No source file or original callback/provider is written or invoked. Concurrent changes after return are outside this snapshot contract.

Output scope is PINNED_PROTOCOL_REGISTRY_ONLY. It includes the unchanged source_evidence export, protocol identity/rule, class_bindings with definitions and bindings, declaration/anchor/registry digests and its export_sha256. authority_basis states CALLER_TRUSTED_DECLARATION_PIN_NOT_GOVERNED_AUTHORITY. Removed or inadequate candidates remain unqualified in source_evidence even if their declared semantic association is authorized. No live set, compatibility value, alignment, threshold, selector or execution permission is produced. Pins and exports bind content, not location or host. Refusals normalize to RegistryRefused with no partial export and a chained diagnostic.

# Build 2.3.253 anchor lifetime correction

source_pin_sha256 is removed from the exact declaration shape. Anchors remain valid across cycles while the declared unit, protocol, registry, class definitions and recorded Pi candidate content match. Supply a fresh, caller-trusted source pin for each cycle; the unchanged 251 binder validates that cycle and its record/state/profile hashes. Reusing a declaration never authorizes a stale source pin.

A changed recorded Pi candidate under an unchanged declaration refuses with PI_CANDIDATE_MISMATCH. Changed declarations, including definitions, refuse under an old anchor with DECLARATION_NOT_PINNED. Changes to registry content or identity/revision, protocol identity/revision/rule, unit, definitions or declared candidate/counterparty associations require a newly approved declaration and anchor. Definitions are not reinterpreted from a shared class label. The one-time 252 declaration shape is incompatible: legacy declarations containing source_pin_sha256 refuse with DECLARATION_SHAPE and require deliberate reissuance in the 253 shape. No silent migration or re-pinning is performed.

Content matching does not prove that an anchor is currently authorized. Freshness, current-revision selection and revocation remain deployment duties; no clock, revocation source, issuer standing or signature verification is added. Concurrent source changes between the two reads still refuse, including a same-index rewrite with SOURCE_CHANGED_DURING_BIND.

RegistryRefused preserves only explicit BindingRefused kinds from the accepted validators. All other unexpected exceptions, including other ValueErrors, map to SOURCE_OR_DECLARATION_INVALID with the original cause chained. No counterpart binding, live-set derivation or evaluator path is added. RR-249-R1 remains OPEN; complete MODEL/GOVERNED/Layer 4A/host/Python 3.14.3/production qualification remains open.
