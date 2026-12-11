"""Launch the Linux deny-only qualification fixture using a supplied config."""
import argparse
import signal
import threading
from pathlib import Path

from . import load_config
from .config import LIMITS
from .processes import Foundation
from .transport import UnixGate
from .validation import decode

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',type=Path,required=True)
    args = parser.parse_args()
    with args.config.open('rb') as handle:
        config = load_config(decode(handle.read(LIMITS['body_bytes']+1),LIMITS))
    finished = threading.Event()
    for name in (signal.SIGTERM,signal.SIGINT):
        signal.signal(name,lambda *_: finished.set())
    with Foundation(config) as foundation, UnixGate(foundation):
        finished.wait()

if __name__ == '__main__':
    main()
