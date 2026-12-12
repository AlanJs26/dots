"""
ARCHDOTS
help: show detailed information about an external repository
arguments:
  - name: name
    required: false
    type: str
    help: external repository name or source
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

import sys
from rich import print
from rich.text import Text
from archdots.external.discovery import list_repo_commands
from archdots.external.manager import resolve_active_repositories
from archdots.packages.package import get_packages
from archdots.ui.pager import print_paged
from archdots.ui.prompts import PromptSession

repos = resolve_active_repositories(warn_missing_local=True)
installed_repos = [r for r in repos if r.status == "ok" and r.manifest is not None]

if not installed_repos:
    print("[yellow]No installed external repositories found[/]")
    sys.exit(0)

target = args.get("name")
if target:
    selected = next(
        (
            r
            for r in installed_repos
            if (r.manifest and r.manifest.name == target) or r.spec.raw_source == target
        ),
        None,
    )
    if selected is None:
        print(f'[red]unknown external repository "{target}"[/]')
        sys.exit(1)
else:
    selected = PromptSession().choose(
        message="Choose external repository to view info",
        choices=installed_repos,
        to_str=lambda r: r.manifest.name if r.manifest else r.spec.raw_source,
    )
    if not selected:
        sys.exit(0)

assert selected.manifest is not None and selected.root_path is not None


def make_aligned(key: str, value: str) -> Text:
    line = Text()
    line.append(f"{key:<20}", style="cyan")
    line.append(": ", style="white")
    line.append(value, style="green")
    return line


pkg_dir = selected.root_path / "packages"
all_pkgs = get_packages(pkg_dir, ignore_platform=True, kind="custom") if pkg_dir.is_dir() else []
active_pkgs = [p.name for p in all_pkgs if selected.spec.packages_filter.allows_item(p.name)]
excluded_pkgs = [p.name for p in all_pkgs if not selected.spec.packages_filter.allows_item(p.name)]

hl_dir = selected.root_path / "health"
all_hl = get_packages(hl_dir, ignore_platform=True, kind="health") if hl_dir.is_dir() else []
active_hl = [h.name for h in all_hl if selected.spec.health_filter.allows_item(h.name)]
excluded_hl = [h.name for h in all_hl if not selected.spec.health_filter.allows_item(h.name)]

active_cmds, excluded_cmds = list_repo_commands(
    selected.root_path / "commands",
    selected.spec.commands_filter,
)

lines = [
    make_aligned("name", selected.manifest.name),
    make_aligned("description", selected.manifest.description),
    make_aligned("type", "local" if selected.spec.is_local else "git"),
    make_aligned("source", selected.spec.raw_source),
    make_aligned("path", str(selected.root_path)),
    make_aligned("configured_revision", selected.spec.revision or "-"),
    make_aligned(
        "locked_commit",
        selected.lock_entry.commit if selected.lock_entry else ("local" if selected.spec.is_local else "-"),
    ),
    make_aligned("packages", ", ".join(active_pkgs) or "-"),
    make_aligned("excluded_packages", ", ".join(excluded_pkgs) or "-"),
    make_aligned("health", ", ".join(active_hl) or "-"),
    make_aligned("excluded_health", ", ".join(excluded_hl) or "-"),
    make_aligned("commands", ", ".join(active_cmds) or "-"),
    make_aligned("excluded_commands", ", ".join(excluded_cmds) or "-"),
]

print_paged(*lines, sep="\n")
