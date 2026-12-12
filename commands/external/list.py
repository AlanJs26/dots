"""
ARCHDOTS
help: list configured external repositories
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

from rich import print
from rich.table import Table
from archdots.external.manager import resolve_active_repositories
from archdots.ui.console import print_title

repos = resolve_active_repositories(warn_missing_local=True)

if not repos:
    print("[yellow]No external repositories configured[/]")
else:
    print_title("External Repositories")
    table = Table(show_header=True)
    table.add_column("Name", style="cyan")
    table.add_column("Type")
    table.add_column("Source")
    table.add_column("Revision")
    table.add_column("Status")

    for repo in repos:
        name = repo.manifest.name if repo.manifest else "-"
        repo_type = "local" if repo.spec.is_local else "git"
        if repo.spec.is_local:
            rev = "local"
        elif repo.lock_entry and repo.lock_entry.commit:
            short_commit = repo.lock_entry.commit[:8]
            rev = (
                f"{short_commit} ({repo.spec.revision})"
                if repo.spec.revision
                else short_commit
            )
        else:
            rev = repo.spec.revision or "-"

        status_color = {
            "ok": "[green]installed[/]",
            "not_installed": "[yellow]not installed[/]",
            "missing_local": "[yellow]missing local path[/]",
            "invalid_manifest": "[red]invalid manifest[/]",
        }.get(repo.status, repo.status)

        table.add_row(name, repo_type, repo.spec.raw_source, rev, status_color)

    print(table)
