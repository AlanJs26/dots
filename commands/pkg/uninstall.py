"""
ARCHDOTS
help: uninstall packages, independently of managed state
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
from archdots.packages.managers import Custom
from archdots.packages.dependencies import split_packages_by_pm, split_external_dependencies
from archdots.config.manager import ConfigManager

auto_yes = bool(args.get("yes"))
package_args = args["package"]

custom_pm = Custom()
all_custom_pkgs = custom_pm.get_packages()
config = ConfigManager().load()
pkgs_by_pm = split_packages_by_pm(package_args)

def get_package_status_str(pm, pkg_name: str) -> str:
    if pm.name == custom_pm.name:
        pkg_obj = next((p for p in all_custom_pkgs if p.name == pkg_name), None)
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

custom_targets = pkgs_by_pm.get(custom_pm, [])
if custom_targets:
    filtered_custom = custom_pm._filter_custom_packages(custom_targets, all_custom_pkgs)
    ext_deps_by_pm, sorted_pkgs = split_external_dependencies(filtered_custom, all_custom_pkgs)

    for pkg in sorted_pkgs[::-1]:
        if pkg.name in custom_targets:
            continue
        if (
            "pkgs" in config
            and custom_pm.name in config["pkgs"]
            and pkg.name in config["pkgs"][custom_pm.name]
        ):
            continue
        if not pkg.check(supress_output=True):
            continue
        dep_str = f"[yellow]custom:{pkg.name}[/] {get_package_status_str(custom_pm, pkg.name)}"
        if dep_str not in dependencies:
            dependencies.append(dep_str)

    for pm, deps in ext_deps_by_pm.items():
        if pm.name == custom_pm.name:
            continue
        installed_deps = set(deps).intersection(pm.get_installed(by_user=False))
        if "pkgs" in config and pm.name in config["pkgs"]:
            installed_deps = installed_deps.difference(config["pkgs"][pm.name])
        for dep in sorted(installed_deps):
            dep_str = f"[yellow]{pm.name}:{dep}[/] {get_package_status_str(pm, dep)}"
            if dep_str not in dependencies:
                dependencies.append(dep_str)

print_title(f"Target packages to uninstall: {'  '.join(targets)}")
if dependencies:
    print_title(f"Dependencies to uninstall: {'  '.join(dependencies)}")
else:
    print_title("No additional dependencies will be uninstalled")

if not auto_yes:
    if not confirm("Proceed with uninstallation?", default=True):
        sys.exit(0)

for pm, pkgs in pkgs_by_pm.items():
    pm.uninstall(pkgs)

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

if matching_declared:
    formatted_declared = "  ".join(f"{pm}:{pkg}" for pm, pkg in matching_declared)
    should_remove = auto_yes or confirm(
        f"Do you want to remove the uninstalled package(s) from declaration files ({formatted_declared})?",
        default=False,
    )
    if should_remove:
        config_mgr = ConfigManager()
        conf = config_mgr.load()
        changed = False
        for pm_name, pkg_name in matching_declared:
            for section in ("pkgs", "pkg"):
                if (
                    section in conf
                    and isinstance(conf[section], dict)
                    and pm_name in conf[section]
                    and isinstance(conf[section][pm_name], list)
                ):
                    while pkg_name in conf[section][pm_name]:
                        conf[section][pm_name].remove(pkg_name)
                        changed = True
        if changed:
            config_mgr.save(conf)
            print(f"[green]Removed declared package(s): {formatted_declared}[/]")



