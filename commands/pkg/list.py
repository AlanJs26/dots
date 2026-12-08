"""
ARCHDOTS
help: list packages
flags:
  - short: -s
    long: --state
    type: str
    choices: ['installed', 'pending', 'custom', 'unmanaged', 'dependencies']
    help: "package state to list (default: installed)"
  - long: --filter
    type: str
    nargs: +
    help: filter by one or more package managers
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

import subprocess
import sys


def run_archdots(*command_parts: str) -> int:
    command = [sys.executable, "-m", "archdots", *command_parts]
    return subprocess.run(command, check=False).returncode


subcmd = args.get("state") or "installed"

cmd_args = ["pkg", "_list", subcmd]
if args.get("filter"):
    cmd_args.append("--filter")
    cmd_args.extend(args["filter"])

exit(run_archdots(*cmd_args))
