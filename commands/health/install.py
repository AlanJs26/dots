"""
ARCHDOTS
help: install (configure) one or more health scripts
arguments:
  - name: name
    required: false
    type: str
    nargs: "*"
    help: health script name(s) to install
flags:
  - short: -y
    long: --yes
    type: bool
    help: automatic yes to prompts
  - long: --force
    type: bool
    help: force execution even if already configured
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

import sys
from rich import print
from archdots.ui.console import print_title, confirm
from archdots.ui.prompts import PromptSession
from archdots.packages.managers import Custom, Health
from archdots.packages.dependencies import split_external_dependencies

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
    session = PromptSession(auto_yes=auto_yes)
    selected = session.checkbox(
        message="Choose health scripts to install",
        choices=all_health,
        to_str=lambda pkg: pkg.name,
    )
    if not selected:
        sys.exit(0)

custom_pm = Custom()
all_custom = custom_pm.get_packages()
ext_deps_by_pm, sorted_pkgs = split_external_dependencies(
    selected,
    all_custom,
    all_health_packages=all_health,
    include_inverse=True,
)

selected_keys = {(pkg.kind, pkg.name) for pkg in selected}

targets = [
    f"[cyan]health:{pkg.name}[/] "
    + ("[green](configured)[/]" if pkg.check(supress_output=True) else "[red](unconfigured)[/]")
    for pkg in selected
]

dependencies: list[str] = []
for pkg in sorted_pkgs:
    if (pkg.kind, pkg.name) in selected_keys:
        continue
    if not pkg.check(supress_output=True):
        dep_str = f"[yellow]{pkg.kind}:{pkg.name}[/] [red](not installed)[/]"
        if dep_str not in dependencies:
            dependencies.append(dep_str)

for pm, deps in ext_deps_by_pm.items():
    if pm.name in ("custom", "health"):
        continue
    installed_deps = set(pm.get_installed(by_user=False))
    for dep in sorted(d for d in deps if d not in installed_deps):
        dep_str = f"[yellow]{pm.name}:{dep}[/] [red](not installed)[/]"
        if dep_str not in dependencies:
            dependencies.append(dep_str)

print_title(f"Target health scripts to configure: {'  '.join(targets)}")
if dependencies:
    print_title(f"Dependencies to install: {'  '.join(dependencies)}")
else:
    print_title("No additional dependencies need to be installed")

if not auto_yes:
    if not confirm("Proceed with configuration?", default=True):
        sys.exit(0)

if not health_pm.install([pkg.name for pkg in selected], force=force):
    sys.exit(1)
