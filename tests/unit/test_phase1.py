"""Unit tests for Phase 1 fixes."""

from __future__ import annotations

import os
import stat
import subprocess
import tempfile
import unittest
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from archdots.core.exceptions import PackageException
from archdots.packages.managers.custom import Custom
from archdots.packages.managers.deb import Deb
from archdots.packages.managers.uv import Uv
from archdots.packages.package import Package
from archdots.packages.sources import fetch_sources
from archdots.utils.path_utils import refresh_session_path


class TestPhase1(unittest.TestCase):
    def test_uv_install_multiple_packages_separately(self) -> None:
        uv_pm = Uv()
        with patch("archdots.packages.managers.uv.subprocess.run") as mock_run, patch(
            "archdots.utils.path_utils.refresh_session_path"
        ):
            mock_run.return_value = SimpleNamespace(returncode=0)
            ok = uv_pm.install(["thefuck", "pycowsay@3.12"], force=True)

            self.assertTrue(ok)
            self.assertEqual(mock_run.call_count, 2)
            self.assertEqual(
                mock_run.call_args_list[0].args[0],
                ["uv", "tool", "install", "--force", "thefuck"],
            )
            self.assertEqual(
                mock_run.call_args_list[1].args[0],
                ["uv", "tool", "install", "--force", "--python", "3.12", "pycowsay"],
            )

        with patch("archdots.packages.managers.uv.subprocess.run") as mock_run, patch(
            "archdots.utils.path_utils.refresh_session_path"
        ):
            mock_run.side_effect = [
                SimpleNamespace(returncode=1),
                SimpleNamespace(returncode=0),
            ]
            ok = uv_pm.install(["yazi-bin", "thefuck"])

            self.assertFalse(ok)
            self.assertEqual(mock_run.call_count, 2)

    def test_refresh_session_path_adds_newly_created_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            fake_home = Path(tmpdir)
            base_path = "/usr/bin:/bin"

            with patch.dict(os.environ, {"PATH": base_path}, clear=False), patch(
                "archdots.utils.path_utils.Path.home", return_value=fake_home
            ), patch(
                "archdots.utils.path_utils.get_current_platform",
                return_value=SimpleNamespace(supports=lambda name: name == "linux"),
            ):
                initial_path = refresh_session_path()
                self.assertEqual(initial_path, base_path)

                local_bin = fake_home / ".local" / "bin"
                cargo_bin = fake_home / ".cargo" / "bin"
                local_bin.mkdir(parents=True)
                cargo_bin.mkdir(parents=True)

                updated_path = refresh_session_path()
                entries = updated_path.split(os.pathsep)
                self.assertEqual(entries[0], str(local_bin))
                self.assertEqual(entries[1], str(cargo_bin))
                self.assertIn("/usr/bin", entries)

                # Calling again does not duplicate directories
                second_path = refresh_session_path()
                self.assertEqual(second_path, updated_path)

    def test_sources_http_404_raises_package_exception(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            pkg = SimpleNamespace(
                name="canon-pixma-g6000",
                pkgbuild="/tmp/canon-pixma-g6000/PKGBUILD",
                source=["http://127.0.0.1:9/missing.tar.gz"],
                get_cache_folder=lambda: tmpdir,
            )

            http_err = urllib.error.HTTPError(
                "http://127.0.0.1:9/missing.tar.gz",
                404,
                "Not Found",
                {},
                None,
            )

            with patch(
                "archdots.packages.sources.urllib.request.urlopen",
                side_effect=http_err,
            ):
                with self.assertRaises(PackageException) as ctx:
                    fetch_sources(pkg)

            err_msg = str(ctx.exception)
            self.assertIn("404", err_msg)
            self.assertIn("canon-pixma-g6000", err_msg)

    def test_custom_install_continues_on_independent_package_failure(self) -> None:
        custom_pm = Custom()

        pkg_broken = Package(
            name="pkg-broken",
            description="broken pkg",
            url="https://example.com/broken",
            depends=[],
            source=[],
            pkgbuild="/tmp/pkg-broken/PKGBUILD",
            available_functions=["check", "install", "uninstall"],
        )
        pkg_dependent = Package(
            name="pkg-dependent",
            description="depends on broken",
            url="https://example.com/dependent",
            depends=["custom:pkg-broken"],
            source=[],
            pkgbuild="/tmp/pkg-dependent/PKGBUILD",
            available_functions=["check", "install", "uninstall"],
        )
        pkg_ok = Package(
            name="pkg-ok",
            description="ok pkg",
            url="https://example.com/ok",
            depends=[],
            source=[],
            pkgbuild="/tmp/pkg-ok/PKGBUILD",
            available_functions=["check", "install", "uninstall"],
        )

        pkg_broken.install = MagicMock(side_effect=PackageException("HTTP 404", pkg_broken))
        pkg_dependent.install = MagicMock(return_value=True)
        pkg_ok.install = MagicMock(return_value=True)

        with patch.object(
            custom_pm,
            "get_packages",
            return_value=[pkg_broken, pkg_dependent, pkg_ok],
        ), patch("archdots.packages.managers.custom.refresh_session_path"):
            ok = custom_pm.install(["pkg-broken", "pkg-dependent", "pkg-ok"])

        self.assertFalse(ok)
        pkg_broken.install.assert_called_once()
        pkg_ok.install.assert_called_once()
        pkg_dependent.install.assert_not_called()

    def test_deb_install_sets_world_readable_permissions(self) -> None:
        deb_pm = Deb()
        observed_modes: list[int] = []
        created_paths: list[str] = []

        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def read(self) -> bytes:
                return b"fake-deb-bytes"

        def fake_popen(cmd, shell=False):
            # Extract temp file path from "sudo apt-get install -y /tmp/...deb"
            deb_path = cmd.split()[-1]
            created_paths.append(deb_path)
            observed_modes.append(stat.S_IMODE(os.stat(deb_path).st_mode))
            proc = MagicMock()
            proc.returncode = 0
            proc.communicate.return_value = (None, None)
            return proc

        with patch(
            "archdots.packages.managers.deb.urllib.request.urlopen",
            return_value=FakeResponse(),
        ), patch(
            "archdots.packages.managers.deb.subprocess.Popen",
            side_effect=fake_popen,
        ):
            ok = deb_pm.install(["dummy@http://127.0.0.1:9/dummy.deb"])

        self.assertTrue(ok)
        self.assertEqual(observed_modes, [0o644])
        self.assertEqual(len(created_paths), 1)
        self.assertFalse(os.path.exists(created_paths[0]))

    def test_install_sh_syntax(self) -> None:
        repo_root = Path(__file__).resolve().parents[2]
        result = subprocess.run(
            ["sh", "-n", str(repo_root / "install.sh")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
