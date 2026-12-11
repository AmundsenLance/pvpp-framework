"""Build 2.3.269 C-INV: the exact set of non-test files that differ from the accepted Build 268A tree, and the Frame pin. Equality, not a subset: a file changed
or added without being named here fails. Author-run, non-independent."""
import hashlib, json, os, pathlib, sys

sys.path.insert(0, os.path.dirname(__file__))
import rig_268                                                             # noqa: E402,F401  (puts the pack and the service on the path, so this file runs alone)
ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
DATA = pathlib.Path(__file__).resolve().parent / "data_269"
FRAME_PIN = "89cc2d94a16f322a9e5c9bf0f439eeaafac998d73edc9b65152a7ef3ff604a46"
CHANGED_269 = {
    "pack_source/pvpp_domain_pack/service_factory.py",                      # U0: the Beta provider and the shorten-only issuer window
    "connector_source/pvpp_mcp_connector/governor.py", "connector_source/pvpp_mcp_connector/proxy.py",   # U0: the dispatch ledger
    "connector_source/pvpp_mcp_connector/config.py",                        # U0 dispatch_ledgers; U3 probe principal and log_path
    "connector_source/pvpp_mcp_connector/journal.py", "connector_source/pvpp_mcp_connector/gate.py",     # U3: mirror to the log; GET for probes
    "connector_source/pvpp_mcp_connector/__main__.py",                      # U3: log wiring and the health subcommand
}
NEW_269 = {"pack_source/pvpp_domain_pack/beta_provider.py", "connector_source/pvpp_mcp_connector/ledger.py",
           "connector_source/pvpp_mcp_connector/log.py", "connector_source/pvpp_mcp_connector/health.py"}
MOD_271 = json.load(open(pathlib.Path(__file__).resolve().parent / "data_271" / "modified_271.json"))   # Build 2.3.271 (approved 8 Dec 2026): exact files and bytes, see test_inv_270.py
SCOPE = ("authority_source", "connector_source", "gate_source", "pack_source", "service_source", "source/pvpp_runtime", "source/docs", "source/conformance")


def _sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()


def test_inv_exactly_these_non_test_files_changed_since_build_268a():
    man = json.load(open(DATA / "manifest_268a.json"))["files"]
    changed = {rel for rel, sha in man.items() if not (ROOT / rel).exists() or _sha(ROOT / rel) != sha}
    expected = CHANGED_269 | set(MOD_271["modified"])
    assert changed == expected, (sorted(changed - expected), sorted(expected - changed))
    assert all(_sha(ROOT / r) == MOD_271["modified"][r] for r in MOD_271["modified"])


def test_inv_exactly_these_non_test_files_were_added_since_build_268a():
    man = json.load(open(DATA / "manifest_268a.json"))["files"]
    now = {str(p.relative_to(ROOT)) for sub in SCOPE for p in (ROOT / sub).rglob("*") if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"}
    expected = NEW_269 | {a for a in MOD_271["added"] if a.startswith(SCOPE)}
    assert now - set(man) == expected, sorted((now - set(man)) ^ expected)


def test_inv_the_gate_the_service_the_core_the_authority_source_and_the_adapter_are_untouched():
    man = json.load(open(DATA / "manifest_268a.json"))["files"]
    for rel, sha in man.items():
        if rel.startswith(("gate_source/", "service_source/", "authority_source/", "source/pvpp_runtime/")):
            assert _sha(ROOT / rel) == (MOD_271["modified"].get(rel) or sha), rel      # Build 271: only the approved files, only at the recorded bytes


def test_inv_the_frame_pin_is_unchanged():
    from pvpp_domain_pack.pack import ReferencePack
    assert ReferencePack("fin").frame_sha256 == FRAME_PIN
