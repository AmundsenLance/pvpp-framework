# Governor 1.0 Beta (0.9.0b2)

The Governor is the runtime layer of the Productive Value–Productive Power (PV-PP) framework that sits between an AI agent and the tools it calls. In this Beta it
runs in **advisory mode only**: for each tool call it assesses the call against a unit's state and attaches advice to the result. **It never blocks, delays or changes a
call.** It is **not a safety system**: do not rely on it to prevent any action.

## What is in this repository

| Part | What it is |
|---|---|
| `gate_source/`, `service_source/` | The Gate (the decision and permit cycle) and the service that hosts it over a Unix socket (Linux). |
| `pack_source/`, `authority_source/` | The reference domain pack and the reference issuer. **Reference test values only**: they stand for a real pack and issuer; they are not one. |
| `connector_source/` | The MCP connector: a stdio proxy that sits in front of an MCP tool server and attaches the Governor's advice to each result. Fails open. |
| `source/` | The decision engine (`pvpp_runtime`), its tests and the API reference. |
| `beta_kit_source/` | `pvpp_beta_kit`, a one-unit demonstration set-up used by the quickstart. |
| `release/` | Pinned requirements, the SBOM, the licence audit, the release tools, and the Integration Guide, Operator quickstart, Release Notes and Beta limits. |

Start with `release/docs/BETA_LIMITS.md` (one page: what this Beta does not do), then `release/docs/OPERATOR_QUICKSTART.md`.

## Provenance and review status (please read)

This software and its documents were written by Claude (Anthropic), an AI model, working for and under the direction of Lance Amundsen, the owner and release
authority. Every test in this repository was run by that same author: **the results are author-run, non-independent.** There has been no independent security review and
no independent code review. Claims here are limited to what the tests in this repository show; see the Beta limits and Release Notes for the known gaps.

## Licence

Apache-2.0 (see `LICENSE` and `NOTICE`). The licence grants no trademark rights (section 6); see `TRADEMARK.md`. Contributions are accepted under the same licence with a
sign-off (`CONTRIBUTING.md`). To report a vulnerability, see `SECURITY.md`.
