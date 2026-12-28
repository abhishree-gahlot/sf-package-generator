from __future__ import annotations

import sys

from console.cli_router import run_cli


def main() -> int:
    return run_cli()


if __name__ == "__main__":
    sys.exit(main())
