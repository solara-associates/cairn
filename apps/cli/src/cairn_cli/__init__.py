"""CAIRN cairn-cli.

``cairn-cli tco ...`` is the TCO calculator's command-line entry point
(``cairn_cli.tco``); see docs/specs/tco-calculator.md.
"""

from __future__ import annotations

import sys

from cairn_cli import tco as tco_command

COMMANDS = {"tco": tco_command.run}


def main(argv: list[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0] not in COMMANDS:
        print(f"usage: cairn-cli {{{','.join(COMMANDS)}}} ...", file=sys.stderr)
        sys.exit(2)
    sys.exit(COMMANDS[args[0]](args[1:]))


__all__ = ["main"]
