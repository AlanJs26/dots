"""
ARCHDOTS
help: list all health scripts
flags:
  - short: -s
    long: --state
    type: str
    choices: [managed, registry, all]
    default: managed
    help: "health script state to list (default: managed)"
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

from rich import print

from archdots.config.manager import ConfigManager
from archdots.packages.managers.health import Health

state_filter = args.get("state") or "managed"

config = ConfigManager().load()
managed_health = set(config.get("health") or []) if isinstance(config.get("health"), list) else set()

packages = Health().get_packages()

if state_filter == "managed":
    packages = [pkg for pkg in packages if pkg.name in managed_health]
elif state_filter == "registry":
    packages = [pkg for pkg in packages if pkg.name not in managed_health]

if not packages:
    print("there are no health scripts to list")
    exit()

for pkg in packages:
    state = "[green](managed)[/]" if pkg.name in managed_health else "[magenta](registry)[/]"
    print(f"[cyan]{pkg.name}[/] : {pkg.description} {state}")
