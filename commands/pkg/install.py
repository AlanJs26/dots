"""
ARCHDOTS
help: install packages, independently of managed state
arguments:
    - name: package
      required: True
      type: str
      nargs: +
      help: name
flags:
    - short: -y
      long: --yes
      type: bool
      help: automatic yes to prompts
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

import sys
from rich import print
from archdots.ui.console import print_title, confirm
from archdots.packages.managers import Custom, Health
from archdots.packages.dependencies import (
    get_inverse_custom_packages_for_specs,
    split_packages_by_pm,
    split_external_dependencies,
)
from archdots.config.manager import ConfigManager

auto_yes = bool(args.get("yes"))
package_args = args["package"]

custom_pm = Custom()
health_pm = Health()
all_custom_pkgs = custom_pm.get_packages()
all_health_pkgs = health_pm.get_packages()
pkgs_by_pm = split_packages_by_pm(package_args)


def get_package_status_str(pm, pkg_name: str) -> str:
    if pm.name == custom_pm.name:
        pkg_obj = next((p for p in all_custom_pkgs if p.name == pkg_name), None)
        is_installed = pkg_obj.check(supress_output=True) if pkg_obj else False
    elif pm.name == health_pm.name:
        pkg_obj = next((p for p in all_health_pkgs if p.name == pkg_name), None)
        is_installed = pkg_obj.check(supress_output=True) if pkg_obj else False
    else:
        is_installed = pkg_name in pm.get_installed(by_user=False)
    return "[green](installed)[/]" if is_installed else "[red](not installed)[/]"


targets = [
    f"[cyan]{pm.name}:{pkg}[/] {get_package_status_str(pm, pkg)}"
    for pm, pkgs in pkgs_by_pm.items()
    for pkg in pkgs
]
dependencies: list[str] = []

external_target_specs = [
    f"{pm.name}:{pkg}"
    for pm, pkgs in pkgs_by_pm.items()
    if pm.name not in (custom_pm.name, health_pm.name)
    for pkg in pkgs
]
inverse_for_external = get_inverse_custom_packages_for_specs(
    external_target_specs, all_custom_packages=all_custom_pkgs
)
if inverse_for_external:
    existing_custom = pkgs_by_pm.setdefault(custom_pm, [])
    for inv_pkg in inverse_for_external:
        if inv_pkg.name not in existing_custom:
            existing_custom.append(inv_pkg.name)

custom_targets = pkgs_by_pm.get(custom_pm, [])
health_targets = pkgs_by_pm.get(health_pm, [])
selected_target_keys = {
    *(("custom", name) for name in custom_targets if name not in {p.name for p in inverse_for_external}),
    *(("health", name) for name in health_targets),
}

root_packages = []
if custom_targets:
    root_packages.extend(custom_pm._filter_custom_packages(custom_targets, all_custom_pkgs))
if health_targets:
    root_packages.extend(health_pm._filter_custom_packages(health_targets, all_health_pkgs))

if root_packages:
    ext_deps_by_pm, sorted_pkgs = split_external_dependencies(
        root_packages,
        all_custom_pkgs,
        all_health_packages=all_health_pkgs,
        include_inverse=True,
        external_targets=external_target_specs,
    )

    for pkg in sorted_pkgs:
        if (pkg.kind, pkg.name) not in selected_target_keys:
            if not pkg.check(supress_output=True):
                pm_obj = health_pm if pkg.kind == "health" else custom_pm
                dep_str = f"[yellow]{pkg.kind}:{pkg.name}[/] {get_package_status_str(pm_obj, pkg.name)}"
                if dep_str not in dependencies:
                    dependencies.append(dep_str)

    for pm, deps in ext_deps_by_pm.items():
        if pm.name in (custom_pm.name, health_pm.name):
            continue
        installed_deps = set(pm.get_installed(by_user=False))
        needed_deps = [dep for dep in deps if dep not in installed_deps]
        for dep in sorted(needed_deps):
            dep_str = f"[yellow]{pm.name}:{dep}[/] {get_package_status_str(pm, dep)}"
            if dep_str not in dependencies:
                dependencies.append(dep_str)

print_title(f"Target packages to install: {'  '.join(targets)}")
if dependencies:
    print_title(f"Dependencies to install: {'  '.join(dependencies)}")
else:
    print_title("No additional dependencies need to be installed")

if not auto_yes:
    if not confirm("Proceed with installation?", default=True):
        sys.exit(0)

for pm, pkgs in pkgs_by_pm.items():
    pm.install(pkgs)

# Check if target packages are present in declaration files
config = ConfigManager().load()
matching_declared: list[tuple[str, str]] = []
seen = set()

for spec in package_args:
    if ":" in spec:
        pm_name, pkg_name = spec.split(":", 1)
        for section in ("pkgs", "pkg"):
            if (
                section in config
                and isinstance(config[section], dict)
                and pm_name in config[section]
                and isinstance(config[section][pm_name], list)
                and pkg_name in config[section][pm_name]
            ):
                entry = (pm_name, pkg_name)
                if entry not in seen:
                    seen.add(entry)
                    matching_declared.append(entry)
    else:
        pkg_name = spec
        for section in ("pkgs", "pkg"):
            if section in config and isinstance(config[section], dict):
                for pm_name, declared_pkgs in config[section].items():
                    if isinstance(declared_pkgs, list) and pkg_name in declared_pkgs:
                        entry = (pm_name, pkg_name)
                        if entry not in seen:
                            seen.add(entry)
                            matching_declared.append(entry)
