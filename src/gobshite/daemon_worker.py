"""Internal worker entrypoint. Never exposed as an API command."""
from pathlib import Path
import sys

from .daemon import Lease
from .cli import main

if __name__ == '__main__':
    with Lease(Path(sys.argv[1])):
        raise SystemExit(main(sys.argv[2:]))
