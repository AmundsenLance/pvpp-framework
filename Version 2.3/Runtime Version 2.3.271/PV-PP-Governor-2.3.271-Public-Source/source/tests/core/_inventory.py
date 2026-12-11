"""Read inventory for the value-check coverage test: runs the frozen register with the pre-A2 defaults stated (the
stated-defaults diagnostic mechanics) and records every present read of a str, bool or list-of-str value by operator and path.
Patches are restored afterwards."""
import collections, contextlib, io, json, os
import pvpp_runtime.core.common as C
import pvpp_runtime.core.schema as SCH

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIAG = os.path.join(HERE, "..", "..", "scripts", "p3_diagnostic_stated_defaults.py")


def collect():
    log = collections.defaultdict(set)
    o_typed, o_absent, o_eager = C.StrictRecord._typed, C.StrictRecord._absent, SCH.EAGER
    def typed(self, key, v):
        if isinstance(v, (str, bool)) or (isinstance(v, list) and v and all(isinstance(x, (str, list)) for x in v)):
            log[(self._stage, f"{self._path}.{key}" if self._path else str(key))].add(json.dumps(v)[:40])
        return o_typed(self, key, v)
    cwd = os.getcwd()
    try:
        C.StrictRecord._typed = typed
        os.chdir(HERE)
        src = open(DIAG).read().replace("sys.path.insert(0,'.')", "")
        src = src.split("prev={r['id']")[0]                        # run only; no comparison printout
        with contextlib.redirect_stdout(io.StringIO()):
            exec(compile(src, DIAG, "exec"), {"__name__": "diag"})
    finally:
        C.StrictRecord._typed, C.StrictRecord._absent = o_typed, o_absent
        SCH.EAGER = o_eager
        C.AUDIT = None
        os.chdir(cwd)
    return log
