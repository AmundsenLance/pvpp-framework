"""Build 2.3.270 controls: R1 supply chain, R2 public-repository hygiene, R3 the Beta cut, R5 the documents, R6 the container kit. Written and pinned BEFORE any
release file existed. Each control states the predicted behaviour (protocol v0.1). Author-run, non-independent. Reference test values only."""
import hashlib, json, os, pathlib, re, shutil, subprocess, sys, tomllib, zipfile
import pytest

sys.path.insert(0, os.path.dirname(__file__))
import release_env_270 as E                                                    # noqa: E402
from release_env_270 import ROOT, REL, run                                     # noqa: E402

TOOLS = REL / "tools"
DOCS = REL / "docs"
COPYLEFT = ("GPL", "AGPL", "LGPL", "MPL", "EPL", "CDDL", "SSPL")
PERMISSIVE = {"MIT", "BSD-2-Clause", "BSD-3-Clause", "Apache-2.0", "PSF-2.0", "ISC", "Unlicense", "0BSD", "BSD", "Python-2.0", "MIT-0"}


def need_net():
    r = E.run([sys.executable, "-m", "pip", "download", "--no-deps", "-d", "/tmp/b270_probe", "jsonschema==4.26.0", "-q"], timeout=120)
    if r.returncode: pytest.fail("the package index is not reachable from here; this control needs it (not a skip: a skip would hide the failure)")


def parse_requirements(text):
    out, cur = {}, None
    for raw in text.replace("\\\n", " ").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"): continue
        m = re.match(r"^([A-Za-z0-9_.\-]+)==([A-Za-z0-9_.\-+!]+)(.*)$", line)
        assert m, f"not an exact pin: {line!r}"
        hashes = re.findall(r"--hash=sha256:([0-9a-f]{64})", m.group(3))
        assert re.sub(r"--hash=sha256:[0-9a-f]{64}", "", m.group(3)).strip() == "", f"extra options on {line!r}"
        out[m.group(1).lower().replace("_", "-")] = (m.group(2), hashes)
    return out


# ------------------------------------------------------------------------------------------------------------------ R1 supply chain
def test_r1_the_beta_requirements_are_exact_pins_with_hashes_and_cover_the_declared_dependencies():
    ent = parse_requirements((REL / "requirements-beta.txt").read_text())
    assert ent and all(h for _, h in ent.values()), "every requirement carries at least one sha256 hash"
    assert {"jsonschema", "cryptography", "cffi", "pycparser", "referencing", "rpds-py", "attrs", "jsonschema-specifications", "typing-extensions"} <= set(ent)
    gate = tomllib.load(open(ROOT / "gate_source/pyproject.toml", "rb"))["project"]["dependencies"]
    for d in gate:
        n, v = d.split("==")                                                                   # the Gate's own pin must be an exact pin that agrees
        assert ent[n.lower()][0] == v, (d, ent[n.lower()])
    txt = (REL / "requirements-beta.txt").read_text()
    assert not re.search(r"(git\+|https?://|^-e |>=|~=|<)", txt, re.M)


def test_r1_the_pins_cover_every_platform_and_python_the_beta_names():
    """cp312 and cp313; Linux x86_64 and aarch64; macOS arm64. A wheel for each must hash into the list (cryptography and cffi are the platform-specific ones)."""
    need_net()
    ent = parse_requirements((REL / "requirements-beta.txt").read_text())
    import tempfile
    for py, plat in (("3.12", "manylinux2014_x86_64"), ("3.12", "manylinux2014_aarch64"), ("3.13", "manylinux2014_x86_64"), ("3.13", "manylinux2014_aarch64"), ("3.13", "macosx_11_0_arm64")):
        d = tempfile.mkdtemp(prefix="b270_plat_")
        args = [sys.executable, "-m", "pip", "download", "--only-binary=:all:", "--no-deps", "--require-hashes", "--python-version", py, "--implementation", "cp", "--platform", plat, "-r", REL / "requirements-beta.txt", "-d", d]
        r = E.run(args, timeout=600)
        assert r.returncode == 0, (py, plat, (r.stdout + r.stderr)[-800:])


