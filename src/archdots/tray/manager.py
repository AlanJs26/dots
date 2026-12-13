"""Helpers for managing and inspecting the optional dots-tray daemon."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from archdots.config.manager import ConfigManager
from archdots.config.tray import get_tray_config
from archdots.core.constants import CONFIG_FOLDER

console = Console()


@dataclass
class TrayInspection:
    """Snapshot of dots-tray installation, autostart, and runtime state."""

    binary_path: str | None
    pkg_in_config: bool
    health_in_config: bool
    autostart_configured: bool
    systemd_unit: bool
    running_pids: list[int]

    @property
    def is_installed(self) -> bool:
        return self.binary_path is not None

    @property
    def is_running(self) -> bool:
        return bool(self.running_pids)


def find_tray_binary() -> str | None:
    """Return path to dots-tray binary if installed on PATH or standard user bin dir."""
    found = shutil.which("dots-tray")
    if found:
        return found

    if sys.platform.startswith("win"):
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            candidate = Path(local_app) / "archdots" / "bin" / "dots-tray.exe"
            if candidate.is_file():
                return str(candidate)
    else:
        candidate = Path.home() / ".local" / "bin" / "dots-tray"
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def _systemd_service_path() -> Path:
    return Path.home() / ".config" / "systemd" / "user" / "dots-tray.service"


def has_systemd_user_service() -> bool:
    """Return True on Linux when dots-tray.service exists and systemctl is available."""
    if sys.platform.startswith("win"):
        return False
    return _systemd_service_path().is_file() and shutil.which("systemctl") is not None


def _is_systemd_enabled() -> bool:
    if not has_systemd_user_service():
        return False
    res = subprocess.run(
        ["systemctl", "--user", "is-enabled", "dots-tray.service"],
        capture_output=True,
        text=True,
        check=False,
    )
    return res.returncode == 0


def _is_windows_autostart_configured() -> bool:
    if not sys.platform.startswith("win"):
        return False
    try:
        import winreg  # type: ignore

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Run",
        ) as key:
            val, _ = winreg.QueryValueEx(key, "ArchdotsTray")
            return bool(val)
    except OSError:
        return False


def find_running_pids() -> list[int]:
    """Return PIDs of running dots-tray processes."""
    pids: list[int] = []
    if sys.platform.startswith("win"):
        res = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq dots-tray.exe", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            check=False,
        )
        for line in res.stdout.splitlines():
            parts = [p.strip('"') for p in line.split(",")]
            if len(parts) >= 2 and parts[0].lower() == "dots-tray.exe":
                try:
                    pids.append(int(parts[1]))
                except ValueError:
                    pass
        return pids

    proc_dir = Path("/proc")
    if proc_dir.is_dir():
        for entry in proc_dir.iterdir():
            if not entry.name.isdigit():
                continue
            try:
                comm = (entry / "comm").read_text(encoding="utf-8", errors="ignore").strip()
                if comm == "dots-tray":
                    pids.append(int(entry.name))
            except OSError:
                continue
    return pids


def inspect_tray() -> TrayInspection:
    """Inspect binary presence, config.yaml entries, autostart, and running PIDs."""
    config = ConfigManager().load()
    custom_pkgs = config.get("pkgs", {}).get("custom", []) if isinstance(config.get("pkgs"), dict) else []
    health_list = config.get("health") if isinstance(config.get("health"), list) else []

    pkg_in_config = isinstance(custom_pkgs, list) and "dots-tray" in custom_pkgs
    health_in_config = "dots-tray-setup" in health_list

    systemd_unit = has_systemd_user_service()
    autostart = (
        _is_windows_autostart_configured()
        if sys.platform.startswith("win")
        else _is_systemd_enabled()
    )

    return TrayInspection(
        binary_path=find_tray_binary(),
        pkg_in_config=pkg_in_config,
        health_in_config=health_in_config,
        autostart_configured=autostart,
        systemd_unit=systemd_unit,
        running_pids=find_running_pids(),
    )


def print_not_configured_notice() -> None:
    """Print setup instructions when dots-tray is not installed."""
    config_path = Path(CONFIG_FOLDER) / "config.yaml"
    body = (
        "[bold yellow]dots-tray is not installed or configured yet.[/]\n\n"
        f"To enable the optional system tray and notifications, edit [cyan]{config_path}[/] "
        "and add:\n\n"
        "[green]pkgs:\n"
        "  custom:\n"
        "    - dots-tray\n\n"
        "health:\n"
        "  - dots-tray-setup[/]\n\n"
        "Then run [bold cyan]dots sync[/] to install the binary and configure autostart."
    )
    console.print(Panel(body, title="dots tray", border_style="yellow"))


def print_tray_status() -> int:
    """Display tray installation, runtime, and configuration status."""
    info = inspect_tray()
    if not info.is_installed:
        print_not_configured_notice()
        return 1

    config = ConfigManager().load()
    tray_cfg = get_tray_config(config)

    table = Table(title="dots-tray status", show_header=False, box=None)
    table.add_row("Binary", f"[green]{info.binary_path}[/]")
    table.add_row(
        "Autostart",
        "[green]enabled[/]" if info.autostart_configured else "[yellow]not configured[/]",
    )
    if info.is_running:
        pid_str = ", ".join(str(p) for p in info.running_pids)
        table.add_row("Daemon", f"[green]running[/] (PID: {pid_str})")
    else:
        table.add_row("Daemon", "[yellow]stopped[/]")

    table.add_row("View mode", tray_cfg.view_mode)
    table.add_row("Check interval", f"{tray_cfg.check_interval_minutes} min")
    table.add_row(
        "Notifications",
        f"{'enabled' if tray_cfg.notifications.enabled else 'disabled'} "
        f"(every {tray_cfg.notifications.interval_hours}h)",
    )
    console.print(table)
    return 0


def start_tray() -> int:
    """Start dots-tray daemon via systemd user unit or detached background process."""
    info = inspect_tray()
    if not info.is_installed or info.binary_path is None:
        print_not_configured_notice()
        return 1

    if info.is_running:
        console.print(f"[yellow]dots-tray is already running[/] (PID: {', '.join(map(str, info.running_pids))})")
        return 0

    if info.systemd_unit:
        res = subprocess.run(["systemctl", "--user", "start", "dots-tray.service"], check=False)
        if res.returncode == 0:
            console.print("[green]Started dots-tray via systemd user service.[/]")
        return res.returncode

    if sys.platform.startswith("win"):
        creation_flags = getattr(subprocess, "DETACHED_PROCESS", 0x00000008) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200
        )
        subprocess.Popen(
            [info.binary_path],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creation_flags,
            close_fds=True,
        )
    else:
        subprocess.Popen(
            [info.binary_path],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            close_fds=True,
        )

    console.print("[green]Started dots-tray in background.[/]")
    return 0


def stop_tray() -> int:
    """Stop running dots-tray daemon."""
    info = inspect_tray()
    if not info.is_installed:
        print_not_configured_notice()
        return 1

    if info.systemd_unit:
        res = subprocess.run(["systemctl", "--user", "stop", "dots-tray.service"], check=False)
        if res.returncode == 0:
            console.print("[green]Stopped dots-tray service.[/]")
            return 0

    if not info.is_running:
        console.print("[yellow]dots-tray is not running.[/]")
        return 0

    if sys.platform.startswith("win"):
        res = subprocess.run(["taskkill", "/IM", "dots-tray.exe", "/F"], check=False, capture_output=True)
        if res.returncode == 0:
            console.print("[green]Stopped dots-tray.[/]")
        return res.returncode

    for pid in info.running_pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass

    for _ in range(20):
        if not find_running_pids():
            break
        time.sleep(0.1)

    console.print("[green]Stopped dots-tray.[/]")
    return 0


def restart_tray() -> int:
    """Restart dots-tray daemon."""
    info = inspect_tray()
    if not info.is_installed:
        print_not_configured_notice()
        return 1

    if info.systemd_unit:
        res = subprocess.run(["systemctl", "--user", "restart", "dots-tray.service"], check=False)
        if res.returncode == 0:
            console.print("[green]Restarted dots-tray service.[/]")
        return res.returncode

    stop_tray()
    return start_tray()
