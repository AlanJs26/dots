"""
ARCHDOTS
help: check if installed custom packages have updates available
arguments:
  - name: name
    required: false
    type: str
    nargs: "*"
    help: custom package(s) to check for updates. Leave empty for all installed custom packages
flags:
  - long: --verbose
    type: bool
    help: show script output while checking
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

import sys
from rich import print
from archdots.packages.managers import Custom

all_packages = Custom().get_packages()
packages_by_name = {pkg.name: pkg for pkg in all_packages}

names: list[str] = args.get("name") or []
if names:
    for name in names:
        if name not in packages_by_name:
            print(f'[red]unknown package "{name}"[/]')
            sys.exit(1)
    selected = [packages_by_name[n] for n in names]
else:
    selected = [
        pkg
        for pkg in all_packages
        if "check_updates" in pkg.available_functions and pkg.check(supress_output=True)
    ]

any_updates = False
verbose = bool(args.get("verbose"))

for pkg in selected:
    if "check_updates" not in pkg.available_functions:
        print(f"[yellow]{pkg.name} : no check_updates() defined[/]")
        continue
    if not pkg.check(supress_output=True):
        print(f"[yellow]{pkg.name} : not installed[/]")
        continue

    has_update = pkg.check_updates(supress_output=not verbose)
    if has_update:
        any_updates = True
        print(f"[cyan]{pkg.name}[/] : [yellow]update available[/]")
    else:
        print(f"[green]{pkg.name} : up to date[/]")

sys.exit(0 if any_updates else 1)