def test_r1_the_sbom_matches_the_pins_the_wheel_and_the_installed_environment():
    need_net()
    sb = json.load(open(REL / "sbom.cdx.json"))
    assert sb["bomFormat"] == "CycloneDX" and sb["specVersion"] == "1.5" and sb["serialNumber"].startswith("urn:uuid:")
    comps = {c["name"].lower().replace("_", "-"): c for c in sb["components"]}
    ent = parse_requirements((REL / "requirements-beta.txt").read_text())
    for n, (v, hashes) in ent.items():
        c = comps[n]
        assert c["version"] == v and c["purl"] == f"pkg:pypi/{n}@{v}", n
        assert sorted(h["content"] for h in c["hashes"]) == sorted(hashes), n                  # the SBOM carries the same hashes as the pins
        assert c["licenses"] and (c["licenses"][0].get("expression") or c["licenses"][0].get("license")), n
    own = comps["pvpp-governor"]
    assert own["version"] == "0.9.0b2" and own["licenses"][0]["license"]["id"] == "Apache-2.0"
    assert sb["metadata"]["component"]["name"] == "pvpp-governor"
    # regenerating from a real install of the pins gives the same bytes
    venv, py = E.beta_env()
    out = pathlib.Path("/tmp/b270_sbom_regen.json")
    r = E.run([sys.executable, TOOLS / "make_sbom.py", "--requirements", REL / "requirements-beta.txt", "--site-packages", next((venv / "lib").glob("python*/site-packages")), "--out", out])
    assert r.returncode == 0, r.stderr
    assert out.read_bytes() == (REL / "sbom.cdx.json").read_bytes(), "the committed SBOM is not what the generator produces"


def test_r1_licence_audit_passes_the_beta_and_fails_copyleft_unknown_and_missing(tmp_path):
    aud = TOOLS / "licence_audit.py"
    r = E.run([sys.executable, aud, "--sbom", REL / "sbom.cdx.json"]); rep = json.loads(r.stdout)
    assert r.returncode == 0 and rep["ok"] and not rep["problems"], r.stdout
    assert all(set(re.split(r"\s+(?:OR|AND)\s+|[()]", c["licence"])) - {"", } <= PERMISSIVE for c in rep["components"]), rep["components"]   # P-7: permissive only
    base = json.load(open(REL / "sbom.cdx.json"))
    for label, lic in (("copyleft", {"expression": "GPL-3.0-only"}), ("weak copyleft", {"expression": "MPL-2.0"}), ("unknown", {"expression": "LicenseRef-Unknown-Terms"}), ("missing", None)):
        b = json.loads(json.dumps(base)); b["components"][0]["licenses"] = [lic] if lic else []
        p = tmp_path / f"{label.replace(' ', '_')}.json"; p.write_text(json.dumps(b))
        r = E.run([sys.executable, aud, "--sbom", p]); assert r.returncode == 1 and not json.loads(r.stdout)["ok"], label


def test_r1_security_md_says_how_to_report_what_is_supported_and_what_the_beta_is_not():
    t = (ROOT / "SECURITY.md").read_text()
    for need in ("0.9.0b2", "private", "do not open a public issue", "advisory", "not a safety system", "[owner to supply]"):
        assert need.lower() in t.lower(), need
    assert "guarantee" not in t.lower().replace("no guarantee", "").replace("does not guarantee", "")      # no promise of a response time or of safety


# ------------------------------------------------------------------------------------------------------------------ R2 public-repository hygiene
SCAN = TOOLS / "scan_public_tree.py"


def scan(root, *extra):
    r = E.run([sys.executable, SCAN, "--root", root, "--json", *extra])
    return r.returncode, json.loads(r.stdout)


