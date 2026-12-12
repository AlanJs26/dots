"""Unit tests for Phase 4 onboarding (SSH/gh CLI setup and post-init health summary)."""

from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from archdots.package_parser import parse_from_path
from archdots.packages.managers import Health
from archdots.packages.package import get_packages
from archdots.packages.parser import classify_pkgbuild_symbols
from archdots.utils.onboarding import (
    is_network_git_remote,
    prompt_ssh_setup,
    run_post_init_summary,
)


class TestPhase4(unittest.TestCase):
    def test_optional_gh_packages_excluded_from_default_packages_scan_and_valid(self) -> None:
        repo_root = Path(__file__).resolve().parents[2]
        default_dir = repo_root / "default_packages"
        optional_dir = default_dir / "_optional"

        default_pkgs = get_packages(default_dir, ignore_platform=True)
        default_names = {pkg.name for pkg in default_pkgs}
        self.assertNotIn("gh", default_names)
        self.assertIn("chezmoi", default_names)

        opt_pkgs = get_packages(optional_dir, ignore_platform=True)
        gh_platforms = {pkg.platform for pkg in opt_pkgs if pkg.name == "gh"}
        self.assertEqual(gh_platforms, {"linux", "windows"})

        for pkgbuild in optional_dir.rglob("PKGBUILD"):
            items, funcs = parse_from_path(pkgbuild)
            _, _, unknown_vars, unknown_funcs = classify_pkgbuild_symbols(items, funcs)
            self.assertEqual(unknown_vars, [], f"Unexpected vars in {pkgbuild}: {unknown_vars}")
            self.assertEqual(unknown_funcs, [], f"Unexpected funcs in {pkgbuild}: {unknown_funcs}")

    def test_is_network_git_remote_distinguishes_local_paths_from_urls(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            self.assertFalse(is_network_git_remote(tmpdir))
            self.assertFalse(is_network_git_remote(f"file://{tmpdir}"))
            self.assertFalse(is_network_git_remote(""))

        self.assertTrue(is_network_git_remote("git@github.com:user/dots.git"))
        self.assertTrue(is_network_git_remote("ssh://git@github.com/user/dots.git"))
        self.assertTrue(is_network_git_remote("https://github.com/user/dots.git"))

    def test_prompt_ssh_setup_gh_manual_and_skip_flows(self) -> None:
        # 1. Skip flow (non_interactive or explicit skip)
        with patch("archdots.utils.onboarding.subprocess.run") as mock_run:
            self.assertEqual(prompt_ssh_setup(non_interactive=True), "skip")
            mock_run.assert_not_called()

        skip_session = MagicMock(non_interactive=False)
        skip_session.choose.return_value = "Skip (do not configure SSH key)"
        with patch("archdots.utils.onboarding.subprocess.run") as mock_run:
            self.assertEqual(prompt_ssh_setup(session=skip_session), "skip")
            mock_run.assert_not_called()

        # 2. gh CLI flow (installs gh when absent, then runs gh auth login -p ssh)
        gh_session = MagicMock(non_interactive=False)
        gh_session.choose.return_value = "Use GitHub CLI (gh) to authenticate and configure SSH"
        with patch("archdots.utils.onboarding.shutil.which", return_value=None), patch(
            "archdots.utils.onboarding._install_gh_package", return_value=True
        ) as mock_install_gh, patch(
            "archdots.utils.onboarding.subprocess.run"
        ) as mock_run:
            res = prompt_ssh_setup(session=gh_session)

        self.assertEqual(res, "gh")
        mock_install_gh.assert_called_once()
        mock_run.assert_called_once_with(["gh", "auth", "login", "-p", "ssh"], check=False)

        # 3. Manual ssh-keygen flow
        with tempfile.TemporaryDirectory() as tmpdir:
            fake_home = Path(tmpdir)
            manual_session = MagicMock(non_interactive=False)
            manual_session.choose.return_value = "Manual SSH key generation (ssh-keygen)"
            manual_session.ask.return_value = "alan@example.com"
            manual_session.confirm.return_value = True

            def fake_ssh_keygen(cmd, check=False):
                ssh_dir = fake_home / ".ssh"
                (ssh_dir / "id_ed25519").write_text("PRIVATE", encoding="utf-8")
                (ssh_dir / "id_ed25519.pub").write_text(
                    "ssh-ed25519 AAAATEST alan@example.com\n", encoding="utf-8"
                )
                return SimpleNamespace(returncode=0)

            buf = io.StringIO()
            with patch("archdots.utils.onboarding.Path.home", return_value=fake_home), patch(
                "archdots.utils.onboarding.shutil.which", return_value="/usr/bin/ssh-keygen"
            ), patch(
                "archdots.utils.onboarding.subprocess.run", side_effect=fake_ssh_keygen
            ) as mock_run, contextlib.redirect_stdout(buf):
                res = prompt_ssh_setup(session=manual_session)

            self.assertEqual(res, "manual")
            mock_run.assert_called_once()
            self.assertIn("ssh-ed25519 AAAATEST alan@example.com", buf.getvalue())
            manual_session.confirm.assert_called_once()

    def test_post_init_summary_reports_missing_essentials_and_pending_counts(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_dir = Path(tmpdir)
            (cfg_dir / "config.yaml").write_text("pkgs: {}\n", encoding="utf-8")

            def fake_which(name: str):
                return "/usr/bin/git" if name == "git" else None

            fake_health_scripts = [
                SimpleNamespace(check=lambda supress_output=True: False),
                SimpleNamespace(check=lambda supress_output=True: False),
                SimpleNamespace(check=lambda supress_output=True: True),
            ]

            buf = io.StringIO()
            with patch.dict("os.environ", {"EDITOR": "", "VISUAL": ""}, clear=False), patch(
                "archdots.utils.onboarding.shutil.which", side_effect=fake_which
            ), patch.object(
                Health, "get_packages", return_value=fake_health_scripts
            ), patch(
                "archdots.utils.onboarding.get_pending_packages",
                return_value={"apt": ["a", "b"], "custom": ["c"]},
            ), patch(
                "archdots.utils.onboarding.get_unmanaged_packages",
                return_value={"apt": ["u1", "u2", "u3", "u4", "u5"]},
            ), contextlib.redirect_stdout(buf):
                summary = run_post_init_summary(config_folder=cfg_dir)

            output = " ".join(buf.getvalue().split())
            self.assertTrue(summary["essential"]["git"])
            self.assertFalse(summary["essential"]["curl"])
            self.assertFalse(summary["essential"]["editor"])
            self.assertEqual(summary["pending_pkgs"], 3)
            self.assertEqual(summary["pending_health"], 2)
            self.assertEqual(summary["unmanaged_pkgs"], 5)

            self.assertIn("curl", output)
            self.assertIn("editor", output)
            self.assertIn("3", output)
            self.assertIn("2", output)
            self.assertIn("5", output)
            self.assertIn("dots pkg review", output)


if __name__ == "__main__":
    unittest.main()
