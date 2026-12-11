# Governor 1.0 Beta (0.9.0b2): what it does not do

*One page. Read this before the Integration Guide.* The Governor is the runtime layer of the Productive Value–Productive Power (PV-PP) framework that sits between an AI
agent and its tools. This Beta runs in **advisory mode only**: it assesses each tool call and attaches advice, and it **never blocks or changes a call**, but its work around each governed call takes time (see item 16). It is
**not a safety system.** Do not rely on it to prevent any action. Everything below is a known limit; each is recorded with its test, or the reason it has none, in the
threat model and the build reports.

## It does not stop anything

1. **It never blocks.** An agent that calls the tool directly, or ignores the advice, is not stopped (TM-24). Enforcing mode does not exist in this build and is refused
   at start, in the configuration and at run time.
2. **The advice can be imitated.** A tool can put advice-looking text in its result, and in shadow mode a forged advice key passes through unchanged (F-M26). Advice is
   not authenticated in the Beta.
3. **One process holds all four roles** (agent, provider, host and reconciler) inside the connector (TM-25). A compromised connector holds all of them. There is no
   separation of duties in the Beta.

## It runs on fixture parts

4. **The reference pack, issuer and provider are fixtures.** The domain pack is a reference frame, the issuer key is a file key, and the provider key is **public in the
   source** (TM-05): a reader of the source can sign a receipt. These are reference test values, not a real pack, a real issuer or a real provider. Real keys, a key
   service and revocation do not exist yet.
5. **The host's state is believed as given** (TM-26). The Governor does not check that what a host reports is true.
6. **No proxy is shipped.** The Gate trusts the principal header its proxy asserts, and checks only the peer's user id on the Unix socket (TM-02). Transport security and
   client certificates are the proxy's job. The Beta runs on **Linux** only (it needs peer credentials on the Unix socket).

## Known defects, accepted for the Beta

7. **F-M22, unit lockout.** After six cycles without a reconciled effect, a unit answers `UNRESOLVED`. Not a release; advice only. In 0.9.0b1 the demonstration unit reached this by six ordinary calls; in 0.9.0b2 the demonstration host's observation times follow the unit's cycle clock, so ordinary calls no longer do it, but repeated refused payments still do. Only one narrow route clears it (Build 2.3.271): a confirm-only re-observation: the authorized host's refresh of newly observed evidence for a later cycle (`reobserve`,
   Integration Guide section 7), which works only when the host's values already equal the Runtime's, only with the connector stopped, and on trust: the Runtime cannot check that the host observed anything. If the values differ, the refresh is refused (`STATE_CONFLICT`) and the unit stays locked. A host that
   ignores the advice (the stock demonstration host executes refused payments) diverges and cannot be recovered.
8. **F-M23, most store edits are undetected.** Editing a stopped unit's SQLite store changes behaviour without a refusal in 11 of 15 tested kinds of edit. None caused a second
   release. A deleted tail of an audit journal is also not detected (TM-09).
9. **F-M24.** The connector's journal records a tool name exactly as the tool server sent it.
10. **F-M25.** `health` cannot see the Gate's own unit state (the Gate has no route that reads it, so no route reads the unit's cycle clock either).
11. **F-M27.** Deleting or editing the connector's state file after an interrupted cycle leaves that unit without advice for good.
12. **F-M28, file modes.** The Runtime's store and the reference issuer's ledger follow the process umask (0644 under 022); the Gate's and the connector's own files are 0600.
    Keep the directory that holds the stores at mode 0700 (the quickstart does). If the directory is opened to other users, they can read the store.
13. **A slow tool.** There is no timer on a downstream tool call: while it runs, later calls to the same unit are `UNIT_BUSY`. Other units are not affected. Slow requests to
    the Gate were never fuzzed (TM-18). Load and flooding are unmeasured (TM-19). `observed_at` in a state report is not evidence of freshness (TM-12).
14. **Re-observation limits (new in 0.9.0b2).** The recovery in item 7 has been run by the author on x86_64 Linux (CPython 3.13 and 3.12) and once by the owner in a Linux aarch64 container (CPython 3.12), against the declared refusal-honoring demo host only.
    It is not qualified for governance configurations that restrict the staleness limit, it needs the pack and the Runtime to agree on the staleness limit, and a running connector can overwrite its revision.
    Any other way to feed the Runtime an observation is not documented, offered or tested.
15. **Freshness and the clock (new in 0.9.0b2).** Observation times use the unit's cycle clock (one tick per governed cycle). Freshness is `0 <= t - obs_t <= L`, both ends inclusive, with L from the pack frame. A later `observed_at` is not freshness (TM-12).
    A re-observation may change only `obs_t` (forward, same keys); the host's assertions stay trusted within that scope. A real host cannot read the clock from the Gate and must keep its own count (Integration Guide section 8).

16. **Latency.** The connector forwards every call whatever the advice says, but each governed call is wrapped in Gate requests (PROPOSE, DECIDE, ISSUE, REDEEM before it; RECEIPT, RECONCILE, STATE-SYNC and a state-tool call after it). On the demonstration set-up of Build 2.3.270, on an idle Linux x86_64 host, one `demo-call` (process start included) took a median of 0.25 s with the Gate up and 0.16 s with the Gate down (10 and 5 runs; not a benchmark; not repeated for 0.9.0b2). If the Gate or the state tool is slow, the connector waits up to its configured limits (`gate_timeout_s` and `state_tool_timeout_s`, 5 s each by default; `finish_budget_s`, 20 s) before it fails open. Load is unmeasured (TM-19).

## How it was tested

Every test in this repository was written and run by the same author, an AI model (Claude, Anthropic) working for the owner, **author-run and non-independent**. No independent
security review has been done. The author ran it directly on x86_64 Linux (CPython 3.13 and 3.12). The owner ran it once in a Linux aarch64 container (Docker on an Apple-silicon Mac,
CPython 3.12.16); that is the only aarch64 evidence, and it does not qualify macOS native operation, which has not been run. The container kit in `release/container/` has not been run by anyone (the owner's
Docker run used a different script that is not in this repository). The dependency pins list wheels for Linux x86_64 and aarch64 and macOS arm64 on CPython 3.12 and 3.13 (checked to resolve; run only
where this paragraph says so); other platforms are untested. `QUALIFICATION_STATUS.md` separates author-run, owner-run and untested configurations.
