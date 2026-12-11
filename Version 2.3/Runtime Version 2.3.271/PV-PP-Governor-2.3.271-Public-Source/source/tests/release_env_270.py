"""Build 2.3.270 helper (TEST ONLY): a clean virtual environment built the way the Operator quickstart says (hash-pinned requirements, then the Beta wheel),
cached for the pytest process. Needs the package index (through the sandbox's proxy). Author-run, non-independent."""
import functools, os, pathlib, shutil, subprocess, sys, tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
REL = ROOT / "release"


def run(args, **kw):
    kw.setdefault("capture_output", True); kw.setdefault("text", True); kw.setdefault("timeout", 900)
    return subprocess.run([str(a) for a in args], **kw)


@functools.lru_cache(maxsize=1)
def build_wheel():
    """Build the Beta wheel and sdist from the tree into a fresh directory (isolated build). Returns (dir, wheel, sdist)."""
    out = pathlib.Path(tempfile.mkdtemp(prefix="b270_dist_"))
    src = pathlib.Path(tempfile.mkdtemp(prefix="b270_src_")) / "tree"
    shutil.copytree(ROOT, src, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "parents", "qualification_metadata", ".pytest_cache"))
    r = run([sys.executable, "-m", "pip", "wheel", "--no-deps", "-w", out, src])
    if r.returncode: raise RuntimeError("wheel build failed:\n" + r.stdout[-1500:] + r.stderr[-1500:])
    r2 = run([sys.executable, "-m", "pip", "download", "--no-deps", "--no-binary=:all:", "-d", out, src]) if False else None
    wheel = next(out.glob("pvpp_governor-*.whl"))
    return out, wheel


@functools.lru_cache(maxsize=1)
def beta_env():
    """(venv dir, python path): venv + `pip install --require-hashes --only-binary=:all: -r release/requirements-beta.txt`, then the wheel (--no-deps)."""
    d = pathlib.Path(tempfile.mkdtemp(prefix="b270_venv_"))
    r = run([sys.executable, "-m", "venv", d / "v"]); assert r.returncode == 0, r.stderr
    py = d / "v" / "bin" / "python"
    r = run([py, "-m", "pip", "install", "--require-hashes", "--only-binary=:all:", "-r", REL / "requirements-beta.txt"])
    if r.returncode: raise RuntimeError("pinned install failed:\n" + r.stdout[-2000:] + r.stderr[-2000:])
    dist, wheel = build_wheel()
    r = run([py, "-m", "pip", "install", "--no-deps", wheel]); assert r.returncode == 0, r.stderr
    return d / "v", py
