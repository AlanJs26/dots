"""Lockfile management, git cloning/updating, and config manipulation for external repos."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import yaml

from archdots.config.manager import ConfigManager
from archdots.config.yaml_instance import yaml_rt
from archdots.core.constants import (
    CACHE_FOLDER,
    CONFIG_FOLDER,
    EXTERNAL_FOLDER,
    EXTERNAL_LOCK_FILE,
)
from archdots.core.exceptions import CommandException, SettingsException
from archdots.external.models import ExternalManifest, LockEntry, ResolvedExternalRepo
from archdots.external.parser import normalize_source, parse_external_config, validate_manifest
from archdots.ui.console import warn_console

_COMMIT_HASH_RE = re.compile(r"^[0-9a-fA-F]{7,40}$")


def _config_file_path() -> Path:
    return Path(CONFIG_FOLDER) / "config.yaml"


def _invalidate_caches() -> None:
    cfg_mgr = ConfigManager()
    cfg_mgr._config_memo = {}
    cfg_mgr._last_mtime = 0
    cache_dir = Path(CACHE_FOLDER)
    for name in ("config.yaml.cache", "command_tree.json", "metadata_dict.json"):
        p = cache_dir / name
        if p.is_file():
            p.unlink()


def load_lockfile() -> dict[str, LockEntry]:
    lock_path = Path(EXTERNAL_LOCK_FILE)
    if not lock_path.is_file():
        return {}
    try:
        data = yaml.safe_load(lock_path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError:
        return {}

    repos = data.get("repositories")
    if not isinstance(repos, dict):
        return {}

    entries: dict[str, LockEntry] = {}
    for name, raw in repos.items():
        if not isinstance(raw, dict):
            continue
        source = str(raw.get("source", ""))
        norm = str(raw.get("normalized_source", ""))
        folder = str(raw.get("folder", name))
        commit = str(raw.get("commit", ""))
        configured_revision = raw.get("configured_revision")
        if configured_revision is not None:
            configured_revision = str(configured_revision)
        entries[name] = LockEntry(
            name=name,
            source=source,
            normalized_source=norm,
            folder=folder,
            commit=commit,
            configured_revision=configured_revision,
        )
    return entries


def save_lockfile(entries: dict[str, LockEntry]) -> None:
    lock_path = Path(EXTERNAL_LOCK_FILE)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "repositories": {
            name: {
                "source": entry.source,
                "normalized_source": entry.normalized_source,
                "folder": entry.folder,
                "commit": entry.commit,
                "configured_revision": entry.configured_revision,
            }
            for name, entry in sorted(entries.items())
        }
    }
    lock_path.write_text(
        yaml.safe_dump(payload, sort_keys=False),
        encoding="utf-8",
    )


def _run_git(args: list[str], cwd: Path | None = None, check: bool = True) -> subprocess.CompletedProcess:
    cp = subprocess.run(
        ["git", *args],
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        check=False,
    )
    if check and cp.returncode != 0:
        raise CommandException(
            f"git {' '.join(args)} failed: {(cp.stderr or cp.stdout).strip()}"
        )
    return cp


def _find_git_folder_by_remote(normalized_source: str) -> Path | None:
    ext_root = Path(EXTERNAL_FOLDER)
    if not ext_root.is_dir():
        return None
    for child in sorted(ext_root.iterdir()):
        if not child.is_dir() or not (child / ".git").exists():
            continue
        cp = _run_git(["remote", "get-url", "origin"], cwd=child, check=False)
        if cp.returncode == 0 and cp.stdout.strip():
            _, remote_norm, _, _ = normalize_source(cp.stdout.strip())
            if remote_norm == normalized_source:
                return child
    return None


def resolve_active_repositories(
    config: dict[str, Any] | None = None,
    warn_missing_local: bool = False,
) -> list[ResolvedExternalRepo]:
    """Resolve external repositories declared in config.yaml.

    Zero-state safe: returns [] without creating config.yaml if it does not exist.
    Orphan folders in EXTERNAL_FOLDER not declared in config.yaml are ignored.
    """
    if config is None:
        if not _config_file_path().is_file():
            return []
        config = ConfigManager().load()

    specs = parse_external_config(config)
    if not specs:
        return []

    lock = load_lockfile()
    lock_by_norm = {entry.normalized_source: entry for entry in lock.values()}

    resolved: list[ResolvedExternalRepo] = []
    for spec in specs:
        if spec.is_local:
            local_dir = spec.local_path
            if local_dir is None or not local_dir.is_dir():
                if warn_missing_local:
                    warn_console.print(
                        f"warning: local external repository path does not exist: '{spec.raw_source}'"
                    )
                resolved.append(
                    ResolvedExternalRepo(
                        spec=spec,
                        manifest=None,
                        root_path=local_dir,
                        lock_entry=None,
                        status="missing_local",
                    )
                )
                continue

            try:
                manifest = validate_manifest(local_dir)
                resolved.append(
                    ResolvedExternalRepo(
                        spec=spec,
                        manifest=manifest,
                        root_path=local_dir,
                        lock_entry=None,
                        status="ok",
                    )
                )
            except SettingsException as e:
                if warn_missing_local:
                    warn_console.print(f"warning: {e}")
                resolved.append(
                    ResolvedExternalRepo(
                        spec=spec,
                        manifest=None,
                        root_path=local_dir,
                        lock_entry=None,
                        status="invalid_manifest",
                    )
                )
            continue

        lock_entry = lock_by_norm.get(spec.normalized_source)
        repo_dir: Path | None = None
        if lock_entry:
            candidate = Path(EXTERNAL_FOLDER) / lock_entry.folder
            if candidate.is_dir():
                repo_dir = candidate
        if repo_dir is None:
            repo_dir = _find_git_folder_by_remote(spec.normalized_source)

        if repo_dir is None or not repo_dir.is_dir():
            resolved.append(
                ResolvedExternalRepo(
                    spec=spec,
                    manifest=None,
                    root_path=None,
                    lock_entry=lock_entry,
                    status="not_installed",
                )
            )
            continue

        try:
            manifest = validate_manifest(repo_dir)
            resolved.append(
                ResolvedExternalRepo(
                    spec=spec,
                    manifest=manifest,
                    root_path=repo_dir,
                    lock_entry=lock_entry,
                    status="ok",
                )
            )
        except SettingsException as e:
            warn_console.print(f"warning: {e}")
            resolved.append(
                ResolvedExternalRepo(
                    spec=spec,
                    manifest=None,
                    root_path=repo_dir,
                    lock_entry=lock_entry,
                    status="invalid_manifest",
                )
            )

    return resolved


def _clone_and_checkout(
    clone_url: str,
    revision: str | None,
) -> tuple[Path, ExternalManifest, str]:
    ext_root = Path(EXTERNAL_FOLDER)
    ext_root.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_repo = Path(tmpdir) / "repo"
        _run_git(["clone", clone_url, str(tmp_repo)])
        if revision:
            _run_git(["checkout", revision], cwd=tmp_repo)

        manifest = validate_manifest(tmp_repo)
        head_commit = _run_git(["rev-parse", "HEAD"], cwd=tmp_repo).stdout.strip()

        target_dir = ext_root / manifest.name
        if target_dir.exists():
            cp = _run_git(["remote", "get-url", "origin"], cwd=target_dir, check=False)
            existing_url = cp.stdout.strip() if cp.returncode == 0 else ""
            _, existing_norm, _, _ = normalize_source(existing_url) if existing_url else (False, "", None, None)
            _, new_norm, _, _ = normalize_source(clone_url)
            if existing_norm and existing_norm != new_norm:
                raise SettingsException(
                    f"External repository name collision: '{manifest.name}' already exists from '{existing_url}'"
                )
            shutil.rmtree(target_dir)

        shutil.copytree(tmp_repo, target_dir)

    return target_dir, manifest, head_commit


def _update_existing_git_repo(
    repo_dir: Path,
    revision: str | None,
) -> tuple[ExternalManifest, str]:
    _run_git(["fetch", "--all", "--tags", "--prune"], cwd=repo_dir)
    if revision:
        _run_git(["checkout", revision], cwd=repo_dir)
        # If revision is a remote branch, fast-forward to origin/<revision>
        branch_check = _run_git(
            ["show-ref", "--verify", f"refs/remotes/origin/{revision}"],
            cwd=repo_dir,
            check=False,
        )
        if branch_check.returncode == 0:
            _run_git(["merge", "--ff-only", f"origin/{revision}"], cwd=repo_dir)
    else:
        # Advance current branch or origin HEAD
        sym_cp = _run_git(
            ["symbolic-ref", "--short", "HEAD"], cwd=repo_dir, check=False
        )
        if sym_cp.returncode == 0 and sym_cp.stdout.strip():
            branch = sym_cp.stdout.strip()
            _run_git(["merge", "--ff-only", f"origin/{branch}"], cwd=repo_dir)
        else:
            origin_head = _run_git(
                ["symbolic-ref", "refs/remotes/origin/HEAD"],
                cwd=repo_dir,
                check=False,
            )
            if origin_head.returncode == 0 and origin_head.stdout.strip():
                ref_name = origin_head.stdout.strip().removeprefix("refs/remotes/origin/")
                _run_git(["checkout", ref_name], cwd=repo_dir)
                _run_git(["merge", "--ff-only", f"origin/{ref_name}"], cwd=repo_dir)

    manifest = validate_manifest(repo_dir)
    head_commit = _run_git(["rev-parse", "HEAD"], cwd=repo_dir).stdout.strip()
    return manifest, head_commit


def update_externals(
    target_names: list[str] | None = None,
) -> list[tuple[str, str, str]]:
    """Sync/update declared git external repositories and update the lockfile.

    Local directory external repositories are skipped (never added to lockfile).
    Returns a list of (name, action, commit) tuples.
    """
    if not _config_file_path().is_file():
        return []

    config = ConfigManager().load(use_cache=False)
    specs = parse_external_config(config)
    lock = load_lockfile()
    lock_by_norm = {entry.normalized_source: entry for entry in lock.values()}
    new_lock: dict[str, LockEntry] = {}
    results: list[tuple[str, str, str]] = []
    targets = set(target_names) if target_names else None

    for spec in specs:
        if spec.is_local:
            continue

        existing_lock = lock_by_norm.get(spec.normalized_source)
        repo_dir: Path | None = None
        if existing_lock and (Path(EXTERNAL_FOLDER) / existing_lock.folder).is_dir():
            repo_dir = Path(EXTERNAL_FOLDER) / existing_lock.folder
        if repo_dir is None:
            repo_dir = _find_git_folder_by_remote(spec.normalized_source)

        existing_name = existing_lock.name if existing_lock else None
        if repo_dir and existing_name is None:
            try:
                existing_name = validate_manifest(repo_dir).name
            except SettingsException:
                existing_name = None

        if targets is not None:
            matches_target = (
                (existing_name and existing_name in targets)
                or spec.raw_source in targets
                or spec.normalized_source in targets
            )
            if not matches_target:
                if existing_lock:
                    new_lock[existing_lock.name] = existing_lock
                continue

        if repo_dir is None:
            assert spec.clone_url is not None
            target_dir, manifest, commit = _clone_and_checkout(
                spec.clone_url, spec.revision
            )
            new_lock[manifest.name] = LockEntry(
                name=manifest.name,
                source=spec.raw_source,
                normalized_source=spec.normalized_source,
                folder=target_dir.name,
                commit=commit,
                configured_revision=spec.revision,
            )
            results.append((manifest.name, "cloned", commit))
            continue

        if (
            spec.revision
            and _COMMIT_HASH_RE.match(spec.revision)
            and existing_lock
            and existing_lock.commit.startswith(spec.revision)
        ):
            manifest = validate_manifest(repo_dir)
            commit = _run_git(["rev-parse", "HEAD"], cwd=repo_dir).stdout.strip()
            action = "up-to-date"
        else:
            old_commit = existing_lock.commit if existing_lock else ""
            manifest, commit = _update_existing_git_repo(repo_dir, spec.revision)
            action = "up-to-date" if commit == old_commit else "updated"

        new_lock[manifest.name] = LockEntry(
            name=manifest.name,
            source=spec.raw_source,
            normalized_source=spec.normalized_source,
            folder=repo_dir.name,
            commit=commit,
            configured_revision=spec.revision,
        )
        results.append((manifest.name, action, commit))

    save_lockfile(new_lock)
    _invalidate_caches()
    return results


def _read_raw_config_rt() -> tuple[Path, Any]:
    cfg_path = _config_file_path()
    if not cfg_path.is_file():
        ConfigManager().load(use_cache=False)
    data = yaml_rt.load(cfg_path.read_text(encoding="utf-8"))
    if data is None:
        from ruamel.yaml.comments import CommentedMap

        data = CommentedMap()
    return cfg_path, data


def _entry_matches_source(entry: Any, target_norm: str) -> bool:
    try:
        from archdots.external.parser import _parse_single_entry

        spec = _parse_single_entry(entry)
        return spec.normalized_source == target_norm
    except Exception:
        return False


def add_external(raw_source: str, revision: str | None = None) -> tuple[str, bool]:
    """Install/validate an external repository and persist it to config.yaml + lockfile.

    Returns (repo_name_or_source, is_local).
    """
    is_local, norm_source, clone_url, local_path = normalize_source(raw_source)

    if is_local:
        assert local_path is not None
        if local_path.is_dir():
            manifest = validate_manifest(local_path)
            display_name = manifest.name
        else:
            warn_console.print(
                f"warning: local external path does not exist yet: '{raw_source}'"
            )
            display_name = raw_source
    else:
        assert clone_url is not None
        target_dir, manifest, commit = _clone_and_checkout(clone_url, revision)
        lock = load_lockfile()
        lock[manifest.name] = LockEntry(
            name=manifest.name,
            source=raw_source,
            normalized_source=norm_source,
            folder=target_dir.name,
            commit=commit,
            configured_revision=revision,
        )
        save_lockfile(lock)
        display_name = manifest.name

    cfg_path, data = _read_raw_config_rt()
    ext_list = data.get("external")
    if ext_list is None:
        ext_list = []
        data["external"] = ext_list

    new_item: Any = {raw_source: {"revision": revision}} if revision else raw_source
    replaced = False
    for idx, existing in enumerate(ext_list):
        if _entry_matches_source(existing, norm_source):
            if revision:
                if isinstance(existing, dict) and raw_source in existing and isinstance(existing[raw_source], dict):
                    existing[raw_source]["revision"] = revision
                else:
                    ext_list[idx] = new_item
            replaced = True
            break
    if not replaced:
        ext_list.append(new_item)

    with open(cfg_path, "w", encoding="utf-8") as f:
        yaml_rt.dump(data, f)
    _invalidate_caches()
    return display_name, is_local


def remove_external(target: str) -> str:
    """Remove an external repository by manifest name or source from config, disk (if git), and lockfile."""
    resolved = resolve_active_repositories()
    matched = next(
        (
            repo
            for repo in resolved
            if (repo.manifest and repo.manifest.name == target)
            or repo.spec.raw_source == target
            or repo.spec.normalized_source == normalize_source(target)[1]
        ),
        None,
    )
    if matched is None:
        raise SettingsException(f"Unknown external repository: '{target}'")

    cfg_path, data = _read_raw_config_rt()
    ext_list = data.get("external")
    if isinstance(ext_list, list):
        data["external"] = [
            item
            for item in ext_list
            if not _entry_matches_source(item, matched.spec.normalized_source)
        ]
        with open(cfg_path, "w", encoding="utf-8") as f:
            yaml_rt.dump(data, f)

    if not matched.spec.is_local:
        if matched.root_path and matched.root_path.is_dir():
            ext_root = Path(EXTERNAL_FOLDER).resolve()
            if ext_root in matched.root_path.resolve().parents:
                shutil.rmtree(matched.root_path)

        lock = load_lockfile()
        to_delete = [
            k
            for k, v in lock.items()
            if v.normalized_source == matched.spec.normalized_source
            or (matched.manifest and k == matched.manifest.name)
        ]
        if to_delete:
            for k in to_delete:
                del lock[k]
            save_lockfile(lock)

    _invalidate_caches()
    return matched.manifest.name if matched.manifest else matched.spec.raw_source
