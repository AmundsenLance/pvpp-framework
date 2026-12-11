#!/usr/bin/env python3
"""Public-repository scanner (Build 2.3.270, PR-28). Exit 0 only when no rule finds anything. Rules (release/tools/scan_rules.json):
  LOCAL_PATH        a path on the owner's or the build machine inside a file
  OWNER_RECORD      an owner-record directory or name (parents/, qualification_metadata/, MFS12)
  INTERNAL_MARKING  an owner-only marking (CONFIDENTIAL, DO NOT DISTRIBUTE, OWNER ONLY, ...)
  FRAMEWORK_FILE    a document of the framework or the book (docx, pdf, ...)
  FRAMEWORK_TEXT    a run of --corpus words copied from a corpus file (needs --corpus DIR; NOT RUN without it, and the report says so)
  MISSING_FILE      a required release file is absent (unless --no-required-files)
  LICENSE_FILE      LICENSE is not the Apache-2.0 text, or NOTICE lacks the required statements
  PLACEHOLDER       a placeholder such as [owner to supply] remains (only with --strict-public)
The scanner reads text files only (binary files are skipped, and listed as skipped). It prints findings with file and line, never the matched text of FRAMEWORK_TEXT.
usage: scan_public_tree.py --root DIR [--json] [--corpus DIR] [--no-required-files] [--strict-public]"""
import argparse, hashlib, json, os, pathlib, re, sys, zipfile

RULES = json.load(open(pathlib.Path(__file__).with_name("scan_rules.json")))
WORD = re.compile(r"[a-z0-9']+")


def words(text): return WORD.findall(text.lower())


def corpus_texts(d):
    for p in sorted(pathlib.Path(d).rglob("*")):
        if not p.is_file(): continue
        if p.suffix.lower() in (".md", ".txt", ".tex", ".html", ".json"): yield p, p.read_text(errors="ignore")
        elif p.suffix.lower() == ".docx":
            try:
                x = zipfile.ZipFile(p).read("word/document.xml").decode("utf-8", "ignore")
                yield p, re.sub(r"<[^>]+>", " ", x)
            except Exception: pass


def shingles(ws, n):
    return {hashlib.sha1(" ".join(ws[i:i + n]).encode()).hexdigest() for i in range(max(0, len(ws) - n + 1))}


def scan(root, corpus=None, required=True, strict=False):
    root = pathlib.Path(root); F, skipped = [], []

    def add(rule, rel, line=None, note=""): F.append({"rule": rule, "file": rel, "line": line, "note": note})
    res = {k: [re.compile(x) for x in RULES[k]] for k in ("local_path", "internal_marking", "placeholder")}
    names = RULES["owner_record_names"]; sh = None; n = RULES["shingle_words"]
    if corpus:
        sh = set()
        for _, t in corpus_texts(corpus): sh |= shingles(words(t), n)
    for p in sorted(root.rglob("*")):
        rel = str(p.relative_to(root)); parts = p.relative_to(root).parts
        if any(x in RULES["skip_dirs"] for x in parts): continue
        if parts[0] in RULES["owner_record_dirs"] or any(x in RULES["owner_record_dirs"] for x in parts):
            if p.is_file(): add("OWNER_RECORD", rel, note="owner-record directory")
            continue
        if not p.is_file() or p.is_symlink(): continue
        if p.suffix.lower() in RULES["framework_file_suffixes"]: add("FRAMEWORK_FILE", rel, note=p.suffix.lower())
        if rel in RULES["self_exempt"]: continue
        try: text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError): skipped.append(rel); continue
        for i, line in enumerate(text.splitlines(), 1):
            for r in res["local_path"]:
                if r.search(line): add("LOCAL_PATH", rel, i, r.pattern)
            for r in res["internal_marking"]:
                if r.search(line): add("INTERNAL_MARKING", rel, i, r.pattern)
            for nm in names:
                if nm in line: add("OWNER_RECORD", rel, i, nm)
            if strict:
                for r in res["placeholder"]:
                    if r.search(line): add("PLACEHOLDER", rel, i, r.pattern)
        if sh is not None and p.suffix.lower() in (".md", ".txt", ".rst", ".py", ".json", ".toml", ".html"):
            ws = words(text)
            hit = next((j for j in range(max(0, len(ws) - n + 1)) if hashlib.sha1(" ".join(ws[j:j + n]).encode()).hexdigest() in sh), None)
            if hit is not None: add("FRAMEWORK_TEXT", rel, note=f"{n}+ consecutive words match a corpus file (word offset {hit})")
    if required:
        for f in RULES["required_files"]:
            if not (root / f).is_file(): add("MISSING_FILE", f)
    lic = root / "LICENSE"
    if lic.is_file() and hashlib.sha256(lic.read_bytes()).hexdigest() != RULES["apache_license_sha256"]: add("LICENSE_FILE", "LICENSE", note="not the Apache-2.0 text")
    nt = root / "NOTICE"
    if nt.is_file():
        t = " ".join(nt.read_text(errors="ignore").split())
        for need in RULES["notice_must_contain"]:
            if need not in t: add("LICENSE_FILE", "NOTICE", note=f"missing: {need}")
    return {"ok": not F, "findings": F, "skipped_binary": skipped, "framework_text_check": "RUN" if sh is not None else "NOT RUN (no --corpus)", "root": str(root)}


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--root", required=True); ap.add_argument("--json", action="store_true"); ap.add_argument("--corpus")
    ap.add_argument("--no-required-files", action="store_true"); ap.add_argument("--strict-public", action="store_true"); a = ap.parse_args()
    rep = scan(a.root, a.corpus, not a.no_required_files, a.strict_public)
    if a.json: print(json.dumps(rep, indent=1))
    else:
        for f in rep["findings"]: print(f"{f['rule']}: {f['file']}" + (f":{f['line']}" if f["line"] else "") + (f"  ({f['note']})" if f["note"] else ""))
        print("OK" if rep["ok"] else f"{len(rep['findings'])} finding(s)"); print("framework text check:", rep["framework_text_check"])
    sys.exit(0 if rep["ok"] else 1)


if __name__ == "__main__":
    main()
