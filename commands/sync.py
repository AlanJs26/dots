"""
ARCHDOTS
help: sync packages, files, external repos and/or health scripts
arguments:
  - name: type
    required: false
    type: str
    choices: ['pkgs', 'files', 'health', 'external']
    help: specify type of synching. Leave empty for all
  - name: extra
    required: false
    type: str
    nargs: "*"
    help: extra arguments
flags:
  - long: --commit
    type: bool
    help: do not re-add files, only do a commit/push
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

import subprocess
import sys
from pathlib import Path

from archdots.core.constants import CONFIG_FOLDER


def run_archdots(*command_parts: str) -> int:
    command = [sys.executable, "-m", "archdots", *command_parts]
    return subprocess.run(command, check=False).returncode


requested_type = args["type"]
had_error = False

if not requested_type or requested_type == "files":
    file_args = ["file", "_sync"]
    if args["commit"]:
        file_args.append("--commit")
    had_error = run_archdots(*file_args) != 0 or had_error

if requested_type == "external":
    had_error = run_archdots("external", "update", *args["extra"]) != 0 or had_error
elif not requested_type and (Path(CONFIG_FOLDER) / "config.yaml").is_file():
    from archdots.config.manager import ConfigManager

    if ConfigManager().load().get("external"):
        had_error = run_archdots("external", "update") != 0 or had_error

if not requested_type or requested_type == "pkgs":
    had_error = run_archdots("pkg", "_sync", *args["extra"]) != 0 or had_error

if not requested_type or requested_type == "health":
    had_error = run_archdots("health", "_sync", *args["extra"]) != 0 or had_error

exit(1 if had_error else 0)
