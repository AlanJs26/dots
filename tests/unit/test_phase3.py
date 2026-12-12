"""Unit tests for Phase 3 PKGBUILD Lark parser, _ helpers, update(), and check_updates."""

from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from archdots.package_parser import parse_from_path
from archdots.packages import lifecycle as pkg_lifecycle
from archdots.packages.managers import Custom
from archdots.packages.package import package_from_path
from archdots.packages.parser import classify_pkgbuild_symbols


class TestPhase3(unittest.TestCase):
    def setUp(self) -> None:
        pkg_lifecycle._WARNED_PKGBUILD_SYMBOLS.clear()

    def test_underscore_variables_and_functions_injected_in_bash(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            pkg_dir = tmp / "helper-pkg"
            pkg_dir.mkdir()
            stamp_file = tmp / "stamp.txt"
            cache_dir = tmp / "cache"

            (pkg_dir / "PKGBUILD").write_text(
                'description="Helper test"\n'
                'url="https://example.com"\n'
                "depends=()\n"
                "source=()\n"
                "_version='2.5.0'\n"
                '_prefix="v-${_version}"\n'
                "_extra_args=('alpha' 'beta')\n"
                "_port=8080\n\n"
                "_write_stamp() {\n"
                '  printf "%s:%s:%s:%s" "$_prefix" "${_extra_args[0]}" "${_extra_args[1]}" "$_port" > "$1"\n'
                "}\n\n"
                "install() {\n"
                f'  _write_stamp "{stamp_file}"\n'
                "}\n\n"
                "uninstall() {\n"
                f'  rm -f "{stamp_file}"\n'
                "}\n\n"
                "check() {\n"
                f'  test -f "{stamp_file}"\n'
                "}\n",
                encoding="utf-8",
            )

            pkg = package_from_path(pkg_dir)
            self.assertEqual(pkg.available_functions, ["install", "uninstall", "check"])

            with patch.object(pkg, "get_cache_folder", return_value=str(cache_dir)):
                ok = pkg.install(supress_output=True)

            self.assertTrue(ok)
            self.assertTrue(stamp_file.is_file())
            self.assertEqual(stamp_file.read_text(encoding="utf-8"), "v-2.5.0:alpha:beta:8080")

    def test_unexpected_variables_and_functions_ignored_with_warning(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            pkg_dir = tmp / "rogue-pkg"
            pkg_dir.mkdir()
            cache_dir = tmp / "cache"

            (pkg_dir / "PKGBUILD").write_text(
                'description="Rogue test"\n'
                'url="https://example.com"\n'
                "depends=()\n"
                "source=()\n"
                'rogue_var="secret"\n\n'
                "rogue_func() {\n"
                "  echo should_not_exist\n"
                "}\n\n"
                "install() {\n  true\n}\n"
                "uninstall() {\n  true\n}\n"
                "check() {\n  true\n}\n",
                encoding="utf-8",
            )

            pkg = package_from_path(pkg_dir)
            self.assertEqual(pkg.available_functions, ["install", "uninstall", "check"])

            warnings_emitted: list[str] = []
            with patch.object(pkg, "get_cache_folder", return_value=str(cache_dir)), patch(
                "archdots.packages.lifecycle.warn_console.print",
                side_effect=lambda msg: warnings_emitted.append(str(msg)),
            ):
                self.assertTrue(pkg.check(supress_output=True))

            joined = "\n".join(warnings_emitted)
            self.assertIn("rogue_var", joined)
            self.assertIn("rogue_func", joined)

            generated_sh = (cache_dir / "check.sh").read_text(encoding="utf-8")
            self.assertNotIn("rogue_var", generated_sh)
            self.assertNotIn("rogue_func", generated_sh)

    def test_default_packages_have_no_unknown_symbols(self) -> None:
        repo_root = Path(__file__).resolve().parents[2]
        for pkgbuild in (repo_root / "default_packages").rglob("PKGBUILD"):
            items, funcs = parse_from_path(pkgbuild)
            _, _, unknown_vars, unknown_funcs = classify_pkgbuild_symbols(items, funcs)
            self.assertEqual(unknown_vars, [], f"Unexpected vars in {pkgbuild}: {unknown_vars}")
            self.assertEqual(unknown_funcs, [], f"Unexpected funcs in {pkgbuild}: {unknown_funcs}")

    def test_install_runs_update_when_already_installed_and_update_defined(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            cache_dir = tmp / "cache"

            # Package WITH update()
            pkg_u_dir = tmp / "with-update"
            pkg_u_dir.mkdir()
            state_file = tmp / "with_update.txt"
            (pkg_u_dir / "PKGBUILD").write_text(
                'description="With update"\n'
                'url="https://example.com"\n'
                "depends=()\n"
                "source=()\n\n"
                "install() {\n"
                f'  printf "installed-v1" > "{state_file}"\n'
                "}\n\n"
                "update() {\n"
                f'  printf "updated-v2" > "{state_file}"\n'
                "}\n\n"
                "uninstall() {\n"
                f'  rm -f "{state_file}"\n'
                "}\n\n"
                "check() {\n"
                f'  test -f "{state_file}"\n'
                "}\n",
                encoding="utf-8",
            )
            pkg_u = package_from_path(pkg_u_dir)
            self.assertIn("update", pkg_u.available_functions)

            with patch.object(pkg_u, "get_cache_folder", return_value=str(cache_dir / "u")):
                self.assertTrue(pkg_u.install(supress_output=True, force=True))
                self.assertEqual(state_file.read_text(encoding="utf-8"), "installed-v1")

                # force=False on already-installed dependency should NOT run update()
                self.assertTrue(pkg_u.install(supress_output=True, force=False))
                self.assertEqual(state_file.read_text(encoding="utf-8"), "installed-v1")

                # force=True (explicit install on already-installed pkg) runs update()
                self.assertTrue(pkg_u.install(supress_output=True, force=True))
                self.assertEqual(state_file.read_text(encoding="utf-8"), "updated-v2")

            # Package WITHOUT update()
            pkg_no_u_dir = tmp / "without-update"
            pkg_no_u_dir.mkdir()
            count_file = tmp / "count.txt"
            (pkg_no_u_dir / "PKGBUILD").write_text(
                'description="Without update"\n'
                'url="https://example.com"\n'
                "depends=()\n"
                "source=()\n\n"
                "install() {\n"
                f'  printf "x" >> "{count_file}"\n'
                "}\n\n"
                "uninstall() {\n"
                f'  rm -f "{count_file}"\n'
                "}\n\n"
                "check() {\n"
                f'  test -f "{count_file}"\n'
                "}\n",
                encoding="utf-8",
            )
            pkg_no_u = package_from_path(pkg_no_u_dir)
            with patch.object(pkg_no_u, "get_cache_folder", return_value=str(cache_dir / "nou")):
                self.assertTrue(pkg_no_u.install(supress_output=True, force=True))
                self.assertEqual(count_file.read_text(encoding="utf-8"), "x")
                self.assertTrue(pkg_no_u.install(supress_output=True, force=True))
                self.assertEqual(count_file.read_text(encoding="utf-8"), "xx")

    def test_check_updates_function_and_cli_command(self) -> None:
        repo_root = Path(__file__).resolve().parents[2]
        cmd_path = repo_root / "commands" / "pkg" / "check_updates.py"

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            pkg_dir = tmp / "updatable-pkg"
            pkg_dir.mkdir()
            installed_flag = tmp / "installed"
            installed_flag.write_text("1", encoding="utf-8")
            update_flag = tmp / "has_update"
            cache_dir = tmp / "cache"

            (pkg_dir / "PKGBUILD").write_text(
                'description="Updatable"\n'
                'url="https://example.com"\n'
                "depends=()\n"
                "source=()\n\n"
                f'install() {{\n  touch "{installed_flag}"\n}}\n\n'
                f'uninstall() {{\n  rm -f "{installed_flag}"\n}}\n\n'
                f'check() {{\n  test -f "{installed_flag}"\n}}\n\n'
                f'check_updates() {{\n  test -f "{update_flag}"\n}}\n',
                encoding="utf-8",
            )

            pkg = package_from_path(pkg_dir)
            self.assertIn("check_updates", pkg.available_functions)

            def run_check_updates_cmd():
                spec = importlib.util.spec_from_file_location("check_updates", cmd_path)
                assert spec and spec.loader
                mod = importlib.util.module_from_spec(spec)
                mod.__dict__["args"] = {"name": ["updatable-pkg"], "verbose": False}
                spec.loader.exec_module(mod)

            with patch.object(pkg, "get_cache_folder", return_value=str(cache_dir)), patch.object(
                Custom, "get_packages", return_value=[pkg]
            ):
                # No update available -> False & exit code 1
                self.assertFalse(pkg.check_updates(supress_output=True))
                with self.assertRaises(SystemExit) as cm_no_upd:
                    run_check_updates_cmd()
                self.assertEqual(cm_no_upd.exception.code, 1)

                # Update available -> True & exit code 0
                update_flag.write_text("1", encoding="utf-8")
                self.assertTrue(pkg.check_updates(supress_output=True))
                with self.assertRaises(SystemExit) as cm_has_upd:
                    run_check_updates_cmd()
                self.assertEqual(cm_has_upd.exception.code, 0)


if __name__ == "__main__":
    unittest.main()
