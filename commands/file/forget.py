"""
ARCHDOTS
help: Remove a target from the source state
arguments:
  - name: files
    required: true
    type: str
    nargs: +
    help: files/folders to forget
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

import os
import subprocess

from archdots.core.exceptions import CommandException

files = [os.path.expanduser(path) for path in args["files"]]
try:
    result = subprocess.run(["chezmoi", "forget", *files], check=False)
except FileNotFoundError as exc:
    raise CommandException(
        'chezmoi is not installed. Run "dots init" to install it and setup your repository'
    ) from exc
exit(result.returncode)

