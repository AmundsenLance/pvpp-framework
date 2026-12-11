#!/usr/bin/env python3
"""Generate release/sbom.cdx.json (CycloneDX 1.5) for the Beta: one component per hash-pinned requirement (name, version, purl, the same sha256 hashes as the pins,
licence read from the installed distribution's METADATA) plus the Beta's own distribution. Deterministic: no timestamp, serial number derived from the content.
usage: make_sbom.py --requirements FILE [--requirements FILE ...] --site-packages DIR --out FILE [--version 0.9.0b2] [--scope required|optional] [--description TEXT]
(--scope optional and --description are for release/sbom-test.cdx.json, the test-only set; the default output is unchanged.)"""
import argparse, hashlib, json, pathlib, re, sys, uuid
from email.parser import Parser

CLASSIFIER = {"License :: OSI Approved :: MIT License": "MIT", "License :: OSI Approved :: Apache Software License": "Apache-2.0", "License :: OSI Approved :: BSD License": "BSD-3-Clause",
              "License :: OSI Approved :: ISC License (ISCL)": "ISC", "License :: OSI Approved :: Python Software Foundation License": "PSF-2.0"}


def parse_requirements(text):
    out = {}
    for raw in text.replace("\\\n", " ").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"): continue
        m = re.match(r"^([A-Za-z0-9_.\-]+)==(\S+)(.*)$", line)
        out[m.group(1).lower().replace("_", "-")] = (m.group(2), sorted(re.findall(r"--hash=sha256:([0-9a-f]{64})", m.group(3))))
    return out


def licence_of(site, name):
    norm = name.replace("-", "_")
    cands = [d for d in pathlib.Path(site).glob("*.dist-info") if d.name.lower().startswith(norm.lower() + "-") or d.name.lower().startswith(name.lower() + "-")]
    if not cands: raise SystemExit(f"{name}: not installed in {site}")
    md = Parser().parsestr((cands[0] / "METADATA").read_text(encoding="utf-8"))
    expr = md.get("License-Expression")
    if expr: return expr.strip()
    for c in md.get_all("Classifier") or []:
        if c in CLASSIFIER: return CLASSIFIER[c]
    lic = (md.get("License") or "").strip()
    return lic if lic and len(lic) < 80 else "UNKNOWN"


def build(reqs, site, version, scope="required", description="Governor 1.0 Beta (advisory mode only)"):
    comps = []
    for n, (v, hashes) in sorted(reqs.items()):
        comps.append({"type": "library", "bom-ref": f"pkg:pypi/{n}@{v}", "name": n, "version": v, "purl": f"pkg:pypi/{n}@{v}",
                      "hashes": [{"alg": "SHA-256", "content": h} for h in hashes], "licenses": [{"expression": licence_of(site, n)}], "scope": scope})
    own = {"type": "application", "bom-ref": f"pkg:pypi/pvpp-governor@{version}", "name": "pvpp-governor", "version": version, "purl": f"pkg:pypi/pvpp-governor@{version}",
           "licenses": [{"license": {"id": "Apache-2.0"}}], "supplier": {"name": "Lance Amundsen"}, "description": description}
    deps = [{"ref": own["bom-ref"], "dependsOn": [c["bom-ref"] for c in comps]}]
    body = {"bomFormat": "CycloneDX", "specVersion": "1.5", "version": 1, "metadata": {"component": own, "tools": {"components": [{"type": "application", "name": "release/tools/make_sbom.py"}]}},
            "components": [own] + comps, "dependencies": deps}
    serial = uuid.uuid5(uuid.NAMESPACE_URL, json.dumps(body, sort_keys=True))
    return {"bomFormat": "CycloneDX", "specVersion": "1.5", "serialNumber": f"urn:uuid:{serial}", **{k: v for k, v in body.items() if k not in ("bomFormat", "specVersion")}}


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--requirements", required=True, action="append"); ap.add_argument("--site-packages", required=True); ap.add_argument("--out", required=True); ap.add_argument("--version", default="0.9.0b2"); ap.add_argument("--scope", default="required", choices=["required", "optional"]); ap.add_argument("--description", default="Governor 1.0 Beta (advisory mode only)")
    a = ap.parse_args()
    reqs = {}
    for f in a.requirements: reqs.update(parse_requirements(pathlib.Path(f).read_text()))
    pathlib.Path(a.out).write_text(json.dumps(build(reqs, a.site_packages, a.version, a.scope, a.description), indent=1, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
