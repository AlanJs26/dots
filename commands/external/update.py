"""
ARCHDOTS
help: clone or update configured git external repositories against lockfile
arguments:
  - name: name
    required: false
    type: str
    nargs: "*"
    help: optional repository name(s) or source(s) to update
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

from rich import print
from archdots.external.manager import update_externals

targets = args.get("name") or None
results = update_externals(target_names=targets)

if not results:
    print("[yellow]No git external repositories to update[/]")
else:
    for name, action, commit in results:
        color = "green" if action in ("cloned", "updated") else "cyan"
        print(f"[{color}]{name}[/]: {action} ({commit[:8]})")
