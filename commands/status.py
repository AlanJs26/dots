"""
ARCHDOTS
help: overview of files and packages
flags:
  - long: --json
    type: bool
    help: output status as JSON
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

import builtins
import json
import subprocess
from rich import print
from archdots.packages.managers.health import Health
from archdots.ui.console import print_title
from archdots.packages.managers import Custom
from archdots.packages.managers.registry import get_package_managers
from archdots.packages.filters import (
    is_package_ignored,
    get_dependency_packages,
)
from archdots.config.manager import ConfigManager
from archdots.ui.progress import progress_decorator, set_progress_enabled

json_output = bool(args.get("json"))
if json_output:
    set_progress_enabled(False)

package_managers = get_package_managers()
config = ConfigManager().load()


def run(text: str):
    process = subprocess.Popen(
        text,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        stdin=subprocess.PIPE,
        shell=True,
        text=True,
        encoding="cp437",
    )
    stdout, _ = process.communicate()
    return stdout


# Fetch all data in parallel batches to avoid redundant discovery and duplicate bars
package_managers_to_check = [pm for pm in package_managers if pm.name != "health"]
# 1. Fetch raw data (for accurate pending checks) and filtered data (for counting) in parallel
from archdots.packages.status import bulk_get_installed
installed_raw_data = bulk_get_installed(package_managers_to_check, use_memo=True, by_user=False)
installed_filtered_data = bulk_get_installed(package_managers_to_check, use_memo=True, by_user=True)

# 2. Get custom packages once
custom_manager = Custom()
custom_packages_all = custom_manager.get_packages(use_memo=True, ignore_platform=True)
custom_packages_supported = custom_manager.get_packages(use_memo=True)

custom_pkg_names_all = [pkg.name for pkg in custom_packages_all]
custom_pkg_names_supported = [pkg.name for pkg in custom_packages_supported]
unsupported_custom = set(custom_pkg_names_all) - set(custom_pkg_names_supported)

managed_packages = 0
unmanaged_packages = 0
pending_packages = 0
ignored_packages = 0

dependency_map = get_dependency_packages(use_memo=True)
dependency_packages = sum(len(v) for v in dependency_map.values())

from archdots.packages.filters import _normalize_pm_list

for pm in package_managers_to_check:
    installed_raw = installed_raw_data.get(pm.name, [])
    installed_filtered = installed_filtered_data.get(pm.name, [])
    dep_set = set(dependency_map.get(pm, []))
    
    ignored_by_pm = pm.get_ignored_packages(use_memo=True)

    configured_list = _normalize_pm_list(config, "pkgs", pm.name)
    configured = set(configured_list)
    
    if pm.name == "custom":
        configured -= unsupported_custom

    # Calculate Pending
    pending_list = [p for p in configured if not pm.is_installed_in_data(p, installed_raw) and p not in ignored_by_pm]
    
    # Managed / Unmanaged (using filtered list to avoid version duplicates)
    for p in installed_filtered:
        if is_package_ignored(config, pm.name, p):
            ignored_packages += 1
            continue
        if pm.is_managed(p, configured_list):
            managed_packages += 1
        elif pm.name != "deb" and p not in dep_set: # NEVER count unmanaged for deb or dependencies
            unmanaged_packages += 1
            
    for p in pending_list:
        if is_package_ignored(config, pm.name, p):
            ignored_packages += 1
        else:
            pending_packages += 1

# Registry candidates: supported custom packages that are neither installed nor in config
custom_installed = set(installed_raw_data.get("custom", []))
custom_configured = set(_normalize_pm_list(config, "pkgs", "custom"))

registry_candidates = (
    set(custom_pkg_names_supported)
    .difference(custom_installed)
    .difference(custom_configured)
)

registry_packages = 0
for pkg in registry_candidates:
    if is_package_ignored(config, "custom", pkg):
        ignored_packages += 1
    else:
        registry_packages += 1


managed_health = set(config.get("health") or []) if isinstance(config.get("health"), list) else set()


@progress_decorator("health scripts")
def get_health_scripts():
    pkgs = Health().get_packages()
    managed = [pkg for pkg in pkgs if pkg.name in managed_health]
    registry = [pkg for pkg in pkgs if pkg.name not in managed_health]
    unconfigured = [pkg for pkg in managed if not pkg.check(supress_output=True)]
    return managed, unconfigured, registry


health_scripts, unconfigured_scripts, registry_health = get_health_scripts()

stdout = run("chezmoi managed")
managed_files = len(stdout.splitlines())

from archdots.ui.path_display import (
    normalize_display_path,
    parse_chezmoi_diff_files,
    parse_chezmoi_git_paths,
)

git_stdout = run("chezmoi git -- diff --cached --name-only")
from_git = parse_chezmoi_git_paths(git_stdout)

chezmoi_stdout = run("chezmoi diff")
from_chezmoi = parse_chezmoi_diff_files(chezmoi_stdout)

pending_files = len({normalize_display_path(p) for p in (from_git + from_chezmoi)})

configured_health = len(health_scripts) - len(unconfigured_scripts)
pending_health = len(unconfigured_scripts)

if json_output:
    payload = {
        "packages": {
            "managed": managed_packages,
            "unmanaged": unmanaged_packages,
            "pending": pending_packages,
            "dependencies": dependency_packages,
            "registry": registry_packages,
            "ignored": ignored_packages,
        },
        "files": {
            "managed": managed_files,
            "pending": pending_files,
            "unmanaged": 0,
        },
        "health": {
            "configured": configured_health,
            "pending": pending_health,
            "unmanaged": 0,
            "registry": len(registry_health),
        },
    }
    builtins.print(json.dumps(payload), flush=True)
else:
    print_title("Packages")

    def print_aligned(key, value):
        print("[cyan]{: <12}[/]: [green]{}".format(key, value))

    print_aligned("managed", managed_packages)
    print_aligned("unmanaged", unmanaged_packages)
    print_aligned("pending", pending_packages)
    print_aligned("dependencies", dependency_packages)
    print_aligned("registry", registry_packages)
    print_aligned("ignored", ignored_packages)

    print("\n[cyan]::[/] Files")
    print_aligned("managed", managed_files)
    print_aligned("pending", pending_files)

    print("\n[cyan]::[/] Health")
    print_aligned("configured", configured_health)
    print_aligned("pending", pending_health)
    print_aligned("registry", len(registry_health))
