"""
ARCHDOTS
help: check the status of all health scripts
arguments:
  - name: name
    required: false
    type: str
    nargs: "*"
    help: script to check. Leave empty for all
flags:
  - long: --verbose
    type: bool
    help: show all output
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

from rich import print

from archdots.config.manager import ConfigManager
from archdots.core.constants import HEALTH_FOLDER
from archdots.packages.managers.health import Health
import os

os.makedirs(HEALTH_FOLDER, exist_ok=True)
packages = Health().get_packages()

packages_by_name = {pkg.name: pkg for pkg in packages}

if args["name"]:
    for name in args["name"]:
        if name not in packages_by_name:
            print(f'unknown health script "{name}"')
            exit()
    packages = [packages_by_name[pkg_name] for pkg_name in args["name"]]
else:
    config = ConfigManager().load()
    managed_health = set(config.get("health") or []) if isinstance(config.get("health"), list) else set()
    packages = [pkg for pkg in packages if pkg.name in managed_health]

for pkg in packages:
    status = pkg.check(supress_output=(not args['verbose']))
    status_color = "[green]" if status else "[red]"
    status_suffix = "" if status else " (unconfigured)"
    print(f"{status_color}{pkg.name} : {pkg.description}{status_suffix}")


