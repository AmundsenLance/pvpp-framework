"""Subprocess acceptance tests of qualification status, including zero selected cases."""
import json
from pathlib import Path
import subprocess
import sys
import pytest
ROOT = Path(__file__).resolve().parents[2]
@pytest.mark.parametrize('case,status,result', [('T1-G-01',0,'PASS'),('T1-R-02',1,'FAIL'),('T3-GB-07',1,'ERROR'),('T8-01',1,'NOT_RUN'),('NO_SUCH_CASE',2,None)])
def test_conformance_cli_status(case,status,result,tmp_path):
    out=tmp_path/'result.json'
    p=subprocess.run([sys.executable,str(ROOT/'conformance/runner.py'),'--id',case,'--json',str(out)],capture_output=True,text=True)
    assert p.returncode==status,p.stdout+p.stderr
    rows=json.loads(out.read_text())
    assert rows==[] if result is None else len(rows)==1 and rows[0]['result']==result
