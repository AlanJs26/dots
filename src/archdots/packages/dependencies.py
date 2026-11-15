"""Package dependency resolution and management."""

from itertools import chain, groupby
from typing import Iterable

from archdots.core.exceptions import PackageException
from archdots.packages.package import Package
from archdots.packages.managers.base import PackageManager
from archdots.packages.managers.registry import get_package_managers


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


def split_external_dependencies(
    packages: list[Package], all_packages: list[Package]
) -> tuple[dict[PackageManager, list[str]], list[Package]]:
    """Split dependencies by manager and sort package install order."""

    pkg_dict = {package.name: package for package in all_packages}

    # Recursively resolve all local dependencies (transitive closure)
    resolved_packages: list[Package] = []
    visited: set[str] = set()
    visiting: set[str] = set()

    def visit(pkg: Package, traceback: list[str]) -> None:
        if pkg.name in visiting:
            raise PackageException(
                f"circular dependency detected: {' → '.join(traceback + [pkg.name])}"
            )
        if pkg.name in visited:
            return

        visiting.add(pkg.name)
        for dep in pkg.depends:
            parts = dep.split(":", 1)
            pm_name, dep_name = parts if len(parts) == 2 else ("custom", parts[0])
            if pm_name == "custom" and dep_name in pkg_dict:
                visit(pkg_dict[dep_name], traceback + [pkg.name])

        visiting.remove(pkg.name)
        visited.add(pkg.name)
        resolved_packages.append(pkg)

    for package in packages:
        if package.name not in visited:
            visit(package, [])

    sorted_packages = resolved_packages
    external_dependencies = _get_external_dependencies(sorted_packages)
    ext_dependencies_by_pm = split_packages_by_pm(external_dependencies)

    return ext_dependencies_by_pm, sorted_packages


def _get_external_dependencies(packages: list[Package]) -> list[str]:
    packages_names = [package.name for package in packages]

    def filter_external_packages(depends: list[str]) -> Iterable[str]:
        for dep in depends:
            parts = dep.split(":", 1)
            pm_name, dep_name = parts if len(parts) == 2 else ("custom", parts[0])
            if pm_name == "custom" and dep_name in packages_names:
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


def are_custom_packages_valid(packages: list[Package]):
    split_external_dependencies(packages, packages)
    return True
