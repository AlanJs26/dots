"""Discovery of packages, health scripts, and commands across local and external repos."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from archdots.core.constants import HEALTH_FOLDER, MODULE_PATH, PACKAGES_FOLDER
from archdots.external.manager import resolve_active_repositories
from archdots.external.models import CategoryFilter
from archdots.packages.package import Package, get_packages


BUILTIN_PACKAGES_FOLDER = str(Path(MODULE_PATH) / "builtin_registry" / "packages")
BUILTIN_HEALTH_FOLDER = str(Path(MODULE_PATH) / "builtin_registry" / "health")


def get_all_custom_packages(ignore_platform: bool = False) -> list[Package]:
    """Return custom packages from ~/.config/archdots/packages, active external repos, and builtin registry."""
    local_dir = Path(PACKAGES_FOLDER)
    packages = (
        get_packages(local_dir, ignore_platform=ignore_platform, kind="custom")
        if local_dir.is_dir()
        else []
    )
    seen: set[tuple[str | None, str]] = {(pkg.repo, pkg.name) for pkg in packages}

    for repo in resolve_active_repositories():
        if repo.status != "ok" or repo.root_path is None or repo.manifest is None:
            continue
        ext_pkg_dir = repo.root_path / "packages"
        if not ext_pkg_dir.is_dir():
            continue
        for pkg in get_packages(ext_pkg_dir, ignore_platform=ignore_platform, kind="custom"):
            if not repo.spec.packages_filter.allows_item(pkg.name):
                continue
            pkg.repo = repo.manifest.name
            key = (pkg.repo, pkg.name)
            if key in seen:
                continue
            seen.add(key)
            packages.append(pkg)

    builtin_dir = Path(BUILTIN_PACKAGES_FOLDER)
    if builtin_dir.is_dir():
        existing_names = {pkg.name for pkg in packages}
        for pkg in get_packages(builtin_dir, ignore_platform=ignore_platform, kind="custom"):
            if pkg.name in existing_names:
                continue
            existing_names.add(pkg.name)
            packages.append(pkg)

    return packages


def get_all_health_packages(ignore_platform: bool = False) -> list[Package]:
    """Return health scripts from ~/.config/archdots/health, active external repos, and builtin registry."""
    local_dir = Path(HEALTH_FOLDER)
    packages = (
        get_packages(local_dir, ignore_platform=ignore_platform, kind="health")
        if local_dir.is_dir()
        else []
    )
    seen = {pkg.name for pkg in packages}

    for repo in resolve_active_repositories():
        if repo.status != "ok" or repo.root_path is None:
            continue
        ext_health_dir = repo.root_path / "health"
        if not ext_health_dir.is_dir():
            continue
        for pkg in get_packages(ext_health_dir, ignore_platform=ignore_platform, kind="health"):
            if not repo.spec.health_filter.allows_item(pkg.name):
                continue
            if pkg.name in seen:
                continue
            seen.add(pkg.name)
            packages.append(pkg)

    builtin_dir = Path(BUILTIN_HEALTH_FOLDER)
    if builtin_dir.is_dir():
        for pkg in get_packages(builtin_dir, ignore_platform=ignore_platform, kind="health"):
            if pkg.name in seen:
                continue
            seen.add(pkg.name)
            packages.append(pkg)

    return packages


def get_external_command_roots() -> list[tuple[str, Callable[[str], bool]]]:
    """Return (commands_dir, filter_fn) pairs for active external repositories."""
    roots: list[tuple[str, Callable[[str], bool]]] = []
    for repo in resolve_active_repositories():
        if repo.status != "ok" or repo.root_path is None:
            continue
        cmd_dir = repo.root_path / "commands"
        if cmd_dir.is_dir():
            roots.append((str(cmd_dir), repo.spec.commands_filter.allows_command))
    return roots


def list_repo_commands(
    commands_dir: Path,
    cmd_filter: CategoryFilter | None = None,
) -> tuple[list[str], list[str]]:
    """Return (active_commands, excluded_commands) dotted names under commands_dir."""
    active: list[str] = []
    excluded: list[str] = []
    if not commands_dir.is_dir():
        return active, excluded

    for py_file in sorted(commands_dir.rglob("*.py")):
        if "__pycache__" in py_file.parts:
            continue
        dotted = ".".join(py_file.relative_to(commands_dir).with_suffix("").parts)
        if cmd_filter is None or cmd_filter.allows_command(dotted):
            active.append(dotted)
        else:
            excluded.append(dotted)
    return active, excluded
