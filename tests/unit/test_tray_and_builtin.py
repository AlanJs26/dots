import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from archdots.config.tray import get_tray_config
from archdots.external.discovery import get_all_custom_packages, get_all_health_packages
from archdots.ui.stream import (
    STREAM_PREFIX,
    emit_diff_stat,
    emit_done,
    emit_phase,
    emit_progress,
    emit_prompt_confirm,
    set_stream_enabled,
)


class TestTrayConfig(unittest.TestCase):
    def test_defaults_when_missing(self):
        cfg = get_tray_config({})
        self.assertEqual(cfg.view_mode, "ui")
        self.assertEqual(cfg.check_interval_minutes, 30)
        self.assertIsNone(cfg.terminal)
        self.assertIsNone(cfg.editor)
        self.assertTrue(cfg.notifications.enabled)
        self.assertEqual(cfg.notifications.interval_hours, 6.0)
        self.assertEqual(cfg.notifications.thresholds.packages.pending, 1)
        self.assertEqual(cfg.notifications.thresholds.packages.unmanaged, 5)
        self.assertEqual(cfg.notifications.thresholds.files.pending, 1)
        self.assertEqual(cfg.notifications.thresholds.files.unmanaged, 5)
        self.assertEqual(cfg.notifications.thresholds.health.pending, 1)
        self.assertEqual(cfg.notifications.thresholds.health.unmanaged, 1)

    def test_partial_overrides_and_validation(self):
        cfg = get_tray_config(
            {
                "tray": {
                    "view_mode": "terminal",
                    "check_interval_minutes": 0,
                    "terminal": "kitty",
                    "notifications": {
                        "enabled": False,
                        "interval_hours": 12,
                        "thresholds": {"packages": {"pending": 3}},
                    },
                }
            }
        )
        self.assertEqual(cfg.view_mode, "terminal")
        self.assertEqual(cfg.check_interval_minutes, 1)
        self.assertEqual(cfg.terminal, "kitty")
        self.assertFalse(cfg.notifications.enabled)
        self.assertEqual(cfg.notifications.interval_hours, 12.0)
        self.assertEqual(cfg.notifications.thresholds.packages.pending, 3)
        self.assertEqual(cfg.notifications.thresholds.packages.unmanaged, 5)


class TestBuiltinRegistryDiscovery(unittest.TestCase):
    def test_discovers_builtin_dots_tray_and_setup(self):
        with tempfile.TemporaryDirectory() as tmp:
            empty_local = Path(tmp) / "empty"
            empty_local.mkdir()
            with (
                patch("archdots.external.discovery.PACKAGES_FOLDER", str(empty_local)),
                patch("archdots.external.discovery.HEALTH_FOLDER", str(empty_local)),
                patch("archdots.external.discovery.resolve_active_repositories", return_value=[]),
            ):
                custom_pkgs = get_all_custom_packages(ignore_platform=False)
                health_pkgs = get_all_health_packages(ignore_platform=False)

        custom_names = {p.name for p in custom_pkgs}
        health_names = {p.name for p in health_pkgs}
        self.assertIn("dots-tray", custom_names)
        self.assertIn("dots-tray-setup", health_names)

        setup_pkg = next(p for p in health_pkgs if p.name == "dots-tray-setup")
        self.assertIn("custom:dots-tray", setup_pkg.depends)

    def test_local_package_overrides_builtin(self):
        with tempfile.TemporaryDirectory() as tmp:
            local_pkgs = Path(tmp) / "packages"
            override = local_pkgs / "dots-tray"
            override.mkdir(parents=True)
            (override / "PKGBUILD").write_text(
                "description='local override'\nurl=''\ndepends=()\nsource=()\nplatform='linux'\n"
                "install() { true; }\nuninstall() { true; }\ncheck() { true; }\n",
                encoding="utf-8",
            )
            with (
                patch("archdots.external.discovery.PACKAGES_FOLDER", str(local_pkgs)),
                patch("archdots.external.discovery.resolve_active_repositories", return_value=[]),
            ):
                custom_pkgs = get_all_custom_packages(ignore_platform=True)

        matches = [p for p in custom_pkgs if p.name == "dots-tray"]
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0].description, "local override")


class TestStreamEvents(unittest.TestCase):
    def test_emit_ndjson_events(self):
        buf = io.StringIO()
        try:
            set_stream_enabled(True)
            with redirect_stdout(buf):
                emit_phase("files", "Syncing files")
                emit_progress("Adding ~/.zshrc", 1, 3)
                emit_diff_stat([{"path": "config.yaml", "added": 2, "deleted": 1}], "1 file changed")
                emit_prompt_confirm("Push changes?", default=True)
                emit_done(success=True, needs_review=True)
        finally:
            set_stream_enabled(False)

        lines = [line for line in buf.getvalue().splitlines() if line.strip()]
        self.assertEqual(len(lines), 5)
        for line in lines:
            self.assertTrue(line.startswith(STREAM_PREFIX))
        parsed = [json.loads(line.removeprefix(STREAM_PREFIX)) for line in lines]
        self.assertEqual(parsed[0]["type"], "phase")
        self.assertEqual(parsed[1]["current"], 1)
        self.assertEqual(parsed[1]["total"], 3)
        self.assertEqual(parsed[2]["type"], "diff_stat")
        self.assertEqual(parsed[3]["type"], "prompt_confirm")
        self.assertTrue(parsed[4]["needs_review"])


if __name__ == "__main__":
    unittest.main()
