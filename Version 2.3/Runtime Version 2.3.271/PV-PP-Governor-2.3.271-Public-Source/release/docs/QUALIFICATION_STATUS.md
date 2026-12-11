# Qualification status: Governor 1.0 Beta (0.9.0b2), Build 2.3.271

**Advisory mode only. Not a safety system. Not for production (production: NO-GO).** **Author-run, non-independent.** This page separates what the author ran, what the owner
ran, what nobody has run, and what is still open. It is a Beta of the Governor, the runtime layer of the Productive Value–Productive Power (PV-PP) framework, and it claims no
more than the runs below show. It makes no claim about the framework's mathematics beyond what the framework's own scalar proof supports; this page is about the software only.

## 1. Author-run qualification (Claude, for the owner; completed 8 December 2026)

Run directly on Linux x86_64, CPython 3.13 and 3.12, against the installed wheel `pvpp_governor-0.9.0b2-py3-none-any.whl` (sha256 `739400d242d183fb54b75bc777b6c2047e6667a2c428ba5e4b2414ed8d3725a3`).
The author's evidence (scripts, outputs, checksums) is in a private tester package that is **not** in this repository.

| Check | Result |
|---|---|
| Full suite on the author's development tree (1,398 tests collected) | **1,397 passed, 1 failed** (see section 4). Repeated on an extracted copy of the development tree: the same. |
| Installed-wheel quickstart and the eight scenario checks (M1 to M8, including recovery), both interpreters | Passed |
| Governed-call series, restart and stamp checks, refusal probes, recovery arms (confirm-only re-observation), freshness-agreement sweep (64 cases, 192 comparisons, no disagreement), `--describe` agreement | Passed |
| New controls for this build (37 tests), mutation check (14 mutants) | All mutants caught, after two controls were added following two first-run survivors |
| Wheel compared with the previous build's wheel | 76 files unchanged; 5 frozen files, 2 demonstration-kit files and one new schema changed or added; 0 undeclared |
| Reproducible build | Three builds of the same tree gave the same wheel, **on the recorded tool versions only** (pip 26.2.1, isolated setuptools 84.2.1, CPython 3.13.18, `SOURCE_DATE_EPOCH=1796688000`) |

First failures stay on record: one first run of the documents check failed mechanically and one harness raised an error before it was fixed; both are in the private evidence.
Linux x86_64 only. **Author-run means one author ran every test he wrote; it is not independent verification.**

## 2. Owner-run verification (Lance Amundsen, 8 December 2026)

One Docker session on an Apple-silicon Mac, using the same tester package, on a **Linux aarch64** container (a Docker `linuxkit` kernel, Debian 13 image `python:3.12-slim`, CPython 3.12.16).
The record shows the installed wheel's hash equal to the qualified wheel's, the quickstart steps, and markers M1 to M8 passing, with the recovery scenario (M8) clearing the lock and keeping history without a manual state edit.

Limits of this evidence: one run, one platform, one interpreter. It does **not** qualify macOS native operation (a Docker run on a Mac is a Linux run). The record does not include a transcript of the package
checksum check. The run did not use the container kit in `release/container/`.

## 3. Independent review

**None.** No independent code review and no independent security review of this build has been done. The absence of a report is not evidence of the absence of flaws.

## 4. Accepted qualification exception (single, owner-accepted for this build)

`tests/conformance/test_process_anchor_256.py::test_caller_output_names_and_verifier` fails. It compares the current source with a diagnostic pin taken at Build 2.3.259, and the source differs from that pin. It fails the same way (the same "source differs from the pin" message) on the unchanged previous build, Build 2.3.270, when run in the same layout. The owner accepted this one exception for Build 2.3.271
on 8 December 2026; the acceptance covers only this control. **The full suite is therefore 1,397 passed and 1 failed. It is not "all tests pass".** This control is in the author's tree, not in this public tree.

## 5. Unresolved observation

