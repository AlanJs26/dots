"""
ARCHDOTS
help: configure health scripts
arguments:
  - name: name
    required: false
    type: str
    nargs: "*"
    help: script to configure
flags:
    - long: --force
      type: bool
      help: force configuration
    - long: --unconfigure
      type: str
      nargs: +
      help: unconfigure one or more scripts
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

from operator import xor
from rich import print

from archdots.config.manager import ConfigManager
from archdots.ui.console import print_title
from archdots.packages.managers import Health

config = ConfigManager().load()
managed_health = set(config.get("health") or []) if isinstance(config.get("health"), list) else set()

health_pm = Health()
health_scripts = health_pm.get_packages()
if not args["name"] and not args["unconfigure"]:
    health_scripts = [pkg for pkg in health_scripts if pkg.name in managed_health]

all_packages = [
    pkg
    for pkg in health_scripts
    if not (xor(bool(args["unconfigure"]), bool(pkg.check(supress_output=True))))
    or args["force"]
]

packages_by_name = {pkg.name: pkg for pkg in all_packages}

if args["unconfigure"]:
    for name in args["unconfigure"]:
        if name not in packages_by_name:
            print(f'unknown health script "{name}" or already not configured')
            exit()
    selected_packages = [
        packages_by_name[pkg_name] for pkg_name in args["name"] + args["unconfigure"]
    ]
elif args["name"]:
    for name in args["name"]:
        if name not in packages_by_name:
            print(f'unknown health script "{name}" or already configured')
            exit()
    selected_packages = [
        packages_by_name[pkg_name] for pkg_name in args["name"]
    ]
else:
    selected_packages = all_packages


if not all_packages:
    if not health_scripts:
        print("[yellow]there are any health scripts to configure")
    else:
        print("[green]all health scripts are configured!")
    exit()

if args["unconfigure"]:
    for pkg in selected_packages:
        print_title(f'Unconfiguring "{pkg.name}"')
        if not pkg.uninstall():
            print_title(f'Failed to unconfigure "{pkg.name}', color="red")
else:
    if not health_pm.install([pkg.name for pkg in selected_packages], force=True):
        print_title("Failed to configure one or more health scripts", color="red")
