"""
ARCHDOTS
help: run git commands from chezmoi repo
arguments:
  - name: args
    required: true
    type: str
    nargs: "*"
    help: 'custom arguments. To input long flags (i.e. --flag) you must insert "--" at the begining of the arguments. Ex: git -- status --staged'
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

import subprocess

from archdots.core.exceptions import CommandException

git_args = args["args"] if args["args"] else []
try:
    result = subprocess.run(["chezmoi", "git", "--", *git_args], check=False)
except FileNotFoundError as exc:
    raise CommandException(
        'chezmoi is not installed. Run "dots init" to install it and setup your repository'
    ) from exc
exit(result.returncode)


