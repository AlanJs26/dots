"""
ARCHDOTS
help: adds files to chezmoi
arguments:
  - name: target_files
    required: true
    type: str
    nargs: +
    help: files to add
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

import os
import subprocess

from archdots.core.exceptions import CommandException

target_files = [os.path.expanduser(path) for path in args["target_files"]]
try:
    result = subprocess.run(["chezmoi", "add", *target_files], check=False)
except FileNotFoundError as exc:
    raise CommandException(
        'chezmoi is not installed. Run "dots init" to install it and setup your repository'
    ) from exc
exit(result.returncode)

