# Release notes: Governor 1.0 Beta, version 0.9.0b2

**Advisory mode only. The Governor never blocks a call, and it is not a safety system.** This is a Beta of the Governor, the runtime layer of the
Productive Value–Productive Power (PV-PP) framework. Read `BETA_LIMITS.md` first.

## What it is

One Python distribution, `pvpp-governor` 0.9.0b2 (CPython 3.12 or newer; Linux), containing: the Gate (the cycle of PROPOSE, DECIDE, ISSUE, REDEEM, RECEIPT, RECONCILE and
STATE-SYNC), the service that hosts it on a Unix socket, the reference domain pack and issuer, the MCP connector that attaches advice to tool results, the decision engine
(`pvpp_runtime`), and `pvpp_beta_kit`, a one-unit demonstration set-up. Licence: Apache-2.0. Dependencies are exact pins with sha256 hashes
(`release/requirements-beta.txt`), listed in a CycloneDX SBOM (`release/sbom.cdx.json`) with a licence audit (all permissive).

## What this release was checked for

- The pinned dependencies install with `--require-hashes --only-binary=:all:`, and the wheel installs over them. The package runs from the installed wheel, refuses enforcing
  mode at start, in configuration and at run time, and writes nothing when it refuses.
- The Operator quickstart runs as written, from a clean virtual environment.
- A process that is not the configured proxy user cannot connect to the socket in its default mode, and on an opened socket gets the closed `UNAUTHENTICATED` refusal and
  changes nothing (TM-01).
- Files the Gate and the connector create are owner-only, except the two exceptions in F-M28.
- The public repository content has no local paths, owner-only markings or owner records, and every file is licensed (REUSE-compliant by `REUSE.toml`).

## Test result and its exception

The author's full development tree ran **1,397 passed and 1 failed.** The one failure is a historical control (it compares the source with a Build 2.3.259 pin) that fails the same
way on the unchanged previous build; the owner accepted that single exception for this build. It is not a pass. One earlier run also failed one intermittent test, which is
unexplained and still open. This public tree carries a subset of those tests. Run from a clean install with every pin, that subset gives **1,363 passed, 11 skipped, 2 failed, 0 collection errors** (11 December 2026); the two failures are tests of the earlier placeholder state of `SECURITY.md` and are explained, not hidden, in `QUALIFICATION_STATUS.md`, which has the full account.

## What changed from 0.9.0b1

- **Recovery from the unit lockout (F-M22), narrowly.** A state-sync may carry `basis: HOST_REOBSERVATION` (Gate API v0.4.2, one optional field; v0.4.1 clients are unaffected). The Runtime accepts it only as a confirm-only refresh of observation times; the demonstration kit adds `python -m pvpp_beta_kit reobserve --config ...`, run with the connector stopped (Integration Guide section 7).
- **Demonstration host.** `demo-server --decline-payments` declines `finance.pay_invoice` so a refused payment never reaches its ledger; the stock server still executes it. The demonstration host's observation time now follows the unit's cycle clock instead of staying at the seed's value (CR-271-1).
- **`--describe`** reports the schema file the Gate actually loads (`gate_api_v0.4.2.json`) and the build label 2.3.271.
- Version 0.9.0b2. Nothing in the framework changed; this is a Runtime and Gate change.

## Known limits carried into this release

F-M22 (unit lockout; one narrow recovery, see above), F-M23 (store edits mostly undetected), F-M24 (tool name as sent), F-M25 (`health` blind to Gate unit state), F-M26 (advice can be imitated), F-M27
(state-file loss strands a unit's advice), F-M28 (store file modes). All are described in `BETA_LIMITS.md`.

## Not done

- No independent code or security review; every result is **author-run, non-independent**.
- Platforms. The author ran this release directly on **x86_64 Linux** (CPython 3.13 and 3.12). The owner ran it once in a **Linux aarch64 container** (Docker on an
  Apple-silicon Mac, CPython 3.12.16); that one run is the only aarch64 evidence. **macOS native operation has not been run and is not qualified**: a Docker run on a Mac is a Linux run.
  The container kit (`release/container/`) has not been run by anyone; the owner's Docker run used a different script that is not in this repository. The pins resolve for macOS arm64;
  that is all that was checked there. See `QUALIFICATION_STATUS.md`.
- No load test, no real keys, no reference proxy, no enforcing mode. These come before a 1.0, not before this Beta.

## Upgrading

There is no earlier release. A configuration written for this Beta is not promised to work with a later one.
