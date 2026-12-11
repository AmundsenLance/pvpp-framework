# Governor 1.0 Beta (0.9.0b2), Build 2.3.271

The Governor is the runtime layer of the Productive Value–Productive Power (PV-PP) framework that sits between an AI agent and the tools it calls. In this Beta it
runs in **advisory mode only**: for each tool call it assesses the call against a unit's state and attaches advice to the result. **It never blocks, delays or changes a
call.** It is **not a safety system and not an enforcement system**: do not rely on it to prevent any action. **It is not for production use** (production: NO-GO).

## Status at a glance

| | |
|---|---|
| Version | Governor 1.0 Beta `0.9.0b2`, runtime build 2.3.271, Gate API schema v0.4.2 |
| Mode | Advisory only. Enforcing mode does not exist in this build and is refused at start, in configuration and at run time. |
| Review | **Author-run, non-independent.** The code, the tests and the documents were written and run by one author, an AI model (Claude, Anthropic), for the owner. There has been no independent code review and no independent security review. |
| Full-suite result (author's development tree) | **1,397 passed, 1 failed.** The one failure is an accepted exception, not a pass: a historical control that compares the source with a Build 2.3.259 pin. It fails the same way on the unchanged previous build. See `release/docs/QUALIFICATION_STATUS.md`. |
| Unresolved observation | One intermittent failure of one test was seen once, in one run under heavy machine load. It is unexplained and still open. |
| This repository's own tests | On a clean install with every pin, the public suite gives **1,363 passed, 11 skipped, 2 failed, 0 collection errors** (11 December 2026). The two failures are tests of the pre-publication state of `SECURITY.md`, not of the runtime; see "Run the tests". |
| Owner-run verification | One Docker run on an Apple-silicon Mac (Linux aarch64 container, CPython 3.12.16). It is evidence for that container only. **macOS native operation has not been run and is not qualified.** |

## Supported configurations

| Configuration | Status |
|---|---|
| Linux x86_64, CPython 3.13 and 3.12, run directly | Author-run: the installed-wheel quickstart and the eight scenario checks pass. |
| Linux aarch64 in a container, CPython 3.12 | Owner-run, once. Not run by the author. |
| macOS (native) | **Not run, not supported.** The pins resolve for macOS arm64; that is all that was checked. |
| Windows | Not supported: the Gate needs Unix-socket peer credentials (Linux). |
| CPython older than 3.12 | Not supported (`requires-python >= 3.12`). CPython 3.14 and later: untested. |
| The container kit in `release/container/` | Not run by anyone. |

## Install and try it

You need Linux, CPython 3.12 or 3.13 and network access to the Python package index. No wheel is published in this repository: you build it from this tree.

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install --require-hashes --only-binary=:all: -r release/requirements-beta.txt
pip wheel --no-deps -w dist .
```

Building needs `setuptools>=77`, which pip fetches into an isolated build environment; that one build dependency is **not** hash-pinned. Then follow
`release/docs/OPERATOR_QUICKSTART.md`, which expects `requirements-beta.txt` and the wheel in one directory:

```bash
mkdir -p ../quickstart && cp release/requirements-beta.txt dist/pvpp_governor-0.9.0b2-py3-none-any.whl ../quickstart/ && cd ../quickstart
```

**About the wheel's hash.** The wheel the author qualified has sha256 `739400d242d183fb54b75bc777b6c2047e6667a2c428ba5e4b2414ed8d3725a3`. A wheel built from this
repository will not have that hash: Git does not keep the owner-only file modes (0600) of seven data files, and this README is the wheel's long description. The
executable files in the wheel are the same bytes. `release/docs/QUALIFICATION_STATUS.md` shows the comparison.

## Run the tests

From the directory that holds this `README.md`, in the same virtual environment, on Linux (the Gate needs Unix-socket peer credentials; nothing here has run the tests anywhere else):

```bash
pip install --require-hashes --only-binary=:all: \
    -r release/requirements-beta.txt -r release/requirements-beta-test.txt -r release/requirements-beta-test-mcp.txt
python -m pytest source/tests
```

All three files are hash-pinned (33 packages in all). The third, `release/requirements-beta-test-mcp.txt`, is test-only: the official MCP Python SDK (`mcp`), AnyIO and what they need, used by seven
test modules. The wheel does not depend on it. The run takes about six minutes on a two-core machine.

**Result recorded on 11 December 2026** (CPython 3.13.18, Linux x86_64, exactly the pins above): **1,363 passed, 11 skipped, 2 failed, 0 collection errors.**

- **11 skipped:** ten need files this public tree does not carry (owner records, the conformance register, build-inventory data); one (`test_e2e_225.py`) skips because `setuptools`, a build dependency that is not hash-pinned,
  is not installed in the test environment. They are reported as skipped, never as passed.
- **2 failed, expected:** `test_release_270.py::test_r1_security_md_says_how_to_report_…` requires `SECURITY.md` to still carry its placeholder contact line, and
  `test_release_270.py::test_r2_the_strict_public_check_fails_while_the_security_contact_is_a_placeholder` requires the strict publication scan to fail on that placeholder. Both were written for the
  state before `SECURITY.md` named a private contact; the owner has now supplied it, so both fail, and the strict scan itself passes with no findings. They are left unchanged and not skipped; a decision to
  update them is the owner's. They say nothing about the runtime.
- These are not the author's full-suite results (section "Status at a glance"), and a passing public suite would not be a production qualification.

The full account, including the earlier runs that showed the missing pins and the missing data file, is in `release/docs/QUALIFICATION_STATUS.md`, section 7.

## What is in this repository

| Part | What it is |
|---|---|
| `gate_source/`, `service_source/` | The Gate (the decision and permit cycle) and the service that hosts it over a Unix socket (Linux). |
| `pack_source/`, `authority_source/` | The reference domain pack and the reference issuer. **Reference test values only**: they stand for a real pack and issuer; they are not one. |
| `connector_source/` | The MCP connector: a stdio proxy that sits in front of an MCP tool server and attaches the Governor's advice to each result. Fails open. |
| `source/` | The decision engine (`pvpp_runtime`), its tests and the API reference. |
| `beta_kit_source/` | `pvpp_beta_kit`, a one-unit demonstration set-up used by the quickstart. |
| `release/` | Pinned requirements (runtime, test, and test-only MCP set), the SBOMs and licence audits, the release tools, and the Integration Guide, Operator quickstart, Release notes, Beta limits and Qualification status. |

Start with `release/docs/BETA_LIMITS.md` (one page: what this Beta does not do), then `release/docs/QUALIFICATION_STATUS.md`.

## Known limitations (short list; the full list is `release/docs/BETA_LIMITS.md`)

- It never blocks. An agent that ignores the advice or calls a tool directly is not stopped, and advice can be imitated by a tool.
- The reference pack, issuer and provider are fixtures; the provider's key is public in the source. There are no real keys, no key service and no proxy.
- One process holds all four roles; there is no separation of duties. A unit that goes unreconciled for six cycles answers `UNRESOLVED`, and only one narrow recovery exists.
- No load test, no independent review, one container run on one platform.

## Provenance

This software and its documents were written by Claude (Anthropic), an AI model, working for and under the direction of Lance Amundsen, the owner and release
authority. Every test in this repository was run by that same author: the results are author-run and non-independent. Claims here are limited to what the tests and the
recorded runs show.

## Licence, dependencies and security

Apache-2.0 (`LICENSE`, `NOTICE`); every file is covered by `REUSE.toml`. The licence grants no trademark rights (section 6); see `TRADEMARK.md`. This repository does not
contain or redistribute its dependencies; they are installed from the package index and are listed with their licences in `release/sbom.cdx.json` (the nine runtime packages) and `release/sbom-test.cdx.json` (the 24 test-only packages); all are permissive (a policy check,
not legal advice). Contributions: `CONTRIBUTING.md` (sign-off required). To report a vulnerability **privately**, use the contact in `SECURITY.md`; do not open a public issue.
