"""
ARCHDOTS
help: show package information
arguments:
  - name: name
    required: false
    type: str
    help: package name
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

import sys
from rich import print
from rich.text import Text
from archdots.packages.managers import Custom
from archdots.config.manager import ConfigManager
from archdots.ui.prompts import PromptSession
from archdots.ui.pager import print_paged

packages = Custom().get_packages(ignore_platform=True)
packages_by_name = {pkg.name: pkg for pkg in packages}

if not packages:
    print("[yellow]No custom packages found[/]")
    sys.exit(0)

target_name = args.get("name")
if target_name:
    if target_name not in packages_by_name:
        print(f'[red]unknown package "{target_name}"[/]')
        sys.exit(1)
    selected_pkg = packages_by_name[target_name]
else:
    session = PromptSession()
    selected_pkg = session.choose(
        message="Choose package to view info",
        choices=packages,
        to_str=lambda pkg: pkg.name,
    )
    if not selected_pkg:
        sys.exit(0)

config = ConfigManager().load()
custom_config = []
if "pkgs" in config and "custom" in config["pkgs"]:
    custom_config = config["pkgs"]["custom"]


def make_aligned(key: str, value: str) -> Text:
    line = Text()
    line.append(f"{key:<20}", style="cyan")
    line.append(": ", style="white")
    line.append(value, style="green")
    return line


lines: list[Any] = [
    make_aligned("name", selected_pkg.name),
    make_aligned("description", selected_pkg.description),
    make_aligned("url", selected_pkg.url),
    make_aligned("depends", "  ".join(selected_pkg.depends)),
]
if selected_pkg.installed_dependencies:
    lines.append(
        make_aligned("installed_deps", "  ".join(selected_pkg.installed_dependencies))
    )
if selected_pkg.inverse_depends:
    lines.append(
        make_aligned("inverse_depends", "  ".join(selected_pkg.inverse_depends))
    )
lines.extend(
    [
        make_aligned("source", "  ".join(selected_pkg.source)),
        make_aligned("platform", selected_pkg.platform),
        make_aligned("available_functions", "  ".join(selected_pkg.available_functions)),
    ]
)

status_val = "installed" if selected_pkg.check(supress_output=True) else "[red]uninstalled"
status_line = Text()
status_line.append(f"{'status':<20}", style="cyan")
status_line.append(": ", style="white")
if selected_pkg.check(supress_output=True):
    status_line.append("installed", style="green")
else:
    status_line.append("uninstalled", style="red")
lines.append(status_line)

managed_line = Text()
managed_line.append(f"{'managed':<20}", style="cyan")
managed_line.append(": ", style="white")
if selected_pkg.name in custom_config:
    managed_line.append("yes", style="green")
else:
    managed_line.append("no", style="red")
lines.append(managed_line)

print_paged(*lines, sep="\n")
