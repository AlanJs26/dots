"""
ARCHDOTS
help: sync packages
flags:
    - long: --json-stream
      type: bool
      help: emit structured progress events for UI consumers
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

import sys
from rich import print
from archdots.core.constants import MODULE_PATH
from archdots.packages.managers import PackageManager, Custom
from archdots.packages.managers.registry import get_package_managers
from archdots.packages.filters import (
    get_pending_packages,
    get_unmanaged_packages,
    is_package_ignored,
)
from archdots.config.manager import ConfigManager
from archdots.ui.console import title, warn_console, print_title
from archdots.ui.stream import (
    emit_done,
    emit_event,
    emit_phase,
    emit_progress,
    emit_prompt_confirm,
    is_stream_enabled,
    set_stream_enabled,
)
from archdots.utils.path_utils import refresh_session_path
from rich.prompt import Confirm
import importlib.util
from pathlib import Path
import os

if args.get("json_stream"):
    set_stream_enabled(True)

emit_phase("pkgs", "Checking package state...")

config = ConfigManager().load()
package_managers = get_package_managers()

if "pkgs" not in config:
    print("there is no pkgs configured", file=sys.stderr)
    exit()

packages_by_pm: dict[str, list[str]] = {
    pm.name: pm.get_installed() for pm in package_managers
}
pm_by_name: dict[str, PackageManager] = {pm.name: pm for pm in package_managers}

custom_pkg_names = [pkg.name for pkg in Custom().get_packages(use_memo=True)]
custom_pm_name = Custom().name

pending_packages = {
    pm.name: pkgs for pm, pkgs in get_pending_packages(use_memo=True).items()
}
flatten_pending_packages: list[str] = []
all_obscured_packages: list[str] = []
for pm in packages_by_pm:
    if pm not in config["pkgs"]:
        continue
    obscured_packages = set()
    if pm != custom_pm_name:
        obscured_packages = set(custom_pkg_names).intersection(config["pkgs"][pm])
        all_obscured_packages.extend(f"{pm}:{pkg}" for pkg in obscured_packages)
    flatten_pending_packages.extend(f"{pm}:{pkg}" for pkg in pending_packages[pm])

if all_obscured_packages:
    warn_console.print(
        f'the packages {", ".join(all_obscured_packages)} were obscured by custom packages with same name. Consider removing them from your config'
    )

if any(pkgs for pkgs in pending_packages.values()):
    print_title(
        f'about to install the following pending packages: [cyan]{"  ".join(flatten_pending_packages)}'
    )
    emit_prompt_confirm(
        f"Install {len(flatten_pending_packages)} pending package(s)?",
        default=True,
    )
    if Confirm.ask(title("Proceed?"), default=True):
        failed_pms: list[str] = []
        active_pms = [(pm_name, packages) for pm_name, packages in pending_packages.items() if packages]
        total_pms = len(active_pms)
        for idx, (pm_name, packages) in enumerate(active_pms, start=1):
            emit_progress(f"Installing {len(packages)} package(s) via {pm_name}...", idx, total_pms)
            print()
            if not pm_by_name[pm_name].install(packages):
                warn_console.print(f"Failed to install some packages using {pm_name}")
                failed_pms.append(pm_name)
            refresh_session_path()
        if failed_pms:
            warn_console.print(
                f"Package sync finished with errors in: {', '.join(failed_pms)}"
            )
            emit_done(success=False)
            sys.exit(1)

unmanaged_packages = [
    f"{pm.name}:{pkg}"
    for pm, pkgs in get_unmanaged_packages(use_memo=False).items()
    for pkg in pkgs
]

if unmanaged_packages:
    if is_stream_enabled():
        emit_event(
            "needs_review",
            count=len(unmanaged_packages),
            message=f"{len(unmanaged_packages)} unmanaged package(s) available for review",
        )
    elif Confirm.ask(
        title("there are unmanaged packages. Review?"), default=True  # type: ignore
    ):
        path = Path(MODULE_PATH) / "commands/pkg/review.py"
        spec = importlib.util.spec_from_file_location(os.path.basename(path), path)
        if spec and spec.loader:
            module = importlib.util.module_from_spec(spec)
            module.__dict__["args"] = {}
            spec.loader.exec_module(module)
else:

    registry_packages = set(pkg.name for pkg in Custom().get_packages(True)).difference(
        Custom().get_installed(True)
    )
    if "custom" in config["pkgs"]:
        registry_packages = registry_packages.difference(config["pkgs"]["custom"])
    registry_packages = {
        pkg
        for pkg in registry_packages
        if not is_package_ignored(config, custom_pm_name, pkg)
    }

    if registry_packages:
        warn_console.print(
            "\nFound packages that have been configured but aren't installed neither listed in config.yaml",
            "To remove this warning, delete those packages or add them to config.yaml\n",
            f'packages: {", ".join(registry_packages)}',
            sep="\n",
        )

if not any(pkgs for pkgs in pending_packages.values()) and not unmanaged_packages:
    print("[green]Already Synced")

emit_done(success=True, needs_review=bool(unmanaged_packages))


