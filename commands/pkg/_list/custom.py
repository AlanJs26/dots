"""
ARCHDOTS
help: all custom packages
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

from rich.text import Text
from archdots.ui.pager import print_paged
from archdots.packages.managers import Custom

packages = Custom().get_packages(ignore_platform=True)

lines: list[Text] = []
for pkg in packages:
    line = Text()
    line.append("custom", style="bold cyan")
    line.append(":", style="white")
    line.append(pkg.name, style="green")
    lines.append(line)

if lines:
    print_paged(*lines, sep="\n")


