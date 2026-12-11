"""Governor service entry point (build 2.3.261, checkpoint S1; operating modes from build 2.3.262).

  python -m pvpp_governor_service --config PATH --factory MODULE:ATTR     start the accepted Gate and host every unit
  python -m pvpp_governor_service --describe                              print versions and loaded file hashes; start nothing

The factory is always named; there is no default. It is called once per configured unit and returns that unit's parts
(see pvpp_governor_gate.host). A start that is refused exits with status 2, prints one line `REFUSED <kind>: <reason>` to
standard error (a class of reason only, never configuration or exception text) and writes nothing: no directory, no socket,
no lock file, no store. A clean stop (SIGTERM or SIGINT) exits 0. This module imports no Runtime code.
"""
import argparse
import fcntl
import hashlib
import importlib
import json
import os
import platform
import signal
import stat
import sys
import threading
from pathlib import Path

from pvpp_governor_gate import load_config
from pvpp_governor_gate.config import LIMITS, MISSING, OPERATING_MODES, OperatingModeRefused, check_operating_mode
from pvpp_governor_gate.processes import Foundation
from pvpp_governor_gate.transport import UnixGate
from pvpp_governor_gate.validation import decode


def refuse(kind, reason):
    print(f"REFUSED {kind}: {reason}", file=sys.stderr, flush=True)
    raise SystemExit(2)


def read_config(path):
    try:
        with open(path, "rb") as handle:
            data = handle.read(LIMITS["body_bytes"] + 1)
    except OSError:
        refuse("config", "unreadable")
    if len(data) > LIMITS["body_bytes"]:
        refuse("config", "oversized")
    try:
        raw = decode(data, LIMITS)
    except Exception:
        refuse("config", "invalid")
    if isinstance(raw, dict):                                # the mode first, so that the refusal names its cause (O1)
        try:
            check_operating_mode(raw.get("operating_mode", MISSING))
        except OperatingModeRefused as error:
            refuse("mode", "enforcing not available in this build" if error.cls == "enforcing" else error.cls)
    try:
        return load_config(raw)
    except Exception:
        refuse("config", "invalid")


def resolve_factory(spec):
    module, separator, attribute = spec.partition(":")
    if not (module and separator and attribute):
        refuse("factory", "malformed")
    try:
        target = importlib.import_module(module)
        for part in attribute.split("."):
            target = getattr(target, part)
    except (Exception, SystemExit):
        refuse("factory", "unresolvable")
    if not callable(target):
        refuse("factory", "not callable")
    return target


def check_directories(config):
    """Require the audit directory's parent and every store's directory to exist before anything starts.

    The Gate creates its audit directory lazily while the unit workers open their stores in parallel. A unit whose store
    directory did not exist yet could therefore park with FileNotFoundError and stay parked for the life of the process (S-F15,
    seen once in about 150 fresh starts). Refusing a missing directory removes the race and fails loudly instead."""
    needed = {Path(config["audit"]["directory"]).parent, *(Path(unit["store_path"]).parent for unit in config["units"])}
    if not all(directory.is_dir() for directory in needed):
        refuse("config", "directory missing")


def check_socket_directory(socket_path):
    """The Gate refuses a socket directory that others can write to; say so before anything is started."""
    try:
        mode = Path(socket_path).parent.stat().st_mode
    except OSError:
        refuse("socket_path", "directory unusable")
    if mode & 0o022:
        refuse("socket_path", "directory not private")


def claim_socket(socket_path):
    """Hold an exclusive lock for this socket path for the life of the process, then clear a stale socket.

    The lock is released by the kernel when the process dies, so a killed service never blocks a restart; and while it is
    held no other service owns the socket, so a socket file found at the path is stale. Anything that is not a socket is
    left alone and refused."""
    path = Path(socket_path)
    try:
        handle = os.open(str(path) + ".lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    except OSError:
        refuse("socket_path", "lock unavailable")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        refuse("instance", "another service holds this socket")
    try:
        mode = os.lstat(path).st_mode
    except FileNotFoundError:
        return handle
    if not stat.S_ISSOCK(mode):
        refuse("socket_path", "not a socket")
    os.unlink(path)
    return handle


def sha_dir(directory, suffixes):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(Path(directory).iterdir()) if p.is_file() and p.suffix in suffixes}


def describe():
    import pvpp_governor_gate
    from pvpp_governor_gate.gate import _SCHEMA_FILE, _SCHEMA_SHA256
    from . import _fixture                                  # imported only here, never when serving
    info = {"service": "pvpp_governor_service", "build": "2.3.271", "python": platform.python_version(),
            "machine": platform.machine(), "system": platform.system(), "schema_sha256": _SCHEMA_SHA256,
            "gate_files": sha_dir(Path(pvpp_governor_gate.__file__).parent, {".py", ".json"}),
            "service_files": sha_dir(Path(__file__).parent, {".py"}), "fixture_pins": _fixture.PINS,
            "operating_modes": sorted(OPERATING_MODES),
            "refused_operating_modes": {"enforcing": "not available in this build"},
            "schema_file": _SCHEMA_FILE}
    print(json.dumps(info, sort_keys=True, indent=1))


def main(argv=None):
    parser = argparse.ArgumentParser(prog="pvpp_governor_service", description=__doc__.splitlines()[0])
    parser.add_argument("--config", type=Path)
    parser.add_argument("--factory", help="MODULE:ATTR of the unit factory (required; there is no default)")
    parser.add_argument("--describe", action="store_true")
    args = parser.parse_args(argv)
    if args.describe:
        describe()
        return 0
    if args.config is None or args.factory is None:
        parser.error("the following arguments are required: --config, --factory")
    finished = threading.Event()
    for name in (signal.SIGTERM, signal.SIGINT):
        signal.signal(name, lambda *_: finished.set())
    config = read_config(args.config)
    factory = resolve_factory(args.factory)
    socket_path = config["ingress"]["socket_path"]
    check_directories(config)
    check_socket_directory(socket_path)
    lock = claim_socket(socket_path)                         # held until this process ends
    if getattr(factory, "is_fixture", False) is True:
        print(f"FIXTURE factory {args.factory}: scripted fixture units, not an adapter, authority service or provider "
              f"(L-13). Not for production.", file=sys.stderr, flush=True)
    else:
        print(f"FACTORY {args.factory}", file=sys.stderr, flush=True)
    try:
        with Foundation(config, host_factory=factory) as foundation, UnixGate(foundation):
            units = ",".join(unit["unit_id"] for unit in config["units"])
            print(f"LISTENING unix:{socket_path} units={units}", file=sys.stderr, flush=True)
            finished.wait()
    finally:
        os.close(lock)
    return 0


if __name__ == "__main__":
    sys.exit(main())
