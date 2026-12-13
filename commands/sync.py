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
  - long: --no-stat
    type: bool
    help: skip showing git diff --stat before committing
  - long: --json-stream
    type: bool
    help: emit structured progress events for UI consumers
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

import subprocess
import sys
from pathlib import Path

from archdots.core.constants import CONFIG_FOLDER
from archdots.ui.stream import emit_done, emit_phase, set_stream_enabled


def run_archdots(*command_parts: str) -> int:
    command = [sys.executable, "-m", "archdots", *command_parts]
    return subprocess.run(command, check=False).returncode


json_stream = bool(args.get("json_stream"))
if json_stream:
    set_stream_enabled(True)

requested_type = args["type"]
had_error = False

if not requested_type or requested_type == "files":
    emit_phase("files", "Syncing dotfiles...")
    file_args = ["file", "_sync"]
    if args["commit"]:
        file_args.append("--commit")
    if args.get("no_stat"):
        file_args.append("--no-stat")
    if json_stream:
        file_args.append("--json-stream")
    had_error = run_archdots(*file_args) != 0 or had_error

if requested_type == "external":
    emit_phase("external", "Updating external repositories...")
    had_error = run_archdots("external", "update", *args["extra"]) != 0 or had_error
elif not requested_type and (Path(CONFIG_FOLDER) / "config.yaml").is_file():
    from archdots.config.manager import ConfigManager

    if ConfigManager().load().get("external"):
        emit_phase("external", "Updating external repositories...")
        had_error = run_archdots("external", "update") != 0 or had_error

if not requested_type or requested_type == "pkgs":
    emit_phase("pkgs", "Syncing packages...")
    pkg_args = ["pkg", "_sync", *args["extra"]]
    if json_stream:
        pkg_args.append("--json-stream")
    had_error = run_archdots(*pkg_args) != 0 or had_error

if not requested_type or requested_type == "health":
    emit_phase("health", "Configuring health scripts...")
    health_args = ["health", "_sync", *args["extra"]]
    if json_stream:
        health_args.append("--json-stream")
    had_error = run_archdots(*health_args) != 0 or had_error

emit_done(success=not had_error, needs_review=False)
exit(1 if had_error else 0)