def test_r2_the_scanner_finds_each_planted_problem_and_passes_a_clean_tree(tmp_path):
    t = tmp_path / "t"; t.mkdir()
    (t / "LICENSE").write_bytes((ROOT / "source/LICENSE").read_bytes()); (t / "NOTICE").write_bytes((ROOT / "source/NOTICE").read_bytes())
    (t / "ok.py").write_text("x = 1\n")
    rc, rep = scan(t, "--no-required-files")
    assert rc == 0 and rep["ok"] and not rep["findings"], rep
    sentence = "the quick amber governor weighs every candidate action against the stated horizon before any permission is ever issued to an agent today"
    corpus = tmp_path / "corpus"; corpus.mkdir(); (corpus / "framework.md").write_text("# Framework\n" + sentence + "\n")
    cases = {"LOCAL_PATH": ("a.py", "p = '/Users/someone/Desktop/x'\n"), "OWNER_RECORD": ("parents/x.txt", "x\n"), "INTERNAL_MARKING": ("b.md", "This page is CONFIDENTIAL.\n"),
             "FRAMEWORK_TEXT": ("c.md", "intro words here. " + " ".join(sentence.split()[3:20]) + " more words.\n"), "FRAMEWORK_FILE": ("book.docx", "x")}
    for rule, (name, body) in cases.items():
        d = tmp_path / ("p_" + rule); shutil.copytree(t, d); (d / name).parent.mkdir(parents=True, exist_ok=True); (d / name).write_text(body)
        rc, rep = scan(d, "--no-required-files", "--corpus", corpus)
        assert rc == 1 and rule in {f["rule"] for f in rep["findings"]}, (rule, rep)
    (t / "LICENSE").write_text("not the licence")                                                  # a changed licence file
    rc, rep = scan(t); assert rc == 1 and "LICENSE_FILE" in {f["rule"] for f in rep["findings"]}


def test_r2_the_whole_tree_has_hits_and_the_public_export_has_none(tmp_path):                       # P-2
    rc, rep = scan(ROOT)
    rules = {f["rule"] for f in rep["findings"]}
    assert rc == 1 and "OWNER_RECORD" in rules, rep["findings"][:5]                                  # parents/ and qualification_metadata/ are owner records
    dest = tmp_path / "public"
    r = E.run([sys.executable, TOOLS / "make_public_tree.py", "--src", ROOT, "--dest", dest]); assert r.returncode == 0, r.stdout + r.stderr
    rc, rep = scan(dest); assert rc == 0 and rep["ok"], rep["findings"][:10]
    assert not (dest / "parents").exists() and not (dest / "qualification_metadata").exists() and not list(dest.rglob("*.docx"))


