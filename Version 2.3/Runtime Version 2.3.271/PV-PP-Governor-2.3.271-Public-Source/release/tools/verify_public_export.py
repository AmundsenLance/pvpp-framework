#!/usr/bin/env python3
"""Check an exported public tree before it is published: every file matches PUBLIC_FILES.sha256 and nothing else is present, the scanner is clean in strict mode (so a
placeholder blocks publication), REUSE coverage is complete, and (with --corpus) no framework text was copied in. With --run-tests, also runs the tree's own tests.
usage: verify_public_export.py --root DIR [--corpus DIR] [--run-tests]. Exit 0 only when everything passes."""
import argparse, hashlib, json, pathlib, subprocess, sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check_reuse, scan_public_tree                                          # noqa: E402


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--root", required=True); ap.add_argument("--corpus"); ap.add_argument("--run-tests", action="store_true"); a = ap.parse_args()
    root = pathlib.Path(a.root); out = {"files": None, "scan": None, "reuse": None, "tests": "NOT RUN"}
    listed = {}
    for line in (root / "PUBLIC_FILES.sha256").read_text().splitlines():
        h, f = line.split("  ", 1); listed[f] = h
    actual = {str(p.relative_to(root)) for p in root.rglob("*") if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc" and ".pytest_cache" not in p.parts} - {"PUBLIC_FILES.sha256"}
    bad = sorted(f for f, h in listed.items() if not (root / f).is_file() or hashlib.sha256((root / f).read_bytes()).hexdigest() != h) + sorted(f"UNLISTED {f}" for f in actual - set(listed))
    out["files"] = {"ok": not bad, "problems": bad}
    rep = scan_public_tree.scan(root, a.corpus, True, True); out["scan"] = {"ok": rep["ok"], "findings": rep["findings"], "framework_text_check": rep["framework_text_check"]}
    pr = check_reuse.check(root); out["reuse"] = {"ok": not pr, "problems": pr}
    ok = out["files"]["ok"] and out["scan"]["ok"] and out["reuse"]["ok"]
    if a.run_tests:
        r = subprocess.run([sys.executable, "-m", "pytest", "-q", "--no-header", "-p", "no:cacheprovider", "source/tests"], cwd=root, capture_output=True, text=True)
        out["tests"] = {"ok": r.returncode == 0, "tail": r.stdout.strip().splitlines()[-3:]}; ok = ok and r.returncode == 0
    print(json.dumps(out, indent=1)); sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
