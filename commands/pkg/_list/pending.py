"""
ARCHDOTS
help: packages in config.yaml that aren't installed
flags:
    - long: --filter
      type: str
      nargs: +
      help: filter by one or more package managers
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

import sys
from rich.text import Text
from archdots.ui.pager import print_paged
from archdots.packages.filters import get_pending_packages

pending_packages = {
    pm.name: pkgs
    for pm, pkgs in get_pending_packages(use_memo=True).items()
}

if not any(pkgs for pkgs in pending_packages.values()):
    print("there are no pending packages", file=sys.stderr)
    exit()

lines: list[Text] = []
for name, pkgs in pending_packages.items():
    if not pkgs:
        continue
    if args["filter"] and name not in args["filter"]:
        continue
    for pkg_name in pkgs:
        line = Text()
        line.append(name, style="bold cyan")
        line.append(":", style="white")
        line.append(pkg_name, style="green")
        lines.append(line)

if lines:
    print_paged(*lines, sep="\n")


