"""Package dependency resolution and management."""

from collections import defaultdict
from typing import Iterable

from archdots.core.exceptions import PackageException, SettingsException
from archdots.packages.package import Package
from archdots.packages.managers.base import PackageManager
from archdots.packages.managers.registry import get_package_managers


def get_managed_custom_names(config: dict | None = None) -> set[str]:
    """Return the set of custom package names marked as managed in config.yaml."""
    if config is None:
        from archdots.config.manager import ConfigManager

        try:
            config = ConfigManager().load()
        except (OSError, SettingsException):
            return set()

    pkgs = config.get("pkgs")
    if not isinstance(pkgs, dict):
        return set()
    custom_pkgs = pkgs.get("custom")
    if not isinstance(custom_pkgs, list):
        return set()
    return {pkg for pkg in custom_pkgs if isinstance(pkg, str)}


def split_packages_by_pm(packages: list[str]) -> dict[PackageManager, list[str]]:
    pkgs_by_pm: dict[PackageManager, list[str]] = {}
    normalized = [name if ":" in name else f"custom:{name}" for name in packages]

    package_managers = get_package_managers()
    for name in normalized:
        parts = name.split(":", 1)
        if len(parts) != 2:
            continue
        package_manager_name, pkg_name = parts
        pm = next((p for p in package_managers if p.name == package_manager_name), None)
        if pm:
            if pm not in pkgs_by_pm:
                pkgs_by_pm[pm] = []
            pkgs_by_pm[pm].append(pkg_name)

    return pkgs_by_pm


def get_inverse_custom_packages_for_specs(
    specs: Iterable[str],
    all_custom_packages: list[Package] | None = None,
    managed_custom_names: set[str] | None = None,
) -> list[Package]:
    """Return managed custom packages triggered via inverse_depends for given target specs."""
    spec_set = {spec if ":" in spec else f"custom:{spec}" for spec in specs}
    if not spec_set:
        return []

    if all_custom_packages is None:
        from archdots.packages.managers.custom import Custom

        all_custom_packages = Custom().get_packages(use_memo=True)

    managed_names = (
        managed_custom_names
        if managed_custom_names is not None
        else get_managed_custom_names()
    )

    matched: list[Package] = []
    seen: set[str] = set()
    for pkg in all_custom_packages:
        if pkg.kind != "custom" or pkg.name not in managed_names or pkg.name in seen:
            continue
        if any(target in spec_set for target in pkg.inverse_depends):
            seen.add(pkg.name)
            matched.append(pkg)
    return matched


