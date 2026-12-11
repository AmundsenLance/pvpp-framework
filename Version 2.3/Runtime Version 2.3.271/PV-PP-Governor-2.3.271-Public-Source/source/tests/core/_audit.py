"""Static audit of default-producing idioms across the whole semantic execution path (P3E4-02, P3E5-03).

What it establishes, and no more: every occurrence of the listed syntactic idioms in the listed files is enumerated and must
be reviewed. It does not prove that no other Python construct collapses distinct input states; semantic completeness rests
on the read-time value checks (pvpp_runtime.core.input_types) and, after A2, on the owner-authored STAGE_FIELD_SCHEMA."""
import ast, glob, os
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = ("adequacy.py", "construction.py", "construction_classes.py", "g.py", "h.py", "phi.py", "projection.py", "r.py", "sigma.py",
         "stages.py", "common.py", "types.py", "input_types.py", "input_policy.py", "schema.py")
LITERALS = (ast.Constant, ast.Dict, ast.List, ast.Tuple, ast.Set)


def _field(t):
    return isinstance(t, ast.Subscript) or (isinstance(t, ast.Call) and isinstance(t.func, ast.Attribute) and t.func.attr == "get")


def _truth_operands(n):
    """Operands read for their truth value that are themselves field reads (x['k'], x.get('k')): a truthiness test on a field
    collapses every falsy value ({} , [], '', 0, None, False) into one state."""
    tests = []
    if isinstance(n, (ast.If, ast.While, ast.IfExp)): tests.append(n.test)
    if isinstance(n, ast.comprehension): tests.extend(n.ifs)
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "bool" and n.args: tests.append(n.args[0])
    if isinstance(n, ast.Assert): tests.append(n.test)
    out = []
    def walk(t):
        if isinstance(t, ast.BoolOp):
            for v in t.values: walk(v)
        elif isinstance(t, ast.UnaryOp) and isinstance(t.op, ast.Not): walk(t.operand)
        elif _field(t): out.append(t)
    for t in tests: walk(t)
    if isinstance(n, ast.BoolOp):
        for v in n.values[:-1]:
            if _field(v): out.append(v)
    return out


def field_key(t):
    """The string key a field read names (x['k'] or x.get('k')), else None."""
    if isinstance(t, ast.Subscript) and isinstance(t.slice, ast.Constant) and isinstance(t.slice.value, str): return t.slice.value
    if isinstance(t, ast.Call) and t.args and isinstance(t.args[0], ast.Constant) and isinstance(t.args[0].value, str): return t.args[0].value
    return None


def sites():
    out = {}
    for name in FILES:
        src = open(os.path.join(HERE, "..", "pvpp_runtime", "core", name)).read()
        tree = ast.parse(src)
        def add(kind, fn, node, text=None):
            key = (name, fn, kind, text if text is not None else ast.unparse(node)[:120])
            out.setdefault(key, getattr(node, "lineno", 0))
        def visit(n, fn):
            if isinstance(n, (ast.FunctionDef, ast.Lambda)):
                fname = n.name if isinstance(n, ast.FunctionDef) else fn
                a = n.args
                if a.defaults or any(d is not None for d in a.kw_defaults):
                    add("SIGNATURE_DEFAULT", fname, n, ast.unparse(a)[:120])
                for c in ast.iter_child_nodes(n): visit(c, fname)
                return
            if isinstance(n, ast.ClassDef):
                for c in n.body:
                    if isinstance(c, ast.AnnAssign) and c.value is not None:
                        add("FIELD_DEFAULT", n.name, c)
                for c in ast.iter_child_nodes(n): visit(c, n.name)
                return
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
                if n.func.attr == "get" and n.args: add("GET", fn, n)
                if n.func.attr == "setdefault": add("SETDEFAULT", fn, n)
                if isinstance(n.func.value, ast.Name) and n.func.value.id == "dict":     # any unbound dict method bypasses StrictRecord
                    add("DICT_BYPASS", fn, n)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "getattr" and len(n.args) == 3:
                add("GETATTR_DEFAULT", fn, n)
            if isinstance(n, ast.Call) and any(k.arg == "default" for k in n.keywords):
                add("DEFAULT_KWARG", fn, n)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "pop" and len(n.args) == 2:
                add("POP_DEFAULT", fn, n)
            for t in _truth_operands(n):
                add("FIELD_TRUTHINESS", fn, t)
            if isinstance(n, ast.BoolOp) and isinstance(n.op, ast.Or) and any(isinstance(v, LITERALS) for v in n.values[1:]):
                add("OR_DEFAULT", fn, n)
            if isinstance(n, ast.IfExp) and isinstance(n.test, ast.Compare) and any(isinstance(o, (ast.In, ast.NotIn)) for o in n.test.ops):
                add("PRESENCE_DEFAULT", fn, n)
            for c in ast.iter_child_nodes(n): visit(c, fn)
        visit(tree, "-")
    return out


if __name__ == "__main__":
    for k, v in sorted(sites().items()): print(v, "\t".join(k), sep="\t")
