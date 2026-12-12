"""
ARCHDOTS
help: add an external repository to config.yaml and install it
arguments:
  - name: source
    required: true
    type: str
    help: repository URL, GitHub user/repo, or local folder path
flags:
  - short: -r
    long: --revision
    type: str
    help: git branch, tag, or commit hash to pin
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

from rich import print
from archdots.external.manager import add_external

name, is_local = add_external(args["source"], revision=args.get("revision"))
kind = "local external repository" if is_local else "external repository"
print(f"[green]Added {kind}:[/] [cyan]{name}[/]")
