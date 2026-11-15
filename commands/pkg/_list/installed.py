"""
ARCHDOTS
help: installed (and managed) packages
flags:
    - long: --filter
      type: str
      nargs: +
      help: filter by one or more package managers
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

from rich.text import Text
from archdots.ui.pager import print_paged
from archdots.packages.filters import get_managed_packages

packages = {
    pm.name: pkgs
    for pm, pkgs in get_managed_packages(use_memo=True).items()
}

lines: list[Text] = []
for name, pkgs in packages.items():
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


