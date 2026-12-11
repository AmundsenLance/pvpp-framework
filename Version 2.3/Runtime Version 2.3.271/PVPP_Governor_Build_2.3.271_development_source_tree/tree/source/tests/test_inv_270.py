"""Build 2.3.270 C-INV: every file of the accepted Build 269A tree outside source/tests is unchanged (equality, not a subset), and the files added are exactly the
release set named here. Author-run, non-independent."""
import hashlib, json, os, pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
DATA = pathlib.Path(__file__).resolve().parent / "data_270"
# Build 2.3.271 (CR-271-2, approved 8 Dec 2026, section 11): the five non-test files below are changed on purpose and one file is added. The exact new hashes are recorded in
# data_271/modified_271.json (with the Build 270 hashes beside them); a change to any other file, or to any of these to other bytes, still fails.
MOD_271 = json.load(open(pathlib.Path(__file__).resolve().parent / "data_271" / "modified_271.json"))
NEW_270 = {
    "pyproject.toml", "REUSE.toml", "SECURITY.md", "CONTRIBUTING.md", "TRADEMARK.md", "README.md", "LICENSE", "NOTICE",
    "release/requirements-beta.txt", "release/requirements-beta-test.txt", "release/sbom.cdx.json", "release/licence_audit.json", "release/public_manifest.json",
    "release/tools/make_sbom.py", "release/tools/make_requirements.py", "release/tools/make_public_tree.py", "release/tools/scan_public_tree.py", "release/tools/licence_audit.py", "release/tools/check_reuse.py",
    "release/tools/scan_rules.json", "LICENSES/Apache-2.0.txt", "release/tools/verify_public_export.py",
    "release/docs/INTEGRATION_GUIDE.md", "release/docs/OPERATOR_QUICKSTART.md", "release/docs/RELEASE_NOTES_BETA.md", "release/docs/BETA_LIMITS.md",
    "release/container/Dockerfile", "release/container/run_270.sh", "release/container/container_driver.py", "release/container/README.md", "release/container/BUNDLE.sha256",
    "release/container/make_context.sh", "release/container/requirements-test.txt",
    "beta_kit_source/pvpp_beta_kit/__init__.py", "beta_kit_source/pvpp_beta_kit/__main__.py",
}


def _sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()


def _now():
    out = {}
    for p in ROOT.rglob("*"):
        if not p.is_file() or "__pycache__" in p.parts or p.suffix == ".pyc" or ".pytest_cache" in p.parts: continue
        rel = str(p.relative_to(ROOT))
        if rel.startswith("source/tests/"): continue
        out[rel] = p
    return out


def test_inv_every_existing_non_test_file_is_byte_identical_to_build_269a():
    man = json.load(open(DATA / "manifest_269a.json"))["files"]; now = _now()
    changed = sorted(r for r, s in man.items() if r not in now or _sha(now[r]) != s)
    assert changed == sorted(MOD_271["modified"]), changed                       # Build 271: exactly the five approved files ...
    assert all(_sha(now[r]) == MOD_271["modified"][r] for r in changed)          # ... and each one at exactly the recorded bytes
    assert all(man[r] == MOD_271["build_270_sha256"][r] for r in changed)        # the recorded "old" hashes are the Build 269A/270 ones


def test_inv_the_files_added_are_exactly_the_release_set():
    man = json.load(open(DATA / "manifest_269a.json"))["files"]; now = _now()
    added = set(now) - set(man)
    expected = NEW_270 | set(MOD_271["added"])
    assert added == expected, (sorted(added - expected), sorted(expected - added))
    assert all(_sha(now[r]) == MOD_271["added"][r] for r in MOD_271["added"])
