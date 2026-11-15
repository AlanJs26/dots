"""
ARCHDOTS
help: list dotfiles
arguments:
  - name: folder
    required: false
    type: str
    nargs: "*"
    help: folders
flags:
  - short: -s
    long: --state
    type: str
    choices: ['managed', 'pending', 'unmanaged']
    help: "dotfile state to list (default: managed)"
  - long: --level
    type: int
    help: sets tree view max depth level
  - long: --tree
    type: bool
    help: display folders as a tree
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

import subprocess
import sys
from pathlib import Path

from archdots.core.constants import MODULE_PATH

runner_path = Path(MODULE_PATH) / "runner.py"


def run_archdots(*command_parts: str) -> int:
    command = [sys.executable, str(runner_path), *command_parts]
    return subprocess.run(command, check=False).returncode


subcmd = args.get("state") or "managed"

cmd_args = ["file", "_list", subcmd]
if args.get("tree"):
    cmd_args.append("--tree")
if args.get("level"):
    cmd_args.extend(["--level", str(args["level"])])
if args.get("folder"):
    cmd_args.extend(args["folder"])

exit(run_archdots(*cmd_args))
