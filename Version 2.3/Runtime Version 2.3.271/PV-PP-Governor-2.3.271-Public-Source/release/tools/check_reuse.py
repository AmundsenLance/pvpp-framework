#!/usr/bin/env python3
"""Minimal REUSE check (the official tool, `reuse lint`, is the authority and is run too when installed): REUSE.toml parses, declares Apache-2.0 and a copyright holder for
every file, and LICENSES/Apache-2.0.txt is byte-identical to LICENSE. usage: check_reuse.py --root DIR. Exit 0 only when clean."""
import argparse, fnmatch, json, pathlib, sys, tomllib


def check(root):
    root = pathlib.Path(root); prob = []
    cfg = tomllib.load(open(root / "REUSE.toml", "rb"))
    ann = cfg.get("annotations", []); ann = ann if isinstance(ann, list) else [ann]
    if cfg.get("version") != 1: prob.append("REUSE.toml version must be 1")
    lic = root / "LICENSES" / "Apache-2.0.txt"
    if not lic.is_file() or lic.read_bytes() != (root / "LICENSE").read_bytes(): prob.append("LICENSES/Apache-2.0.txt is missing or differs from LICENSE")
    for p in sorted(root.rglob("*")):
        if not p.is_file() or "__pycache__" in p.parts: continue
        rel = str(p.relative_to(root))
        hit = [a for a in ann if any(g == "**" or fnmatch.fnmatch(rel, g) for g in ([a["path"]] if isinstance(a["path"], str) else a["path"]))]
        if not hit: prob.append(f"{rel}: not covered"); continue
        if hit[-1].get("SPDX-License-Identifier") != "Apache-2.0" or "Lance Amundsen" not in hit[-1].get("SPDX-FileCopyrightText", ""): prob.append(f"{rel}: wrong licence or holder")
    return prob


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--root", required=True); a = ap.parse_args()
    pr = check(a.root); print(json.dumps({"ok": not pr, "problems": pr}, indent=1)); sys.exit(0 if not pr else 1)