def split_external_dependencies(
    packages: list[Package],
    all_packages: list[Package],
    all_health_packages: list[Package] | None = None,
    include_inverse: bool = False,
    managed_custom_names: set[str] | None = None,
    external_targets: Iterable[str] | None = None,
) -> tuple[dict[PackageManager, list[str]], list[Package]]:
    """Split dependencies by manager and sort package install order."""
    if all_health_packages is None:
        from archdots.packages.managers.health import Health

        all_health_packages = Health().get_packages(use_memo=True)

    local_nodes: dict[str, Package] = {}
    for package in all_packages:
        local_nodes.setdefault(f"{package.kind}:{package.name}", package)
        if package.repo:
            local_nodes[f"{package.kind}:{package.repo}/{package.name}"] = package
    for health_pkg in all_health_packages:
        local_nodes.setdefault(f"health:{health_pkg.name}", health_pkg)
    for package in packages:
        local_nodes.setdefault(f"{package.kind}:{package.name}", package)
        if package.repo:
            local_nodes.setdefault(f"{package.kind}:{package.repo}/{package.name}", package)

    inverse_map: dict[str, list[Package]] = defaultdict(list)
    if include_inverse:
        managed_names = (
            managed_custom_names
            if managed_custom_names is not None
            else get_managed_custom_names()
        )
        for pkg in local_nodes.values():
            if pkg.kind == "custom" and pkg.name in managed_names:
                for target_spec in pkg.inverse_depends:
                    inverse_map[target_spec].append(pkg)

    resolved_packages: list[Package] = []
    visited: set[str] = set()
    visiting: set[str] = set()

    def visit(pkg: Package, traceback: list[str]) -> None:
        node_key = f"{pkg.kind}:{pkg.name}"
        if node_key in visiting:
            raise PackageException(
                f"circular dependency detected: {' → '.join(traceback + [node_key])}"
            )
        if node_key in visited:
            return

        visiting.add(node_key)
        effective_deps = list(pkg.depends)
        if include_inverse:
            effective_deps.extend(
                f"custom:{inv.name}" for inv in inverse_map.get(node_key, [])
            )

        for dep in effective_deps:
            parts = dep.split(":", 1)
            pm_name, dep_name = parts if len(parts) == 2 else ("custom", parts[0])
            dep_key = f"{pm_name}:{dep_name}"
            if pm_name in ("custom", "health"):
                if dep_key not in local_nodes:
                    kind_label = "health script" if pm_name == "health" else "custom package"
                    raise PackageException(
                        f"missing {kind_label} dependency '{dep_name}' required by '{pkg.name}'",
                        pkg,
                    )
                visit(local_nodes[dep_key], traceback + [node_key])

        visiting.remove(node_key)
        visited.add(node_key)
        resolved_packages.append(pkg)

    for package in packages:
        if f"{package.kind}:{package.name}" not in visited:
            visit(package, [])

    if include_inverse and inverse_map:
        active_external = set(external_targets or [])
        while True:
            for pkg in resolved_packages:
                for dep in pkg.depends:
                    pm_name = dep.split(":", 1)[0] if ":" in dep else "custom"
                    if pm_name not in ("custom", "health"):
                        active_external.add(dep)

            pending_inverse: list[Package] = []
            for ext_spec in sorted(active_external):
                for inv_pkg in inverse_map.get(ext_spec, []):
                    inv_key = f"{inv_pkg.kind}:{inv_pkg.name}"
                    if inv_key not in visited:
                        pending_inverse.append(inv_pkg)

            if not pending_inverse:
                break

            for inv_pkg in pending_inverse:
                if f"{inv_pkg.kind}:{inv_pkg.name}" not in visited:
                    visit(inv_pkg, [])

    sorted_packages = resolved_packages
    external_dependencies = _get_external_dependencies(sorted_packages)
    ext_dependencies_by_pm = split_packages_by_pm(external_dependencies)

    return ext_dependencies_by_pm, sorted_packages


def _get_external_dependencies(packages: list[Package]) -> list[str]:
    local_keys = {f"{package.kind}:{package.name}" for package in packages}

    def filter_external_packages(depends: list[str]) -> Iterable[str]:
        for dep in depends:
            parts = dep.split(":", 1)
            pm_name, dep_name = parts if len(parts) == 2 else ("custom", parts[0])
            if pm_name in ("custom", "health") and f"{pm_name}:{dep_name}" in local_keys:
                continue
            yield dep

    pm_names = [pm.name for pm in get_package_managers()]

    dependencies: list[str] = []
    for package in packages:
        external_dependencies = filter_external_packages(package.depends)
        for dep in external_dependencies:
            if ":" not in dep:
                raise PackageException(
                    f'''invalid dependency of "{package.name}": "{dep}"
                    {dep} is not a custom package
                    missing package_manager especifier. i.e. "package_manager:{dep}"
                    valid package_managers: {', '.join('"' + n + '"' for n in pm_names)}'''
                )
            pm_name = dep.split(":", 1)[0]
            if pm_name not in pm_names:
                raise PackageException(
                    f'''invalid package manager of "{dep}": "{pm_name}"
                    valid package_managers: {', '.join('"' + n + '"' for n in pm_names)}'''
                )
            dependencies.append(dep)

    return dependencies


def are_custom_packages_valid(
    packages: list[Package],
    all_health_packages: list[Package] | None = None,
):
    split_external_dependencies(
        packages,
        packages,
        all_health_packages=all_health_packages,
        include_inverse=True,
    )
    return True