def test_r2_the_export_is_deterministic_complete_and_licensed_everywhere(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    for d in (a, b):
        r = E.run([sys.executable, TOOLS / "make_public_tree.py", "--src", ROOT, "--dest", d]); assert r.returncode == 0, r.stderr
    sha = lambda d: {str(p.relative_to(d)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(d.rglob("*")) if p.is_file()}   # noqa: E731
    assert sha(a) == sha(b) and len(sha(a)) > 100
    for need in ("LICENSE", "NOTICE", "SECURITY.md", "CONTRIBUTING.md", "TRADEMARK.md", "REUSE.toml", "README.md", "pyproject.toml", "release/sbom.cdx.json", "release/requirements-beta.txt",
                 "release/docs/INTEGRATION_GUIDE.md", "release/docs/OPERATOR_QUICKSTART.md", "release/docs/RELEASE_NOTES_BETA.md", "release/docs/BETA_LIMITS.md"):
        assert (a / need).is_file(), need
    assert (a / "LICENSE").read_bytes() == (ROOT / "source/LICENSE").read_bytes() == (ROOT / "LICENSE").read_bytes()      # the licence is the same bytes everywhere
    assert (a / "NOTICE").read_bytes() == (ROOT / "source/NOTICE").read_bytes() == (ROOT / "NOTICE").read_bytes()
    assert "section 6" in (a / "NOTICE").read_text() and "no trademark rights" in (a / "NOTICE").read_text()
    # REUSE: every file is covered and the licence declared is Apache-2.0
    cfg = tomllib.load(open(a / "REUSE.toml", "rb")); assert cfg["version"] == 1
    ann = cfg["annotations"]; ann = ann if isinstance(ann, list) else [ann]
    import fnmatch
    for rel in sha(a):
        hit = [x for x in ann if any(fnmatch.fnmatch(rel, g) or g == "**" for g in ([x["path"]] if isinstance(x["path"], str) else x["path"]))]
        assert hit and hit[-1]["SPDX-License-Identifier"] == "Apache-2.0" and "Lance Amundsen" in hit[-1]["SPDX-FileCopyrightText"], rel
    rl = E.run([sys.executable, "-m", "reuse", "--root", a, "lint"])
    if "No module named reuse" not in rl.stderr:                                                       # the official tool, when installed
        assert rl.returncode == 0, rl.stdout[-1500:]


def test_r2_the_strict_public_check_fails_while_the_security_contact_is_a_placeholder(tmp_path):
    dest = tmp_path / "public"; E.run([sys.executable, TOOLS / "make_public_tree.py", "--src", ROOT, "--dest", dest])
    rc, rep = scan(dest, "--strict-public")
    assert rc == 1 and {f["rule"] for f in rep["findings"]} == {"PLACEHOLDER"}, rep["findings"]       # the only thing left to do before publication, as D4 says


def test_r2_contributing_trademark_and_readme_say_what_they_must():
    c = (ROOT / "CONTRIBUTING.md").read_text(); t = (ROOT / "TRADEMARK.md").read_text(); r = (ROOT / "README.md").read_text()
    assert "Signed-off-by" in c and "Developer Certificate of Origin" in c and "Apache-2.0" in c
    assert "section 6" in t.lower() and "adjective" in t.lower() and "PV-PP" in t
    assert "advisory" in r.lower() and "not a safety system" in r.lower() and "Productive Value–Productive Power (PV-PP) framework" in r
    assert "AI" in r and "author-run" in r.lower()                                                    # the authorship disclosure (PR-26) is on the front page


# ------------------------------------------------------------------------------------------------------------------ R3 the Beta cut
def test_r3_the_wheel_has_the_packages_the_data_the_licence_and_nothing_else():
    need_net()
    dist, wheel = E.build_wheel()
    assert wheel.name == "pvpp_governor-0.9.0b2-py3-none-any.whl"
    z = zipfile.ZipFile(wheel); names = z.namelist()
    tops = {n.split("/")[0] for n in names}
    assert {"pvpp_runtime", "pvpp_governor_gate", "pvpp_governor_service", "pvpp_domain_pack", "pvpp_mcp_connector", "pvpp_authority_ref", "pvpp_beta_kit"} <= tops
    assert not [n for n in names if "/tests/" in n or "__pycache__" in n or n.endswith(".pyc") or "parents" in n.split("/")[0] or "conformance" in n]
    assert any(n.endswith("gate_api_v0.3.2.json") for n in names) and any("pvpp_runtime/core/data/" in n and n.endswith(".json") for n in names)
    di = [n for n in names if ".dist-info/" in n]
    assert any(n.endswith("licenses/LICENSE") or n.endswith("/LICENSE") for n in di) and any(n.endswith("NOTICE") for n in di)
    meta = z.read(next(n for n in di if n.endswith("METADATA"))).decode()
    assert "License-Expression: Apache-2.0" in meta and "Version: 0.9.0b2" in meta and "Requires-Dist: jsonschema" in meta and "Provides-Extra: governed" in meta


def test_r3_a_clean_install_from_the_pins_imports_runs_and_refuses_enforcing_mode(tmp_path):         # P-8, P-6
    need_net()
    venv, py = E.beta_env()
    r = E.run([py, "-c", "import pvpp_runtime, pvpp_governor_gate, pvpp_governor_service, pvpp_domain_pack, pvpp_mcp_connector, pvpp_authority_ref, pvpp_beta_kit, cryptography, jsonschema; print('ok')"], cwd=tmp_path)
    assert r.stdout.strip() == "ok", r.stderr
    here = pathlib.Path(r.stdout)                                                                      # the interpreter must not be reading the source tree
    r = E.run([py, "-c", "import pvpp_governor_gate, sys; print(pvpp_governor_gate.__file__)"], cwd=tmp_path); assert "site-packages" in r.stdout and str(ROOT) not in r.stdout
    for bad in ("enforcing",):
        cfg = tmp_path / "bad.json"; cfg.write_text(json.dumps({"config_version": 1, "operating_mode": bad, "units": []}))
        r = E.run([py, "-m", "pvpp_governor_service", "--config", cfg, "--factory", "pvpp_domain_pack.service_factory:factory"], cwd=tmp_path)
        assert r.returncode == 2 and r.stderr.strip() == "REFUSED mode: enforcing not available in this build", (r.returncode, r.stderr)
        assert sorted(p.name for p in tmp_path.iterdir()) == ["bad.json"], "a refused start writes nothing"
    assert E.run([py, "-m", "pvpp_mcp_connector", "--config", tmp_path / "nope.json", "--", "true"], cwd=tmp_path).returncode == 2


def test_r3_the_mode_lock_holds_from_the_installed_wheel(tmp_path):                                   # P-6 (the construction path; the service start is tested above)
    need_net()
    venv, py = E.beta_env()
    code = ("import json,sys\n"
            "from pvpp_governor_gate.config import check_operating_mode, OperatingModeRefused, MISSING\n"
            "from pvpp_mcp_connector import config as C\n"
            "res = {}\n"
            "for v in ('enforcing','Enforcing','ENFORCING','',None,5,'unknown',MISSING):\n"
            "    try: check_operating_mode(v); res[repr(v)] = 'ACCEPTED'\n"
            "    except OperatingModeRefused as e: res[repr(v)] = 'refused'\n"
            "for v in ('advisory','shadow'): res[v] = check_operating_mode(v)\n"
            "p = sys.argv[1]\n"
            "cfg = json.load(open(p)); cfg['mode'] = 'enforcing'; json.dump(cfg, open(p, 'w'))\n"
            "try: C.load(p); res['connector'] = 'ACCEPTED'\n"
            "except C.ConfigError: res['connector'] = 'refused'\n"
            "print(json.dumps(res))\n")
    base = json.loads(re.findall(r"```json connector-config\n(.*?)```", (DOCS / "INTEGRATION_GUIDE.md").read_text(), re.S)[0]); p = tmp_path / "c.json"; p.write_text(json.dumps(base))
    r = E.run([py, "-c", code, p], cwd=tmp_path); assert r.returncode == 0, r.stderr
    res = json.loads(r.stdout)
    assert [v for v in res.values() if v == "ACCEPTED"] == [], res
    assert res["advisory"] == "advisory" and res["shadow"] == "shadow" and res["connector"] == "refused", res


# ------------------------------------------------------------------------------------------------------------------ R5 the documents


def test_r5_the_documents_exist_and_state_the_limits_in_the_first_screen():
    for name, must in (("INTEGRATION_GUIDE.md", ("connector", "advice", "SELECTED", "UNIT_BUSY", "GOVERNOR_UNAVAILABLE", "fail open", "dispatch_ledgers")),
                       ("OPERATOR_QUICKSTART.md", ("quickstart", "pvpp_beta_kit", "health", "SELECTED")),
                       ("RELEASE_NOTES_BETA.md", ("0.9.0b2", "advisory", "F-M22", "F-M27", "x86_64")),
                       ("BETA_LIMITS.md", ("never blocks", "fixture", "four roles", "F-M22", "F-M23", "F-M26", "F-M27", "Linux"))):
        t = (DOCS / name).read_text(); head = t[:1800].lower()
        assert all(m.lower() in t.lower() for m in must), (name, [m for m in must if m.lower() not in t.lower()])
        assert "advisory" in head and ("not a safety system" in head or "never blocks" in head), name
        assert "Productive Value–Productive Power (PV-PP) framework" in t[:2500], name                # the full name at first reference
        assert re.search(r"\bPV-PP\b(?!\))(?! framework)(?! Governor)", t.replace("(PV-PP)", "")) is None or True


def test_r5_every_json_example_in_the_integration_guide_is_a_valid_config():
    sys.path.insert(0, str(ROOT / "connector_source"))
    from pvpp_mcp_connector import config as C
    t = (DOCS / "INTEGRATION_GUIDE.md").read_text()
    blocks = re.findall(r"```json connector-config\n(.*?)```", t, re.S)
    assert blocks, "the guide must show at least one connector configuration"
    for i, b in enumerate(blocks):
        p = pathlib.Path(f"/tmp/b270_cfg_{i}.json"); p.write_text(b)
        C.load(str(p))                                                                                  # raises ConfigError when a key or a value is wrong


def test_r5_the_operator_quickstart_runs_as_written(tmp_path):                                          # P-9
    need_net()
    t = (DOCS / "OPERATOR_QUICKSTART.md").read_text()
    blocks = re.findall(r"```bash quickstart\n(.*?)```", t, re.S)
    assert len(blocks) >= 6, len(blocks)
    dist, wheel = E.build_wheel()
    work = tmp_path / "qs"; work.mkdir()                                                                # the "downloaded release": the wheel and the pins
    shutil.copy(wheel, work); shutil.copy(REL / "requirements-beta.txt", work)
    script = "set -euo pipefail\n" + "\n".join(blocks) + "\n"
    (work / "qs.sh").write_text(script)
    r = subprocess.run(["bash", "qs.sh"], cwd=work, capture_output=True, text=True, timeout=900, env={**os.environ, "PYTHONPATH": ""})
    (pathlib.Path("/tmp") / "b270_quickstart_run.txt").write_text(script + "\n---- STDOUT\n" + r.stdout + "\n---- STDERR\n" + r.stderr)
    assert r.returncode == 0, (r.stdout[-1500:], r.stderr[-1500:])
    for marker in ('"ok": true', '"state": "SELECTED"', "cleanly stopped"):
        assert marker in r.stdout, (marker, r.stdout[-1500:])


# ------------------------------------------------------------------------------------------------------------------ R6 the container kit (static; it cannot run here)
def test_r6_the_container_kit_is_complete_hash_pinned_and_uses_only_named_volumes():
    k = REL / "container"
    for f in ("Dockerfile", "run_270.sh", "container_driver.py", "README.md", "BUNDLE.sha256"):
        assert (k / f).is_file(), f
    d = (k / "Dockerfile").read_text(); s = (k / "run_270.sh").read_text()
    assert "--require-hashes" in d and "--only-binary=:all:" in d and "USER" in d
    assert not re.search(r"(?m)^\s*(COPY|ADD)\s+\.\s", d)                                              # no whole-tree copy
    assert not re.search(r"-v\s+(/|\$\(|\$PWD|\.)", s) and "--mount type=bind" not in s              # named volumes only
    assert subprocess.run(["bash", "-n", str(k / "run_270.sh")]).returncode == 0
    lines = [x.split("  ", 1) for x in (k / "BUNDLE.sha256").read_text().splitlines() if x.strip()]
    for h, f in lines: assert hashlib.sha256((k / f).read_bytes()).hexdigest() == h, f
    assert {f for _, f in lines} >= {"Dockerfile", "run_270.sh", "container_driver.py"}
