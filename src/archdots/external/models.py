"""Data models for external repositories, manifests, filters, and lockfile entries."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

EXTERNAL_NAME_REGEX = re.compile(r"^[a-zA-Z_-]+$")


@dataclass
class CategoryFilter:
    exclude_all: bool = False
    exclude: list[str] = field(default_factory=list)
    include_all: bool = False
    include: list[str] = field(default_factory=list)

    def allows_item(self, name: str) -> bool:
        """Evaluate exclude then include for exact package or health script names."""
        allowed = True
        if self.exclude_all or name in self.exclude:
            allowed = False
        if self.include_all or name in self.include:
            allowed = True
        return allowed

    def allows_command(self, dotted_command: str) -> bool:
        """Evaluate exclude then include for dotted command paths (with prefix matching)."""

        def matches(patterns: list[str]) -> bool:
            for pat in patterns:
                if pat == "all" or dotted_command == pat or dotted_command.startswith(pat + "."):
                    return True
            return False

        allowed = True
        if self.exclude_all or matches(self.exclude):
            allowed = False
        if self.include_all or matches(self.include):
            allowed = True
        return allowed


@dataclass
class ExternalRepoSpec:
    raw_source: str
    normalized_source: str
    clone_url: str | None
    local_path: Path | None
    is_local: bool
    revision: str | None = None
    packages_filter: CategoryFilter = field(default_factory=CategoryFilter)
    health_filter: CategoryFilter = field(default_factory=CategoryFilter)
    commands_filter: CategoryFilter = field(default_factory=CategoryFilter)


@dataclass
class ExternalManifest:
    name: str
    description: str


@dataclass
class LockEntry:
    name: str
    source: str
    normalized_source: str
    folder: str
    commit: str
    configured_revision: str | None = None


@dataclass
class ResolvedExternalRepo:
    spec: ExternalRepoSpec
    manifest: ExternalManifest | None
    root_path: Path | None
    lock_entry: LockEntry | None
    status: str  # "ok", "missing_local", "not_installed", "invalid_manifest"
