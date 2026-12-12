"""Path utilities."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from archdots.core.platforms.registry import get_current_platform


def _normalize_path_entry(entry: str) -> str:
    return os.path.normcase(os.path.normpath(entry))


def _read_windows_registry_paths() -> list[str]:
    """Read Machine and User Path entries from the Windows registry."""
    if sys.platform != "win32":
        return []

    import winreg

    entries: list[str] = []
    locations = (
        (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
        (winreg.HKEY_CURRENT_USER, r"Environment"),
    )
    for root, subkey in locations:
        try:
            with winreg.OpenKey(root, subkey) as key:
                value, _ = winreg.QueryValueEx(key, "Path")
                if isinstance(value, str):
                    for part in value.split(os.pathsep):
                        expanded = os.path.expandvars(part.strip())
                        if expanded:
                            entries.append(expanded)
        except OSError:
            continue
    return entries


def refresh_session_path() -> str:
    """Refresh ``os.environ['PATH']`` with user binary directories created during the session.

    Returns:
        The updated PATH string.
    """
    current_platform = get_current_platform()
    home = Path.home()

    candidates: list[Path] = []
    registry_entries: list[str] = []

    if current_platform.supports("windows"):
        registry_entries.extend(_read_windows_registry_paths())
        candidates.extend(
            [
                home / ".local" / "bin",
                home / ".cargo" / "bin",
                home / "scoop" / "shims",
            ]
        )
        if appdata := os.environ.get("APPDATA"):
            candidates.append(Path(appdata) / "npm")
        if localappdata := os.environ.get("LOCALAPPDATA"):
            candidates.append(Path(localappdata) / "Microsoft" / "WinGet" / "Links")
    else:
        candidates.extend(
            [
                home / ".local" / "bin",
                home / ".cargo" / "bin",
                home / ".npm-global" / "bin",
                home / "go" / "bin",
                Path("/snap/bin"),
            ]
        )
        if npm_prefix := os.environ.get("NPM_CONFIG_PREFIX"):
            candidates.insert(2, Path(npm_prefix) / "bin")

    existing_entries = [
        entry for entry in os.environ.get("PATH", "").split(os.pathsep) if entry
    ]
    seen = {_normalize_path_entry(entry) for entry in existing_entries}

    prepend_entries: list[str] = []
    for candidate in candidates:
        if candidate.is_dir():
            candidate_str = str(candidate)
            norm = _normalize_path_entry(candidate_str)
            if norm not in seen:
                seen.add(norm)
                prepend_entries.append(candidate_str)

    append_entries: list[str] = []
    for entry in registry_entries:
        norm = _normalize_path_entry(entry)
        if norm not in seen:
            seen.add(norm)
            append_entries.append(entry)

    updated_entries = [*prepend_entries, *existing_entries, *append_entries]
    updated_path = os.pathsep.join(updated_entries)
    os.environ["PATH"] = updated_path
    return updated_path
