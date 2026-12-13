"""Unit tests for Phase 2 dependency graph and health script integration."""

from __future__ import annotations

import importlib.util
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from archdots.core.exceptions import PackageException
from archdots.packages.dependencies import (
    get_inverse_custom_packages_for_specs,
    split_external_dependencies,
)
from archdots.packages.filters import (
    get_dependency_packages,
    get_managed_packages,
    get_unmanaged_packages,
)
from archdots.packages.managers.base import PackageManager
from archdots.packages.managers.custom import Custom
from archdots.packages.managers.health import Health
from archdots.packages.package import Package, package_from_path


class FakePM(PackageManager):
    def __init__(self, name: str, installed: list[str] | None = None, auto: list[str] | None = None) -> None:
        super().__init__(name)
        self._installed = list(installed or [])
        self._auto = list(auto or [])
        self.install_calls: list[list[str]] = []

    def install(self, packages: list[str], force: bool = False) -> bool:
        self.install_calls.append(list(packages))
        for p in packages:
            if p not in self._installed:
                self._installed.append(p)
        return True

    def uninstall(self, packages: list[str]) -> bool:
        self._installed = [p for p in self._installed if p not in packages]
        return True

    def is_available(self) -> bool:
        return True

    def get_installed(self, use_memo: bool = False, by_user: bool = True) -> list[str]:
        return list(self._installed)

    def get_auto_installed(self, use_memo: bool = False) -> list[str]:
        return list(self._auto)


def _make_fake_pm(name: str, installed: list[str] | None = None, auto: list[str] | None = None) -> FakePM:
    pm_cls = type(f"FakePM_{name}", (FakePM,), {})
    return pm_cls(name, installed=installed, auto=auto)


def _make_pkg(
    name: str,
    *,
    kind: str = "custom",
    depends: list[str] | None = None,
    side_effect_packages: list[str] | None = None,
    inverse_depends: list[str] | None = None,
) -> Package:
    return Package(
        name=name,
        description=f"{name} description",
        url="https://example.com",
        depends=depends or [],
        source=[],
        pkgbuild=f"/tmp/{kind}/{name}/PKGBUILD",
        available_functions=["check", "install", "uninstall"],
        side_effect_packages=side_effect_packages or [],
        inverse_depends=inverse_depends or [],
        kind=kind,
    )


