"""Manifest validation and config.yaml parsing for external repositories."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from archdots.core.constants import CONFIG_FOLDER
from archdots.core.exceptions import SettingsException
from archdots.external.models import (
    EXTERNAL_NAME_REGEX,
    CategoryFilter,
    ExternalManifest,
    ExternalRepoSpec,
)

_GITHUB_URL_REGEX = re.compile(
    r"^https?://(?:www\.)?github\.com/(?P<user>[^/]+)/(?P<repo>[^/]+?)(?:\.git)?/?$",
    re.IGNORECASE,
)
_GITHUB_SCP_REGEX = re.compile(
    r"^git@github\.com:(?P<user>[^/]+)/(?P<repo>[^/]+?)(?:\.git)?$",
    re.IGNORECASE,
)
_GITHUB_SHORTHAND_REGEX = re.compile(r"^(?P<user>[A-Za-z0-9_.-]+)/(?P<repo>[A-Za-z0-9_.-]+)$")
_WIN_DRIVE_REGEX = re.compile(r"^[a-zA-Z]:[\\/]")


def validate_manifest(repo_dir: Path) -> ExternalManifest:
    """Validate and return ExternalManifest from <repo_dir>/external.yaml."""
    manifest_path = repo_dir / "external.yaml"
    if not manifest_path.is_file():
        raise SettingsException(
            f"Missing required 'external.yaml' in external repository '{repo_dir}'"
        )

    try:
        data = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise SettingsException(
            f"Invalid YAML in '{manifest_path}': {e}"
        ) from e

    if not isinstance(data, dict):
        raise SettingsException(f"Invalid 'external.yaml' in '{repo_dir}': expected a mapping")

    name = data.get("name")
    if not isinstance(name, str) or not EXTERNAL_NAME_REGEX.match(name):
        raise SettingsException(
            f"Invalid 'name' in '{manifest_path}': {name!r}. "
            "Must match ^[a-zA-Z_-]+$ (letters, '-' and '_' only)."
        )

    description = data.get("description")
    if not isinstance(description, str) or not description.strip():
        raise SettingsException(
            f"Missing or invalid 'description' in '{manifest_path}'."
        )

    return ExternalManifest(name=name, description=description.strip())


def normalize_source(raw_source: str) -> tuple[bool, str, str | None, Path | None]:
    """Normalize an external repository source string.

    Returns:
        (is_local, normalized_source, clone_url, local_path)
    """
    raw = raw_source.strip()
    if (
        raw == "~"
        or raw.startswith(("/", "~/", "~\\", "./", "../"))
        or _WIN_DRIVE_REGEX.match(raw)
    ):
        if raw.startswith(("./", "../")):
            local_path = (Path(CONFIG_FOLDER) / raw).resolve()
        else:
            local_path = Path(raw).expanduser()
        return True, str(local_path), None, local_path

    if match := _GITHUB_URL_REGEX.match(raw):
        user = match.group("user")
        repo = match.group("repo")
        clone_url = f"https://github.com/{user}/{repo}.git"
        norm = f"github.com/{user.lower()}/{repo.lower()}"
        return False, norm, clone_url, None

    if match := _GITHUB_SCP_REGEX.match(raw):
        user = match.group("user")
        repo = match.group("repo")
        norm = f"github.com/{user.lower()}/{repo.lower()}"
        return False, norm, raw, None

    if "://" not in raw and not raw.startswith("git@"):
        if match := _GITHUB_SHORTHAND_REGEX.match(raw):
            user = match.group("user")
            repo = match.group("repo").removesuffix(".git")
            clone_url = f"https://github.com/{user}/{repo}.git"
            norm = f"github.com/{user.lower()}/{repo.lower()}"
            return False, norm, clone_url, None

    norm = raw.rstrip("/")
    if norm.endswith(".git"):
        norm = norm[:-4]
    return False, norm, raw, None


def _extract_category_values(block: Any, keys: tuple[str, ...]) -> tuple[bool, list[str]]:
    if not isinstance(block, dict):
        return False, []
    raw_val = None
    for k in keys:
        if k in block:
            raw_val = block[k]
            break
    if raw_val is None:
        return False, []
    if isinstance(raw_val, str):
        if raw_val.strip().lower() == "all":
            return True, []
        return False, [raw_val.strip()] if raw_val.strip() else []
    if isinstance(raw_val, list):
        items = [str(item).strip() for item in raw_val if item is not None and str(item).strip()]
        if any(item.lower() == "all" for item in items):
            return True, [item for item in items if item.lower() != "all"]
        return False, items
    raise SettingsException(
        f"Invalid filter value for {keys[0]}: expected 'all' or list of names, got {type(raw_val).__name__}"
    )


def _build_filters(options: dict[str, Any]) -> tuple[CategoryFilter, CategoryFilter, CategoryFilter]:
    exclude_block = options.get("exclude") or {}
    include_block = options.get("include") or {}
    if exclude_block and not isinstance(exclude_block, dict):
        raise SettingsException("'exclude' in external entry must be a mapping")
    if include_block and not isinstance(include_block, dict):
        raise SettingsException("'include' in external entry must be a mapping")

    pkg_ex_all, pkg_ex = _extract_category_values(exclude_block, ("package", "packages"))
    pkg_in_all, pkg_in = _extract_category_values(include_block, ("package", "packages"))

    hl_ex_all, hl_ex = _extract_category_values(exclude_block, ("health", "healths"))
    hl_in_all, hl_in = _extract_category_values(include_block, ("health", "healths"))

    cmd_ex_all, cmd_ex = _extract_category_values(exclude_block, ("command", "commands"))
    cmd_in_all, cmd_in = _extract_category_values(include_block, ("command", "commands"))

    return (
        CategoryFilter(pkg_ex_all, pkg_ex, pkg_in_all, pkg_in),
        CategoryFilter(hl_ex_all, hl_ex, hl_in_all, hl_in),
        CategoryFilter(cmd_ex_all, cmd_ex, cmd_in_all, cmd_in),
    )


def _parse_single_entry(entry: Any) -> ExternalRepoSpec:
    options: dict[str, Any] = {}
    if isinstance(entry, str):
        raw_source = entry
    elif isinstance(entry, dict):
        option_keys = {"revision", "exclude", "include"}
        if any(k in entry for k in ("source", "url", "path")):
            raw_source = entry.get("source") or entry.get("url") or entry.get("path")
            options = {k: v for k, v in entry.items() if k in option_keys}
        elif len(entry) == 1:
            raw_source, nested = next(iter(entry.items()))
            if nested is None:
                options = {}
            elif isinstance(nested, dict):
                options = nested
            else:
                raise SettingsException(
                    f"Invalid options for external '{raw_source}': expected mapping"
                )
        else:
            source_candidates = [k for k in entry.keys() if k not in option_keys]
            if len(source_candidates) != 1:
                raise SettingsException(
                    f"Invalid external repository entry in config.yaml: {entry}"
                )
            raw_source = source_candidates[0]
            if isinstance(entry.get(raw_source), dict):
                options = dict(entry[raw_source])
            else:
                options = {k: v for k, v in entry.items() if k in option_keys}
    else:
        raise SettingsException(
            f"Invalid external repository entry type: {type(entry).__name__}"
        )

    if not isinstance(raw_source, str) or not raw_source.strip():
        raise SettingsException("External repository source must be a non-empty string")

    raw_source = raw_source.strip()
    is_local, norm_source, clone_url, local_path = normalize_source(raw_source)
    revision = options.get("revision")
    if revision is not None:
        revision = str(revision).strip() or None

    pkg_filter, health_filter, cmd_filter = _build_filters(options)

    return ExternalRepoSpec(
        raw_source=raw_source,
        normalized_source=norm_source,
        clone_url=clone_url,
        local_path=local_path,
        is_local=is_local,
        revision=revision,
        packages_filter=pkg_filter,
        health_filter=health_filter,
        commands_filter=cmd_filter,
    )


def parse_external_config(config: dict[str, Any]) -> list[ExternalRepoSpec]:
    """Parse the 'external' list in config.yaml into ExternalRepoSpec instances."""
    raw_external = config.get("external")
    if raw_external is None:
        return []
    if not isinstance(raw_external, list):
        raise SettingsException("'external' section in config.yaml must be a list")

    return [_parse_single_entry(item) for item in raw_external]
