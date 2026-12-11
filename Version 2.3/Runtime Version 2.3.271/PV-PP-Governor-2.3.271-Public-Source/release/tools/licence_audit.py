#!/usr/bin/env python3
"""Licence audit of a CycloneDX SBOM: every component must declare a licence, and every SPDX identifier in it must be on the permissive list below (no copyleft,
no weak copyleft, no LicenseRef, no unknown). Prints JSON {ok, problems, components}; exit 0 when ok, 1 otherwise. A policy check, not legal advice.
usage: licence_audit.py --sbom FILE"""
import argparse, json, re, sys

PERMISSIVE = {"MIT", "BSD-2-Clause", "BSD-3-Clause", "Apache-2.0", "PSF-2.0", "ISC", "Unlicense", "0BSD", "Python-2.0", "MIT-0"}


def ids(expr): return [x for x in re.split(r"\s+(?:OR|AND|WITH)\s+|[()\s]+", expr) if x]


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--sbom", required=True); a = ap.parse_args()
    sb = json.load(open(a.sbom)); problems, comps = [], []
    for c in sb.get("components", []):
        lic = c.get("licenses") or []
        expr = (lic[0].get("expression") or (lic[0].get("license") or {}).get("id") or "") if lic else ""
        comps.append({"name": c["name"], "version": c.get("version"), "licence": expr})
        if not expr: problems.append(f"{c['name']}: no licence declared"); continue
        for i in ids(expr):
            if i not in PERMISSIVE: problems.append(f"{c['name']}: {i} is not on the permissive list")
    print(json.dumps({"ok": not problems, "problems": problems, "components": comps}, indent=1))
    sys.exit(0 if not problems else 1)


if __name__ == "__main__":
    main()
