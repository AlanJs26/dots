"""
ARCHDOTS
help: remove an external repository from config.yaml and lockfile
arguments:
  - name: target
    required: true
    type: str
    help: external repository name or source
flags:
  - short: -y
    long: --yes
    type: bool
    help: automatic yes to prompts
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

import sys
from rich import print
from archdots.external.manager import remove_external
from archdots.ui.console import confirm

if not bool(args.get("yes")):
    if not confirm(f"Remove external repository '{args['target']}'?", default=False):
        sys.exit(0)

removed = remove_external(args["target"])
print(f"[green]Removed external repository:[/] [cyan]{removed}[/]")
