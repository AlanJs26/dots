"""
ARCHDOTS
help: uninstall (unconfigure) one or more health scripts
arguments:
  - name: name
    required: false
    type: str
    nargs: "*"
    help: health script name(s) to uninstall
flags:
  - short: -y
    long: --yes
    type: bool
    help: automatic yes to prompts
  - long: --force
    type: bool
    help: force unconfiguration even if check reports unconfigured
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

import sys
from rich import print
from archdots.core.exceptions import PackageException
from archdots.ui.console import err_console, print_title, confirm
from archdots.ui.prompts import PromptSession
from archdots.packages.managers import Health

auto_yes = bool(args.get("yes"))
force = bool(args.get("force"))
names: list[str] = args.get("name") or []

health_pm = Health()
all_health = health_pm.get_packages()
if not all_health:
    print("[yellow]No health scripts found[/]")
    sys.exit(0)

by_name = {pkg.name: pkg for pkg in all_health}

if names:
    for name in names:
        if name not in by_name:
            print(f'[red]unknown health script "{name}"[/]')
            sys.exit(1)
    selected = [by_name[name] for name in names]
else:
    configured = [pkg for pkg in all_health if pkg.check(supress_output=True)]
    choices = configured if configured else all_health
    session = PromptSession(auto_yes=auto_yes)
    selected = session.checkbox(
        message="Choose health scripts to uninstall",
        choices=choices,
        to_str=lambda pkg: pkg.name,
    )
    if not selected:
        sys.exit(0)

targets = [
    f"[cyan]health:{pkg.name}[/] "
    + ("[green](configured)[/]" if pkg.check(supress_output=True) else "[red](unconfigured)[/]")
    for pkg in selected
]
print_title(f"Target health scripts to unconfigure: {'  '.join(targets)}")

if not auto_yes:
    if not confirm("Proceed with unconfiguration?", default=True):
        sys.exit(0)

had_error = False
for pkg in selected:
    print_title(f'Unconfiguring "{pkg.name}"')
    try:
        if pkg.uninstall(force=force) is False:
            had_error = True
    except PackageException as e:
        err_console.print(str(e))
        had_error = True

if had_error:
    sys.exit(1)