class TestPhase2(unittest.TestCase):
    def test_health_script_as_package_dependency_topological_order(self) -> None:
        fake_apt = _make_fake_pm("apt", installed=[])
        call_log: list[str] = []

        orig_apt_install = fake_apt.install

        def tracked_apt_install(packages, force=False):
            call_log.append(f"apt.install:{','.join(packages)}")
            return orig_apt_install(packages, force=force)

        fake_apt.install = tracked_apt_install

        rustup_health = _make_pkg("rustup", kind="health", depends=["apt:rustup"])
        typst_pkg = _make_pkg("typst", kind="custom", depends=["health:rustup"])

        rustup_health.install = MagicMock(
            side_effect=lambda **kwargs: call_log.append("health:rustup.install") or True
        )
        typst_pkg.install = MagicMock(
            side_effect=lambda **kwargs: call_log.append("custom:typst.install") or True
        )

        with patch(
            "archdots.packages.dependencies.get_package_managers",
            return_value=[fake_apt, Custom(), Health()],
        ):
            ext_deps, sorted_pkgs = split_external_dependencies(
                [typst_pkg],
                [typst_pkg],
                all_health_packages=[rustup_health],
            )
            self.assertEqual(ext_deps, {fake_apt: ["rustup"]})
            self.assertEqual(
                [(p.kind, p.name) for p in sorted_pkgs],
                [("health", "rustup"), ("custom", "typst")],
            )

            with patch.object(Custom, "get_packages", return_value=[typst_pkg]), patch.object(
                Health, "get_packages", return_value=[rustup_health]
            ), patch("archdots.packages.managers.custom.get_managed_custom_names", return_value=set()), patch(
                "archdots.packages.managers.custom.refresh_session_path"
            ):
                ok = Custom().install(["typst"])

        self.assertTrue(ok)
        self.assertEqual(
            call_log,
            ["apt.install:rustup", "health:rustup.install", "custom:typst.install"],
        )

        # Mixed cycle detection: custom:a -> health:b -> custom:a
        pkg_a = _make_pkg("a", kind="custom", depends=["health:b"])
        health_b = _make_pkg("b", kind="health", depends=["custom:a"])
        with self.assertRaises(PackageException) as ctx:
            split_external_dependencies([pkg_a], [pkg_a], all_health_packages=[health_b])
        self.assertIn("circular dependency", str(ctx.exception))

    def test_health_install_and_uninstall_commands(self) -> None:
        repo_root = Path(__file__).resolve().parents[2]
        help_res = subprocess.run(
            ["uv", "run", "runner.py", "health", "--help"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(help_res.returncode, 0, help_res.stderr)
        self.assertIn("install", help_res.stdout)
        self.assertIn("uninstall", help_res.stdout)

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            health_dir = tmp / "health"
            script_dir = health_dir / "marker-test"
            script_dir.mkdir(parents=True)
            marker = tmp / "marker_ok"

            (script_dir / "PKGBUILD").write_text(
                'description="Marker test"\n'
                'url=""\n'
                "depends=()\n"
                "source=()\n\n"
                f'check() {{\n  test -f "{marker}"\n}}\n\n'
                f'install() {{\n  touch "{marker}"\n}}\n\n'
                f'uninstall() {{\n  rm -f "{marker}"\n}}\n',
                encoding="utf-8",
            )

            health_pm = Health()
            real_get_packages = lambda ignore_platform=False, use_memo=False: [
                package_from_path(script_dir, kind="health")
            ]

            def exec_cmd(cmd_file: Path, cmd_args: dict) -> None:
                spec = importlib.util.spec_from_file_location(cmd_file.stem, cmd_file)
                assert spec and spec.loader
                module = importlib.util.module_from_spec(spec)
                module.__dict__["args"] = cmd_args
                spec.loader.exec_module(module)

            with patch.object(Health, "get_packages", side_effect=real_get_packages), patch.object(
                Custom, "get_packages", return_value=[]
            ), patch(
                "archdots.packages.dependencies.get_managed_custom_names",
                return_value=set(),
            ), patch(
                "archdots.packages.managers.custom.get_managed_custom_names",
                return_value=set(),
            ):
                exec_cmd(
                    repo_root / "commands" / "health" / "install.py",
                    {"name": ["marker-test"], "yes": True, "force": False},
                )
                self.assertTrue(marker.is_file())

                exec_cmd(
                    repo_root / "commands" / "health" / "uninstall.py",
                    {"name": ["marker-test"], "yes": True, "force": False},
                )
                self.assertFalse(marker.exists())

    def test_side_effect_packages_counted_as_deps_unless_managed(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            pkg_dir = Path(tmpdir) / "my-bundle"
            pkg_dir.mkdir()
            (pkg_dir / "PKGBUILD").write_text(
                'description="Bundle"\n'
                'url="https://example.com"\n'
                "depends=()\n"
                'side_effect_packages=("apt:ripgrep")\n'
                'linux_side_effect_packages=("uv:ruff")\n'
                "source=()\n\n"
                "check() {\n  true\n}\n"
                "install() {\n  true\n}\n"
                "uninstall() {\n  true\n}\n",
                encoding="utf-8",
            )
            bundle_pkg = package_from_path(pkg_dir)
            self.assertEqual(bundle_pkg.side_effect_packages, ["apt:ripgrep", "uv:ruff"])

            fake_apt = _make_fake_pm("apt", installed=["ripgrep", "htop"])
            fake_uv = _make_fake_pm("uv", installed=["ruff"])
            custom_pm = Custom()
            health_pm = Health()

            bundle_pkg.check = MagicMock(return_value=True)

            config_unmanaged = {"pkgs": {"custom": ["my-bundle"]}}
            config_managed = {"pkgs": {"custom": ["my-bundle"], "apt": ["ripgrep"]}}

            with patch(
                "archdots.packages.filters.get_package_managers",
                return_value=[fake_apt, fake_uv, custom_pm, health_pm],
            ), patch(
                "archdots.packages.dependencies.get_package_managers",
                return_value=[fake_apt, fake_uv, custom_pm, health_pm],
            ), patch.object(
                Custom, "get_packages", return_value=[bundle_pkg]
            ), patch.object(
                Custom, "get_installed", return_value=["my-bundle"]
            ), patch.object(
                Health, "get_packages", return_value=[]
            ):
                with patch(
                    "archdots.packages.filters.ConfigManager"
                ) as mock_cfg_cls:
                    mock_cfg_cls.return_value.load.return_value = config_unmanaged
                    deps = get_dependency_packages(use_memo=False)
                    unmanaged = get_unmanaged_packages(use_memo=False)

                self.assertEqual(deps[fake_apt], ["ripgrep"])
                self.assertEqual(deps[fake_uv], ["ruff"])
                self.assertEqual(unmanaged[fake_apt], ["htop"])
                self.assertEqual(unmanaged[fake_uv], [])

                with patch(
                    "archdots.packages.filters.ConfigManager"
                ) as mock_cfg_cls:
                    mock_cfg_cls.return_value.load.return_value = config_managed
                    deps_after = get_dependency_packages(use_memo=False)
                    managed_after = get_managed_packages(use_memo=False)

                self.assertEqual(deps_after[fake_apt], [])
                self.assertEqual(managed_after[fake_apt], ["ripgrep"])

    def test_inverse_depends_only_when_managed_and_installing(self) -> None:
        base_app = _make_pkg("base-app")
        wrapper_app = _make_pkg("wrapper-app", depends=["custom:base-app"])
        plugin_a = _make_pkg("plugin-a", inverse_depends=["custom:base-app"])
        plugin_ext = _make_pkg("plugin-ext", inverse_depends=["apt:neovim"])
        all_custom = [base_app, wrapper_app, plugin_a, plugin_ext]

        fake_apt = _make_fake_pm("apt")
        with patch(
            "archdots.packages.dependencies.get_package_managers",
            return_value=[fake_apt, Custom(), Health()],
        ):
            # A) Not managed -> inverse_depends ignored
            _, sorted_unmanaged = split_external_dependencies(
                [base_app],
                all_custom,
                all_health_packages=[],
                include_inverse=True,
                managed_custom_names=set(),
            )
            self.assertEqual([p.name for p in sorted_unmanaged], ["base-app"])

            # B) Managed -> direct and indirect installation pulls plugin-a
            _, sorted_direct = split_external_dependencies(
                [base_app],
                all_custom,
                all_health_packages=[],
                include_inverse=True,
                managed_custom_names={"plugin-a"},
            )
            self.assertEqual([p.name for p in sorted_direct], ["plugin-a", "base-app"])

            _, sorted_indirect = split_external_dependencies(
                [wrapper_app],
                all_custom,
                all_health_packages=[],
                include_inverse=True,
                managed_custom_names={"plugin-a"},
            )
            self.assertEqual(
                [p.name for p in sorted_indirect],
                ["plugin-a", "base-app", "wrapper-app"],
            )

            # C) External target apt:neovim triggers managed plugin-ext
            triggered = get_inverse_custom_packages_for_specs(
                ["apt:neovim"],
                all_custom_packages=all_custom,
                managed_custom_names={"plugin-ext"},
            )
            self.assertEqual([p.name for p in triggered], ["plugin-ext"])

            neovim_user = _make_pkg("neovim-user", depends=["apt:neovim"])
            _, sorted_ext = split_external_dependencies(
                [neovim_user],
                [*all_custom, neovim_user],
                all_health_packages=[],
                include_inverse=True,
                managed_custom_names={"plugin-ext"},
            )
            self.assertEqual([p.name for p in sorted_ext], ["neovim-user", "plugin-ext"])

            # D) Uninstall (include_inverse=False) does not pull plugin-a
            _, sorted_uninstall = split_external_dependencies(
                [base_app],
                all_custom,
                all_health_packages=[],
                include_inverse=False,
                managed_custom_names={"plugin-a"},
            )
            self.assertEqual([p.name for p in sorted_uninstall], ["base-app"])


class AurAndAptHelperTests(unittest.TestCase):
    def test_aur_source_resolves_links_and_delegates(self) -> None:
        from archdots.packages.sources import AurSource, fetch_sources

        fake_html = b"""
        <html><body>
          <ul id="pkgsrcslist">
            <li><a href="https://edgedl.me.gvt1.com/edgedl/release/Antigravity-x86_64.tar.gz">Antigravity-x86_64.tar.gz</a></li>
            <li><a href="/cgit/aur.git/plain/antigravity.desktop?h=antigravity">antigravity.desktop</a></li>
          </ul>
        </body></html>
        """

        class _FakeResp:
            def __init__(self, payload: bytes) -> None:
                self._payload = payload

            def read(self) -> bytes:
                return self._payload

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        pkg = _make_pkg("antigravity")
        pkg.source = [
            r"aur://antigravity/.+x86_64\.tar\.gz$",
            r"aur://antigravity/antigravity\.desktop",
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            pkg.get_cache_folder = lambda: tmpdir

            with (
                patch("urllib.request.urlopen", return_value=_FakeResp(fake_html)),
                patch("archdots.packages.sources.TarGzSource.fetch", return_value=f"{tmpdir}/extracted") as mock_tar,
                patch("archdots.packages.sources.DirectDownloadSource.fetch", return_value=f"{tmpdir}/antigravity.desktop") as mock_direct,
            ):
                resolved_tar = AurSource.resolve_url(pkg.source[0], pkg)
                resolved_desktop = AurSource.resolve_url(pkg.source[1], pkg)
                self.assertEqual(
                    resolved_tar,
                    "https://edgedl.me.gvt1.com/edgedl/release/Antigravity-x86_64.tar.gz",
                )
                self.assertEqual(
                    resolved_desktop,
                    "https://aur.archlinux.org/cgit/aur.git/plain/antigravity.desktop?h=antigravity",
                )

                paths = fetch_sources(pkg)
                self.assertEqual(paths, [f"{tmpdir}/extracted", f"{tmpdir}/antigravity.desktop"])
                mock_tar.assert_called_once()
                mock_direct.assert_called_once()

    def test_generated_scripts_include_has_apt_updates(self) -> None:
        from archdots.packages.lifecycle import run_pkgbuild_function

        class _FakeProc:
            returncode = 0

            def communicate(self):
                return (None, None)

            def wait(self) -> int:
                return 0

        with tempfile.TemporaryDirectory() as tmpdir:
            pkg_dir = Path(tmpdir) / "apt-check-pkg"
            pkg_dir.mkdir()
            cache_dir = Path(tmpdir) / "cache"
            cache_dir.mkdir()
            (pkg_dir / "PKGBUILD").write_text(
                'description="Test"\n'
                'url="https://example.com"\n'
                "depends=()\n"
                "source=()\n\n"
                "check() { true; }\n"
                "install() { true; }\n"
                "uninstall() { true; }\n"
                "check_updates() { has_apt_updates code; }\n"
                "check_updates_powershell() { has_apt_updates code }\n",
                encoding="utf-8",
            )
            pkg = package_from_path(pkg_dir)
            pkg.get_cache_folder = lambda: str(cache_dir)

            with patch("subprocess.Popen", return_value=_FakeProc()):
                run_pkgbuild_function(pkg, "check_updates", supress_output=True)
                sh_script = (cache_dir / "check_updates.sh").read_text(encoding="utf-8")
                self.assertIn("has_apt_updates()", sh_script)
                self.assertIn("dpkg --compare-versions", sh_script)

                # Test PowerShell generation by swapping function lookup target
                run_pkgbuild_function(pkg, "check_updates_powershell", supress_output=True)
                ps_script = (cache_dir / "check_updates_powershell.ps1").read_text(encoding="utf-8")
                self.assertIn("function has_apt_updates", ps_script)


if __name__ == "__main__":
    unittest.main()
