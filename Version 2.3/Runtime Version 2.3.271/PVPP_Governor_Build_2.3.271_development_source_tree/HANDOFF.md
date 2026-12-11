# Governor 1.0 Build 2.3.271: development source tree (handoff)

**Author-run, non-independent.** Productive Value–Productive Power (PV-PP) framework, Governor 1.0 Beta 0.9.0b2 (Build 2.3.271). Written and qualified by Claude for Lance Amundsen. Production NO-GO. Advisory only. Public release on hold. Private; do not publish or share.

## What this is
The complete development source tree that the approved tester package `PVPP_Governor_Beta_0.9.0b2_Tester_Package.zip` (sha256 `72f1e4ba3735809595ea0b0b69be1bdd251946e1c0a1776eec9877db8aa563c8`) was built and qualified from. It is a separate delivery; the tester ZIP is unchanged.

## Identity
| Item | Value |
|---|---|
| Tree | `tree/` (263 files), listed in `TREE_MANIFEST.sha256` |
| Tree identity: sha256 of `TREE_MANIFEST.sha256` | `17b473498f8ac0636505dd933adfaa1b2bab165f85169ad57ecc51c1c0fc0d08` |
| Wheel this tree builds | `pvpp_governor-0.9.0b2-py3-none-any.whl`, sha256 `739400d242d183fb54b75bc777b6c2047e6667a2c428ba5e4b2414ed8d3725a3` |
| Changed frozen file `source/pvpp_runtime/api.py` | `8279d1efbe4724ff8265c900d4e9277662f57e80ab5de74be28057001d5ca18f` |
| `evidence/STAGE3_DIAGNOSTIC_SOURCE_PINS.json` | `9163536e7b27c38c6c5ba9315ac8b6692478ba78e759b11982b0f92de3f87e09` |
The ZIP's own hash is given in the message that delivered it (it cannot sit inside the ZIP).

## What is in it
- `tree/source/`: the Runtime, `tests/` (1,398 collected, including `test_reobs_271.py`, 37 controls) and `conformance/`.
- `tree/gate_source/`, `pack_source/`, `service_source/`, `authority_source/`, `connector_source/`, `beta_kit_source/`: the packaged components.
- `tree/pyproject.toml`, `release/` (requirements pins, SBOM, public manifest, licence audit, container kit sources, release tools, documents): the build files.
- `tree/qualification_metadata/`, `tree/parents/`: qualification metadata and the Build 2.3.255 parent candidate the pinned controls refer to.
- `evidence/`: the pins file `test_process_anchor_256` reads. It must sit **next to** `tree/`, as here.
Not included: the tester package, the qualification scripts and run evidence (they are inside the tester ZIP under `evidence/`), `__pycache__`.

## Rebuild the wheel (expected: the hash above)
```
cp -r tree /tmp/src && rm -rf /tmp/src/parents /tmp/src/qualification_metadata /tmp/src/release/container/ctx
SOURCE_DATE_EPOCH=1796688000 python3 -m pip wheel --no-deps -w /tmp/out /tmp/src
sha256sum /tmp/out/*.whl
```
Reproduced on the author's machine with pip 26.2.1, isolated setuptools 84.2.1, Python 3.13.18. A different setuptools may give different bytes.

## Run the tests (expected: 1397 passed, 1 failed)
```
cd tree/source
PYTHONPATH=.:../pack_source:../gate_source:../service_source:../authority_source:../connector_source:../beta_kit_source python3 -m pytest -q tests
```
Needs Linux, Python 3.12 or 3.13, and the packages in `release/requirements-beta-test.txt`. About 7 minutes. The one expected failure is `tests/conformance/test_process_anchor_256.py::test_caller_output_names_and_verifier` (source differs from the historical Build 259 pin; it fails the same way on unchanged Build 270; accepted by the owner for this build). One earlier full run also failed `tests/test_u0_269.py::…connector_killed_mid_dispatch…`; that is an open, unexplained observation.

## Status
Advisory-beta GO granted by the owner for private testing on the tester ZIP and wheel above. Public release on hold. Production NO-GO.
