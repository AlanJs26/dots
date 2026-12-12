import subprocess

from archdots.core.constants import PACKAGES_FOLDER
from archdots.ui.console import err_console, warn_console
from archdots.ui.progress import progress_decorator
from archdots.core.exceptions import PackageException, PackageManagerException
from archdots.packages.package import Package, get_packages
from archdots.packages.dependencies import (
    get_managed_custom_names,
    split_external_dependencies,
)
from archdots.packages.managers.base import PackageManager
from archdots.config.manager import ConfigManager
from archdots.utils.decorators import memoize
from archdots.utils.path_utils import refresh_session_path


class Custom(PackageManager):
    def __init__(self, name: str = "custom") -> None:
        super().__init__(name)

    @staticmethod
    def _filter_custom_packages(
        target_pkgs: list[str] | list[Package], all_packages: list[Package]
    ) -> list[Package]:
        if any(isinstance(pkg, Package) for pkg in target_pkgs):
            return target_pkgs  # type: ignore

        filtered_pkgs: list[Package] = []
        missing: list[str] = []
        for target in target_pkgs:
            if "/" in target:
                repo_name, pkg_name = target.split("/", 1)
                match = next(
                    (p for p in all_packages if p.repo == repo_name and p.name == pkg_name),
                    None,
                )
            else:
                match = next((p for p in all_packages if p.name == target), None)
            if match is None:
                missing.append(target)
            elif match not in filtered_pkgs:
                filtered_pkgs.append(match)

        if missing:
            raise PackageManagerException(
                "the following custom packages does not exist. Either create a PKGBUILD or remove them from config.yaml\n"
                + "  ".join(missing),
            )
        return filtered_pkgs

    @progress_decorator("custom packages")
    @memoize
    def _get_all_packages(self, use_memo=False) -> list[Package]:
        """Internal memoized method to fetch all packages once."""
        from archdots.external.discovery import get_all_custom_packages

        return get_all_custom_packages(ignore_platform=False)

    def get_packages(self, use_memo=False, ignore_platform=False) -> list[Package]:
        if ignore_platform:
            from archdots.external.discovery import get_all_custom_packages

            return get_all_custom_packages(ignore_platform=True)
        return self._get_all_packages(use_memo=use_memo)

    def get_installed(self, use_memo=False, by_user=True) -> list[str]:
        return self._get_installed_cached(use_memo)

    @progress_decorator("custom packages")
    @memoize
    def _get_installed_cached(self, use_memo=False) -> list[str]:
        custom_packages = self.get_packages(use_memo=use_memo)
        return [pkg.name for pkg in custom_packages if pkg.check(supress_output=True)]

    def install(self, packages: list[str] | list[Package], force=True) -> bool:
        if not packages:
            return True

        from archdots.packages.managers.health import Health

        if self.name == "health":
            all_health_pkgs = self.get_packages()
            all_custom_pkgs = Custom().get_packages()
            filtered_packages = self._filter_custom_packages(packages, all_health_pkgs)
        else:
            all_custom_pkgs = self.get_packages()
            all_health_pkgs = Health().get_packages()
            filtered_packages = self._filter_custom_packages(packages, all_custom_pkgs)

        ext_dependencies_by_pm, sorted_packages = split_external_dependencies(
            filtered_packages,
            all_custom_pkgs,
            all_health_packages=all_health_pkgs,
            include_inverse=True,
        )

        success = True
        failed_keys: set[str] = set()

        for pm in ext_dependencies_by_pm:
            if pm.name in ("custom", "health"):
                continue
            deps = set(ext_dependencies_by_pm[pm]).difference(pm.get_installed(by_user=False))
            if deps:
                if not pm.install(list(deps)):
                    success = False
                refresh_session_path()

        target_pkg_keys = {
            (pkg.kind, pkg.name)
            if isinstance(pkg, Package)
            else (self.name, pkg)
            for pkg in filtered_packages
        }

        managed_custom = get_managed_custom_names()
        inverse_deps_by_target: dict[str, list[str]] = {}
        for cpkg in all_custom_pkgs:
            if cpkg.name in managed_custom:
                for target_spec in cpkg.inverse_depends:
                    inverse_deps_by_target.setdefault(target_spec, []).append(
                        f"custom:{cpkg.name}"
                    )

        for package in sorted_packages:
            pkg_key = f"{package.kind}:{package.name}"
            effective_deps = list(package.depends) + inverse_deps_by_target.get(pkg_key, [])
            if any(
                (dep if ":" in dep else f"custom:{dep}") in failed_keys
                for dep in effective_deps
            ):
                warn_console.print(
                    f"Skipping '{package.name}' because a required dependency failed to install"
                )
                failed_keys.add(pkg_key)
                success = False
                continue

            pkg_force = force if (package.kind, package.name) in target_pkg_keys else False
            try:
                result = package.install(force=pkg_force)
            except PackageException as e:
                err_console.print(str(e))
                failed_keys.add(pkg_key)
                success = False
                continue

            if result is False:
                failed_keys.add(pkg_key)
                success = False

            refresh_session_path()

        return success

    def uninstall(self, packages: list[str] | list[Package]) -> bool:
        if not packages:
            return True

        config = ConfigManager().load()
        from archdots.packages.managers.health import Health

        if self.name == "health":
            all_health_pkgs = self.get_packages()
            all_custom_pkgs = Custom().get_packages()
            filtered_packages = self._filter_custom_packages(packages, all_health_pkgs)
        else:
            all_custom_pkgs = self.get_packages()
            all_health_pkgs = Health().get_packages()
            filtered_packages = self._filter_custom_packages(packages, all_custom_pkgs)

        ext_dependencies_by_pm, sorted_packages = split_external_dependencies(
            filtered_packages,
            all_custom_pkgs,
            all_health_packages=all_health_pkgs,
            include_inverse=False,
        )

        error_happened = False

        for package in sorted_packages[::-1]:
            if (
                package not in filtered_packages
                and "pkgs" in config
                and package.kind in config["pkgs"]
                and package.name in config["pkgs"][package.kind]
                or not package.check(True)
            ):
                continue
            if package.uninstall() is False:
                error_happened = True

        for pm in ext_dependencies_by_pm:
            if pm.name in ("custom", "health"):
                continue

            deps = list(set(ext_dependencies_by_pm[pm]).intersection(pm.get_installed(by_user=False)))

            if "pkgs" in config and pm.name in config["pkgs"]:
                pm_managed_pkgs = config["pkgs"][pm.name]
                deps = list(set(deps).difference(pm_managed_pkgs))

                if pm.name == "pacman":
                    for dep in deps.copy():
                        process = subprocess.Popen(
                            f"LC_ALL=en_US pacman -Qii {dep}|grep 'Required By'",
                            stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL,
                            stdin=subprocess.PIPE,
                            shell=True,
                            text=True,
                        )
                        if not process.stdout:
                            continue
                        stdout = process.stdout.read()
                        required_by = stdout.split(":")
                        if len(required_by) != 2:
                            continue
                        required_by = [item.strip() for item in required_by[1].split("  ")]

                        if set(required_by).intersection(pm_managed_pkgs):
                            deps.remove(dep)

            if deps:
                error_happened = not pm.uninstall(deps) or error_happened

        return not error_happened

    def check_packages(self, packages: list[Package]) -> dict[Package, bool]:
        return {package: package.check() for package in packages}

    def is_installed(self, package: str, use_memo: bool = False) -> bool:
        if "/" in package:
            repo_name, pkg_name = package.split("/", 1)
            pkg = next(
                (p for p in self.get_packages(use_memo=use_memo) if p.repo == repo_name and p.name == pkg_name),
                None,
            )
            return pkg.check(supress_output=True) if pkg else False
        return package in self.get_installed(use_memo, by_user=False)

    def is_installed_in_data(self, package: str, installed_data: list[str]) -> bool:
        pkg_name = package.split("/", 1)[1] if "/" in package else package
        return pkg_name in installed_data

    def is_managed(self, installed_pkg: str, configured_pkgs: list[str]) -> bool:
        if installed_pkg in configured_pkgs:
            return True
        return any(
            "/" in cfg and cfg.split("/", 1)[1] == installed_pkg
            for cfg in configured_pkgs
        )

    def is_available(self) -> bool:
        return True
