"""Unit tests for Phase 5 external repository architecture."""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

from archdots.cli.tree_builder import build_command_tree
from archdots.config.manager import ConfigManager
from archdots.core.exceptions import SettingsException
from archdots.external.discovery import (
    get_all_custom_packages,
    get_all_health_packages,
    get_external_command_roots,
)
from archdots.external.manager import (
    add_external,
    load_lockfile,
    remove_external,
    resolve_active_repositories,
    update_externals,
)
from archdots.external.models import CategoryFilter
from archdots.external.parser import parse_external_config, validate_manifest


def _write_minimal_pkgbuild(folder: Path, desc: str = "Pkg") -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "PKGBUILD").write_text(
        f'description="{desc}"\n'
        'url="https://example.com"\n'
        "depends=()\n"
        "source=()\n\n"
        "install() {\n  true\n}\n"
        "uninstall() {\n  true\n}\n"
        "check() {\n  true\n}\n",
        encoding="utf-8",
    )


def _write_minimal_cmd(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('"""\nARCHDOTS\nhelp: test cmd\nARCHDOTS\n"""\nprint("ok")\n', encoding="utf-8")


def _git(cwd: Path, *args: str) -> str:
    cp = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=True,
    )
    return cp.stdout.strip()


class TestPhase5(unittest.TestCase):
    def test_manifest_validation_name_regex_and_required_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            repo = Path(tmpdir)
            with self.assertRaises(SettingsException):
                validate_manifest(repo)

            for bad_name in ("my repo", "repo123", "my.repo", "repo@foo", ""):
                (repo / "external.yaml").write_text(
                    f"name: {bad_name!r}\ndescription: Desc\n", encoding="utf-8"
                )
                with self.assertRaises(SettingsException, msg=f"Should reject {bad_name!r}"):
                    validate_manifest(repo)

            (repo / "external.yaml").write_text("name: valid_name-One\n", encoding="utf-8")
            with self.assertRaises(SettingsException):
                validate_manifest(repo)

            (repo / "external.yaml").write_text(
                "name: alan_external-One\ndescription: Valid repo\n", encoding="utf-8"
            )
            manifest = validate_manifest(repo)
            self.assertEqual(manifest.name, "alan_external-One")
            self.assertEqual(manifest.description, "Valid repo")

    def test_parse_external_config_all_yaml_formats_and_shorthands(self) -> None:
        raw_yaml = """
external:
  - http://www.github.com/AlanJs26/alan_external:
    exclude:
      package:
        - some_package
        - another_package
      health:
        - some_health
      command:
        - custom_command
        - another_command.subcommand
  - http://www.github.com/AnotherUser/some_name:
    revision: 1ffd284abf276f9fc4c18a60165dbad617d44135
    exclude:
      packages: all
    include:
      packages:
        - package1
  - http://www.github.com/user/some_name
  - ~/Documents/external
  - /home/alan/Documents/external2
  - AlanJs26/other_external:
    revision: feature/branch
"""
        cfg = yaml.safe_load(raw_yaml)
        specs = parse_external_config(cfg)
        self.assertEqual(len(specs), 6)

        self.assertEqual(specs[0].clone_url, "https://github.com/AlanJs26/alan_external.git")
        self.assertEqual(specs[0].packages_filter.exclude, ["some_package", "another_package"])
        self.assertEqual(specs[0].health_filter.exclude, ["some_health"])
        self.assertEqual(
            specs[0].commands_filter.exclude,
            ["custom_command", "another_command.subcommand"],
        )

        self.assertEqual(specs[1].revision, "1ffd284abf276f9fc4c18a60165dbad617d44135")
        self.assertTrue(specs[1].packages_filter.exclude_all)
        self.assertEqual(specs[1].packages_filter.include, ["package1"])

        self.assertEqual(specs[2].clone_url, "https://github.com/user/some_name.git")
        self.assertFalse(specs[2].is_local)

        self.assertTrue(specs[3].is_local)
        self.assertTrue(specs[4].is_local)

        self.assertFalse(specs[5].is_local)
        self.assertEqual(specs[5].clone_url, "https://github.com/AlanJs26/other_external.git")
        self.assertEqual(specs[5].revision, "feature/branch")

    def test_exclude_then_include_filtering_for_packages_health_and_commands(self) -> None:
        pkg_filter = CategoryFilter(
            exclude_all=True,
            exclude=[],
            include_all=False,
            include=["package1"],
        )
        self.assertTrue(pkg_filter.allows_item("package1"))
        self.assertFalse(pkg_filter.allows_item("package2"))

        cmd_filter = CategoryFilter(
            exclude=["custom_command", "another_command.subcommand"],
            include=["custom_command.keep"],
        )
        self.assertFalse(cmd_filter.allows_command("custom_command"))
        self.assertFalse(cmd_filter.allows_command("custom_command.sub1"))
        self.assertTrue(cmd_filter.allows_command("custom_command.keep"))
        self.assertFalse(cmd_filter.allows_command("another_command.subcommand"))
        self.assertFalse(cmd_filter.allows_command("another_command.subcommand.deep"))
        self.assertTrue(cmd_filter.allows_command("another_command.other"))

    def test_discovery_merges_external_repos_and_ignores_undeclared_orphan_folders(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            cfg_dir = tmp / "cfg"
            pkg_dir = cfg_dir / "packages"
            hl_dir = cfg_dir / "health"
            cmd_dir = cfg_dir / "commands"
            ext_dir = cfg_dir / "external"
            lock_file = cfg_dir / "external-lock.yaml"
            cache_dir = tmp / "cache"

            _write_minimal_pkgbuild(pkg_dir / "local-pkg")
            _write_minimal_pkgbuild(hl_dir / "local-hl")

            local_ext_repo = tmp / "my_local_ext"
            (local_ext_repo / "external.yaml").parent.mkdir(parents=True, exist_ok=True)
            (local_ext_repo / "external.yaml").write_text(
                "name: local_ext\ndescription: Local external\n", encoding="utf-8"
            )
            _write_minimal_pkgbuild(local_ext_repo / "packages" / "ext-pkg-ok")
            _write_minimal_pkgbuild(local_ext_repo / "packages" / "ext-pkg-skip")
            _write_minimal_pkgbuild(local_ext_repo / "health" / "ext-hl-ok")
            _write_minimal_pkgbuild(local_ext_repo / "health" / "ext-hl-skip")
            _write_minimal_cmd(local_ext_repo / "commands" / "hello_ext.py")
            _write_minimal_cmd(local_ext_repo / "commands" / "blocked" / "sub.py")

            # Orphan undeclared folder in EXTERNAL_FOLDER must be completely ignored
            orphan_repo = ext_dir / "orphan_repo"
            orphan_repo.mkdir(parents=True)
            (orphan_repo / "external.yaml").write_text(
                "name: orphan_repo\ndescription: Should be ignored\n", encoding="utf-8"
            )
            _write_minimal_pkgbuild(orphan_repo / "packages" / "orphan-pkg")
            _write_minimal_pkgbuild(orphan_repo / "health" / "orphan-hl")
            _write_minimal_cmd(orphan_repo / "commands" / "orphan_cmd.py")

            cfg_dir.mkdir(parents=True, exist_ok=True)
            (cfg_dir / "config.yaml").write_text(
                yaml.safe_dump(
                    {
                        "external": [
                            {
                                str(local_ext_repo): {
                                    "exclude": {
                                        "package": ["ext-pkg-skip"],
                                        "health": ["ext-hl-skip"],
                                        "command": ["blocked"],
                                    }
                                }
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )

            ConfigManager()._config_memo = {}
            ConfigManager()._last_mtime = 0

            with patch("archdots.config.manager.CONFIG_FOLDER", str(cfg_dir)), patch(
                "archdots.config.loader.CONFIG_FOLDER", str(cfg_dir)
            ), patch("archdots.config.manager.CACHE_FOLDER", str(cache_dir)), patch(
                "archdots.external.manager.CONFIG_FOLDER", str(cfg_dir)
            ), patch("archdots.external.manager.EXTERNAL_FOLDER", str(ext_dir)), patch(
                "archdots.external.manager.EXTERNAL_LOCK_FILE", str(lock_file)
            ), patch("archdots.external.discovery.PACKAGES_FOLDER", str(pkg_dir)), patch(
                "archdots.external.discovery.HEALTH_FOLDER", str(hl_dir)
            ), patch(
                "archdots.external.discovery.BUILTIN_PACKAGES_FOLDER", str(tmp / "no_builtin_pkgs")
            ), patch(
                "archdots.external.discovery.BUILTIN_HEALTH_FOLDER", str(tmp / "no_builtin_hl")
            ):
                ConfigManager()._cache_path = cache_dir / "config.yaml.cache"
                custom_names = {p.name for p in get_all_custom_packages()}
                health_names = {p.name for p in get_all_health_packages()}
                tree = build_command_tree([cmd_dir, *get_external_command_roots()], "archdots")

            self.assertEqual(custom_names, {"local-pkg", "ext-pkg-ok"})
            self.assertEqual(health_names, {"local-hl", "ext-hl-ok"})
            cmd_names = {node.name for node in tree.subcommands}
            self.assertIn("hello_ext", cmd_names)
            self.assertNotIn("blocked", cmd_names)
            self.assertNotIn("orphan_cmd", cmd_names)

    def test_git_clone_revision_lockfile_and_update_workflow(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            src_repo = tmp / "upstream_repo"
            src_repo.mkdir()
            _git(src_repo, "init")
            _git(src_repo, "config", "user.name", "Tester")
            _git(src_repo, "config", "user.email", "tester@example.com")

            (src_repo / "external.yaml").write_text(
                "name: test_ext\ndescription: Test git external\n", encoding="utf-8"
            )
            _write_minimal_pkgbuild(src_repo / "packages" / "ext-one")
            _git(src_repo, "add", ".")
            _git(src_repo, "commit", "-m", "commit 1")
            rev1 = _git(src_repo, "rev-parse", "HEAD")

            _write_minimal_pkgbuild(src_repo / "packages" / "ext-two")
            _git(src_repo, "add", ".")
            _git(src_repo, "commit", "-m", "commit 2")
            rev2 = _git(src_repo, "rev-parse", "HEAD")

            cfg_dir = tmp / "cfg"
            cfg_dir.mkdir()
            ext_dir = cfg_dir / "external"
            lock_file = cfg_dir / "external-lock.yaml"
            cache_dir = tmp / "cache"
            (cfg_dir / "config.yaml").write_text("pkgs: {}\n", encoding="utf-8")

            repo_url = f"file://{src_repo}"
            ConfigManager()._config_memo = {}
            ConfigManager()._last_mtime = 0

            with patch("archdots.config.manager.CONFIG_FOLDER", str(cfg_dir)), patch(
                "archdots.config.loader.CONFIG_FOLDER", str(cfg_dir)
            ), patch("archdots.config.manager.CACHE_FOLDER", str(cache_dir)), patch(
                "archdots.external.manager.CONFIG_FOLDER", str(cfg_dir)
            ), patch("archdots.external.manager.CACHE_FOLDER", str(cache_dir)), patch(
                "archdots.external.manager.EXTERNAL_FOLDER", str(ext_dir)
            ), patch(
                "archdots.external.manager.EXTERNAL_LOCK_FILE", str(lock_file)
            ), patch(
                "archdots.external.discovery.PACKAGES_FOLDER", str(cfg_dir / "packages")
            ), patch(
                "archdots.external.discovery.BUILTIN_PACKAGES_FOLDER", str(tmp / "no_builtin_pkgs")
            ):
                ConfigManager()._cache_path = cache_dir / "config.yaml.cache"

                # 1. Add pinned to rev1
                name, is_local = add_external(repo_url, revision=rev1)
                self.assertEqual(name, "test_ext")
                self.assertFalse(is_local)
                self.assertTrue((ext_dir / "test_ext" / "external.yaml").is_file())
                lock = load_lockfile()
                self.assertEqual(lock["test_ext"].commit, rev1)
                self.assertEqual({p.name for p in get_all_custom_packages()}, {"ext-one"})

                # 2. Unpin revision in config.yaml and run update -> advances to rev2
                (cfg_dir / "config.yaml").write_text(
                    yaml.safe_dump({"external": [repo_url]}), encoding="utf-8"
                )
                results = update_externals()
                self.assertEqual(results, [("test_ext", "updated", rev2)])
                lock_after = load_lockfile()
                self.assertEqual(lock_after["test_ext"].commit, rev2)
                self.assertEqual(
                    {p.name for p in get_all_custom_packages()}, {"ext-one", "ext-two"}
                )

                # 3. Remove external repo
                removed_name = remove_external("test_ext")
                self.assertEqual(removed_name, "test_ext")
                self.assertFalse((ext_dir / "test_ext").exists())
                self.assertEqual(load_lockfile(), {})

    def test_missing_local_folder_never_errors_or_enters_lockfile_and_warns_on_list(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            cfg_dir = tmp / "cfg"
            ext_dir = cfg_dir / "external"
            lock_file = cfg_dir / "external-lock.yaml"
            cache_dir = tmp / "cache"

            # Zero-state: config.yaml does not exist -> must return [] without creating config.yaml
            with patch("archdots.external.manager.CONFIG_FOLDER", str(cfg_dir)):
                self.assertEqual(resolve_active_repositories(), [])
                self.assertFalse((cfg_dir / "config.yaml").exists())

            cfg_dir.mkdir(parents=True)
            missing_path = str(tmp / "nonexistent_shared_external")
            (cfg_dir / "config.yaml").write_text(
                yaml.safe_dump({"external": [missing_path]}), encoding="utf-8"
            )

            ConfigManager()._config_memo = {}
            ConfigManager()._last_mtime = 0

            warnings: list[str] = []
            with patch("archdots.config.manager.CONFIG_FOLDER", str(cfg_dir)), patch(
                "archdots.config.loader.CONFIG_FOLDER", str(cfg_dir)
            ), patch("archdots.config.manager.CACHE_FOLDER", str(cache_dir)), patch(
                "archdots.external.manager.CONFIG_FOLDER", str(cfg_dir)
            ), patch("archdots.external.manager.EXTERNAL_FOLDER", str(ext_dir)), patch(
                "archdots.external.manager.EXTERNAL_LOCK_FILE", str(lock_file)
            ), patch(
                "archdots.external.discovery.PACKAGES_FOLDER", str(cfg_dir / "packages")
            ), patch(
                "archdots.external.discovery.HEALTH_FOLDER", str(cfg_dir / "health")
            ), patch(
                "archdots.external.discovery.BUILTIN_PACKAGES_FOLDER", str(tmp / "no_builtin_pkgs")
            ), patch(
                "archdots.external.discovery.BUILTIN_HEALTH_FOLDER", str(tmp / "no_builtin_hl")
            ), patch(
                "archdots.external.manager.warn_console.print",
                side_effect=lambda msg: warnings.append(str(msg)),
            ):
                ConfigManager()._cache_path = cache_dir / "config.yaml.cache"

                self.assertEqual(update_externals(), [])
                self.assertEqual(load_lockfile(), {})
                self.assertEqual(get_all_custom_packages(), [])
                self.assertEqual(get_all_health_packages(), [])
                self.assertEqual(get_external_command_roots(), [])
                self.assertEqual(warnings, [])

                repos = resolve_active_repositories(warn_missing_local=True)
                self.assertEqual(len(repos), 1)
                self.assertEqual(repos[0].status, "missing_local")
                self.assertEqual(len(warnings), 1)
                self.assertIn("nonexistent_shared_external", warnings[0])

    def test_repo_qualified_custom_package_descriptor(self) -> None:
        from archdots.packages.dependencies import split_external_dependencies, split_packages_by_pm
        from archdots.packages.managers.custom import Custom
        from archdots.packages.package import Package

        pkg_a = Package(
            name="shared-pkg",
            description="from repo_a",
            url="https://example.com/a",
            depends=[],
            source=[],
            pkgbuild="/tmp/a/PKGBUILD",
            available_functions=["check", "install", "uninstall"],
            repo="repo_a",
        )
        pkg_b = Package(
            name="shared-pkg",
            description="from repo_b",
            url="https://example.com/b",
            depends=[],
            source=[],
            pkgbuild="/tmp/b/PKGBUILD",
            available_functions=["check", "install", "uninstall"],
            repo="repo_b",
        )
        consumer = Package(
            name="consumer",
            description="depends on repo_b/shared-pkg",
            url="https://example.com/c",
            depends=["custom:repo_b/shared-pkg"],
            source=[],
            pkgbuild="/tmp/c/PKGBUILD",
            available_functions=["check", "install", "uninstall"],
        )

        # split_packages_by_pm handles both repo/pkg and custom:repo/pkg
        by_pm = split_packages_by_pm(["repo_a/shared-pkg", "custom:repo_b/shared-pkg"])
        custom_pm = Custom()
        self.assertEqual(by_pm[custom_pm], ["repo_a/shared-pkg", "repo_b/shared-pkg"])

        # _filter_custom_packages differentiates by repo/name and falls back to name
        filtered_b = custom_pm._filter_custom_packages(["repo_b/shared-pkg"], [pkg_a, pkg_b])
        self.assertEqual(filtered_b, [pkg_b])
        filtered_unqualified = custom_pm._filter_custom_packages(["shared-pkg"], [pkg_a, pkg_b])
        self.assertEqual(filtered_unqualified, [pkg_a])

        # is_managed and is_installed_in_data support repo/name
        self.assertTrue(custom_pm.is_managed("shared-pkg", ["repo_b/shared-pkg"]))
        self.assertTrue(custom_pm.is_installed_in_data("repo_b/shared-pkg", ["shared-pkg"]))

        # split_external_dependencies resolves custom:repo_b/shared-pkg to pkg_b
        _, sorted_pkgs = split_external_dependencies(
            [consumer], [pkg_a, pkg_b, consumer], all_health_packages=[]
        )
        self.assertEqual(sorted_pkgs, [pkg_b, consumer])


if __name__ == "__main__":
    unittest.main()
