"""
ARCHDOTS
help: list all health scripts
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

from rich import print

from archdots.config.manager import ConfigManager
from archdots.packages.managers.health import Health

config = ConfigManager().load()
managed_health = set(config.get("health") or []) if isinstance(config.get("health"), list) else set()

packages = Health().get_packages()

if not packages:
    print("there are any health scripts to list")
    exit()

for pkg in packages:
    state = "[green](managed)[/]" if pkg.name in managed_health else "[magenta](registry)[/]"
    print(f"[cyan]{pkg.name}[/] : {pkg.description} {state}")
