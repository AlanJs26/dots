"""Configuration models and defaults for the optional dots-tray daemon."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


@dataclass
class ThresholdCategoryConfig:
    """Notification thresholds for pending and unmanaged items in a category."""

    pending: int = 1
    unmanaged: int = 5


@dataclass
class TrayThresholdsConfig:
    """Per-category thresholds for triggering desktop notifications."""

    packages: ThresholdCategoryConfig = field(
        default_factory=lambda: ThresholdCategoryConfig(pending=1, unmanaged=5)
    )
    files: ThresholdCategoryConfig = field(
        default_factory=lambda: ThresholdCategoryConfig(pending=1, unmanaged=5)
    )
    health: ThresholdCategoryConfig = field(
        default_factory=lambda: ThresholdCategoryConfig(pending=1, unmanaged=1)
    )


@dataclass
class TrayNotificationsConfig:
    """Notification behavior configuration."""

    enabled: bool = True
    interval_hours: float = 6.0
    thresholds: TrayThresholdsConfig = field(default_factory=TrayThresholdsConfig)


@dataclass
class TrayConfig:
    """Top-level `tray:` configuration loaded from config.yaml."""

    view_mode: Literal["ui", "terminal"] = "ui"
    check_interval_minutes: int = 30
    terminal: str | None = None
    editor: str | None = None
    notifications: TrayNotificationsConfig = field(default_factory=TrayNotificationsConfig)


def _parse_int(value: Any, default: int, minimum: int = 0) -> int:
    try:
        parsed = int(value)
        return max(minimum, parsed)
    except (TypeError, ValueError):
        return default


def _parse_float(value: Any, default: float, minimum: float = 0.0) -> float:
    try:
        parsed = float(value)
        return max(minimum, parsed)
    except (TypeError, ValueError):
        return default


def _parse_category(raw: Any, defaults: ThresholdCategoryConfig) -> ThresholdCategoryConfig:
    if not isinstance(raw, dict):
        return ThresholdCategoryConfig(pending=defaults.pending, unmanaged=defaults.unmanaged)
    return ThresholdCategoryConfig(
        pending=_parse_int(raw.get("pending"), defaults.pending, minimum=0),
        unmanaged=_parse_int(raw.get("unmanaged"), defaults.unmanaged, minimum=0),
    )


def get_tray_config(config: dict[str, Any] | None = None) -> TrayConfig:
    """Extract `TrayConfig` from a loaded archdots config mapping with safe defaults."""
    raw_tray = config.get("tray") if isinstance(config, dict) else None
    if not isinstance(raw_tray, dict):
        return TrayConfig()

    raw_view_mode = raw_tray.get("view_mode")
    view_mode: Literal["ui", "terminal"] = (
        raw_view_mode if raw_view_mode in ("ui", "terminal") else "ui"
    )

    check_interval = _parse_int(raw_tray.get("check_interval_minutes"), 30, minimum=1)

    terminal = raw_tray.get("terminal")
    terminal_val = str(terminal).strip() if isinstance(terminal, str) and terminal.strip() else None

    editor = raw_tray.get("editor")
    editor_val = str(editor).strip() if isinstance(editor, str) and editor.strip() else None

    raw_notif = raw_tray.get("notifications")
    if not isinstance(raw_notif, dict):
        notifications = TrayNotificationsConfig()
    else:
        enabled = raw_notif.get("enabled")
        enabled_val = enabled if isinstance(enabled, bool) else True
        interval_hours = _parse_float(raw_notif.get("interval_hours"), 6.0, minimum=0.1)

        default_thresholds = TrayThresholdsConfig()
        raw_thresholds = raw_notif.get("thresholds")
        if not isinstance(raw_thresholds, dict):
            thresholds = default_thresholds
        else:
            thresholds = TrayThresholdsConfig(
                packages=_parse_category(raw_thresholds.get("packages"), default_thresholds.packages),
                files=_parse_category(raw_thresholds.get("files"), default_thresholds.files),
                health=_parse_category(raw_thresholds.get("health"), default_thresholds.health),
            )

        notifications = TrayNotificationsConfig(
            enabled=enabled_val,
            interval_hours=interval_hours,
            thresholds=thresholds,
        )

    return TrayConfig(
        view_mode=view_mode,
        check_interval_minutes=check_interval,
        terminal=terminal_val,
        editor=editor_val,
        notifications=notifications,
    )