In one full-suite run, made while other heavy jobs were running on the same machine, `tests/test_u0_269.py::…connector_killed_mid_dispatch…` also failed (a ledger showed `['OPEN']` where
`['OPEN','DISPATCHED']` was expected). The test file is byte-identical to the previous build's. It then passed 5 of 5 times alone, 8 of 8 times on each of the previous and this build under synthetic load, and in
every later full run. **The cause is not confirmed** (one hypothesis, that the kill races the Gate's write, is untested). It remains open.

## 6. Configurations not run (untested)

macOS native; Windows (unsupported: Linux peer credentials); Linux aarch64 on CPython 3.13; x86_64 inside a container; the container kit in `release/container/` (its own README predates the owner's Docker run and
still says it has not been run, which remains true); CPython older than 3.12 or newer than 3.13; any load or flooding test; any real key, key service or proxy; enforcing mode (does not exist).

## 7. This public tree

This tree is a published subset of the author's development tree (220 files plus the checksum list `PUBLIC_FILES.sha256`). It leaves out the author's owner records, the conformance register and build-inventory data, historical candidate archives, and the
qualification evidence. No executable file was changed in preparing it; four documents were updated (README, Release notes, Beta limits, Contributing) and this page was added.

**Tests in this public tree** (CPython 3.13.18, Linux x86_64, pinned packages from `release/requirements-beta.txt` and `release/requirements-beta-test.txt`, run on 11 December 2026):

| Run | Result |
|---|---|
| As published, with only the pinned packages | 1,278 passed, 11 skipped, **7 test modules not loaded** (collection errors: they import `anyio` and the MCP Python SDK `mcp`, which are not pinned here) |
| As published, with the MCP SDK added (`mcp 2.3.0`, `anyio 4.16.0`, unpinned) | **Still 2 modules fail to load** (`test_mcp_268.py` reads `tests/data_271/modified_271.json`, which the export rules leave out, and `test_u0_269.py` imports it) |
| With the MCP SDK added **and** that one 1.5 KB data file added to the tree (an amendment of the export rules that the owner has not yet approved) | 1,365 passed, 11 skipped, 0 failed (a single run; not a repeat of the open observation in section 5) |

The skipped tests need owner records that are not published; they are reported as skipped, never as passed. **Until the export rules are amended or the data file is supplied, a clean checkout cannot run the whole public suite.**

**Clean-environment install and quickstart (11 December 2026).** In a new virtual environment on CPython 3.13.18 and, separately, on CPython 3.12.3 (Linux x86_64), the pins installed with `--require-hashes --only-binary=:all:`,
the wheel was built from this tree as the README says, and the seven quickstart steps of `OPERATOR_QUICKSTART.md` were run as written, in order: exit status 0, health `ok`, one advised call with `"state": "SELECTED"`, the Gate stopped cleanly.
Nothing in those runs used a file that is not in this tree.

**Wheel built from this tree.** `pip wheel --no-deps` on this tree with `SOURCE_DATE_EPOCH=1796688000`, CPython 3.13.18, pip 26.2.1 and isolated setuptools 84.2.1 gives sha256 `f8f3531962febabd1b5c3f83cd7c2e84305703f2987f33737dc03d43c377891d`, not the qualified `739400d2…`.
Compared member by member (91 members): every package, data and licence file has identical content; the differences are (1) the package long description in `METADATA` (it is this tree's `README.md`, which was rewritten) and its hash line in `RECORD`, and
(2) the file permission bits of seven files (the author's tree keeps them at 0600; an export and Git keep 0644). Restoring those seven modes alone, on the unmodified export, reproduces `739400d2…` exactly. These are documentation and packaging
differences, not executable differences, but the two wheels are different artifacts and are not declared equivalent. The same tree built on CPython 3.12.3 (pip 24.0 in a fresh environment) gives `718052a5d77e04269b5a72cd8f7ed222dd3d936b238862b8291dfc0f79d8541d`:
the same 91 members with the same content, but different compressed bytes. A wheel's hash therefore depends on the Python and compression library that build it; only the qualified wheel's bytes are the bytes that were tested.
