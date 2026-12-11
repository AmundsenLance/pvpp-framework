"""Verify the exact pre-run diagnostic Stage 3 tree without awarding stage credit."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent

def source_tree(root):
    return {p.relative_to(root).as_posix():sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file()
            and not {"__pycache__", ".pytest_cache"}.intersection(p.parts) and p.suffix!=".pyc"}

def verify():
    pins=json.loads((ROOT.parent/"evidence/STAGE3_DIAGNOSTIC_SOURCE_PINS.json").read_text())
    observed=source_tree(ROOT/"source")
    assert observed==pins["diagnostic_source_sha256"], "candidate source differs from diagnostic pin"
    gate=source_tree(ROOT/"gate_source")
    assert gate==pins["frozen_gate_source_sha256"], "frozen gate changed"
    return {"scope":"diagnostic source identity", "status":"PASS", "stage3_qualification":"NOT ESTABLISHED",
            "source_paths":len(observed),"gate_paths":len(gate)}

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--out",type=Path,required=True)
    o=p.parse_args()
    o.out.write_text(json.dumps(verify(),indent=2)+"\n")
