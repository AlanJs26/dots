"""Onboarding helpers for SSH/GitHub CLI setup and post-init health diagnostics."""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
from pathlib import Path
from typing import Any

from rich import print
from rich.panel import Panel

from archdots.core.constants import CONFIG_FOLDER, MODULE_PATH
from archdots.packages.dependencies import split_external_dependencies
from archdots.packages.filters import get_pending_packages, get_unmanaged_packages
from archdots.packages.managers import Health
from archdots.packages.package import get_packages
from archdots.ui.console import print_title, warn_console
from archdots.ui.prompts import PromptSession
from archdots.utils.path_utils import refresh_session_path


def is_network_git_remote(url: str) -> bool:
    """Return True when url points to a network git remote rather than a local path."""
    if not url or not isinstance(url, str):
        return False
    stripped = url.strip()
    if not stripped or stripped.startswith("file://"):
        return False
    if Path(stripped).expanduser().exists():
        return False
    return True


def _detect_terminal_editor() -> str | None:
    for env_var in ("EDITOR", "VISUAL"):
        val = os.environ.get(env_var, "").strip()
        if val:
            binary = shlex.split(val)[0]
            if shutil.which(binary):
                return binary
    for candidate in ("nvim", "vim", "vi", "nano", "helix", "hx", "micro"):
        if shutil.which(candidate):
            return candidate
    return None


def _install_gh_package(
    optional_pkgs_dir: Path | None = None,
    default_pkgs_dir: Path | None = None,
) -> bool:
    opt_dir = optional_pkgs_dir or (Path(MODULE_PATH) / "default_packages" / "_optional")
    def_dir = default_pkgs_dir or (Path(MODULE_PATH) / "default_packages")

    opt_pkgs = get_packages(opt_dir) if opt_dir.exists() else []
    def_pkgs = get_packages(def_dir) if def_dir.exists() else []
    gh_pkg = next((pkg for pkg in opt_pkgs if pkg.name == "gh"), None)
    if gh_pkg is None:
        warn_console.print("Optional 'gh' package definition not found for this platform.")
        return False

    ext_deps_by_pm, sorted_pkgs = split_external_dependencies(
        [gh_pkg],
        [*def_pkgs, *opt_pkgs],
        all_health_packages=[],
        include_inverse=False,
    )
    for pm, deps in ext_deps_by_pm.items():
        if pm.name in ("custom", "health"):
            continue
        missing = set(deps).difference(pm.get_installed(by_user=False))
        if missing:
            pm.install(list(missing))
            refresh_session_path()

    for pkg in sorted_pkgs:
        if not pkg.check(supress_output=True):
            try:
                pkg.install()
            except Exception as e:
                warn_console.print(f"Failed to install '{pkg.name}': {e}")
                return False
            refresh_session_path()

    return shutil.which("gh") is not None


def prompt_ssh_setup(
    session: PromptSession | None = None,
    optional_pkgs_dir: Path | None = None,
    default_pkgs_dir: Path | None = None,
    non_interactive: bool = False,
) -> str:
    """Prompt the user to configure SSH authentication via gh CLI, ssh-keygen, or skip."""
    if non_interactive:
        return "skip"

    active_session = session or PromptSession()
    if active_session.non_interactive:
        return "skip"

    opt_skip = "Skip (do not configure SSH key)"
    opt_gh = "Use GitHub CLI (gh) to authenticate and configure SSH"
    opt_manual = "Manual SSH key generation (ssh-keygen)"

    choice = active_session.choose(
        message="Configure SSH authentication for private remote repository?",
        choices=[opt_skip, opt_gh, opt_manual],
        default=opt_skip,
    )

    if choice == opt_gh:
        if shutil.which("gh") is None:
            print_title("Installing GitHub CLI (gh)...", color="yellow")
            if not _install_gh_package(
                optional_pkgs_dir=optional_pkgs_dir,
                default_pkgs_dir=default_pkgs_dir,
            ):
                warn_console.print(
                    "Failed to install GitHub CLI (gh). Continuing without SSH setup."
                )
                return "gh_failed"
        subprocess.run(["gh", "auth", "login", "-p", "ssh"], check=False)
        return "gh"

    if choice == opt_manual:
        ssh_dir = Path.home() / ".ssh"
        key_path = ssh_dir / "id_ed25519"
        pub_path = ssh_dir / "id_ed25519.pub"

        if not pub_path.is_file():
            if shutil.which("ssh-keygen") is None:
                warn_console.print(
                    "'ssh-keygen' not found on system. Install OpenSSH client and configure your key manually."
                )
                return "manual_missing"
            ssh_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            email = active_session.ask(
                "SSH key email/comment (leave empty for default)",
                default="",
            )
            cmd = ["ssh-keygen", "-t", "ed25519", "-f", str(key_path)]
            if email:
                cmd.extend(["-C", email])
            subprocess.run(cmd, check=False)

        if pub_path.is_file():
            pub_key = pub_path.read_text(encoding="utf-8").strip()
            print(
                Panel(
                    pub_key,
                    title="Public SSH Key (~/.ssh/id_ed25519.pub)",
                    border_style="cyan",
                )
            )
            print(
                "[yellow]Add the public key above to your Git provider (e.g. GitHub -> Settings -> SSH and GPG keys).[/]"
            )
            active_session.confirm(
                "Continue once you have added the SSH key?",
                default=True,
            )
        return "manual"

    return "skip"


def run_post_init_summary(config_folder: str | Path | None = None) -> dict[str, Any]:
    """Run a post-init essential tools check and display pending setup steps."""
    editor_name = _detect_terminal_editor()
    essential = {
        "git": shutil.which("git") is not None,
        "curl": shutil.which("curl") is not None,
        "chezmoi": shutil.which("chezmoi") is not None,
        "editor": editor_name is not None,
        "editor_name": editor_name,
    }

    print()
    print_title("Essential Tools Check")
    for tool in ("git", "curl", "chezmoi"):
        if essential[tool]:
            print(f"  [green]✓[/] {tool}")
        else:
            print(f"  [red]✗[/] {tool} [yellow](missing — install it to avoid issues)[/]")

    if essential["editor"]:
        print(f"  [green]✓[/] terminal editor ({editor_name})")
    else:
        print(
            "  [red]✗[/] terminal editor [yellow](missing — install vim, nvim, or nano)[/]"
        )

    pending_pkgs = 0
    pending_health = 0
    unmanaged_pkgs = 0

    cfg_dir = Path(config_folder) if config_folder else Path(CONFIG_FOLDER)
    if (cfg_dir / "config.yaml").is_file():
        try:
            health_scripts = Health().get_packages(use_memo=False)
            pending_health = sum(
                1 for script in health_scripts if not script.check(supress_output=True)
            )
        except Exception:
            pending_health = 0

        try:
            pending_map = get_pending_packages(use_memo=False)
            pending_pkgs = sum(len(pkgs) for pkgs in pending_map.values())
        except Exception:
            pending_pkgs = 0

        try:
            unmanaged_map = get_unmanaged_packages(use_memo=False)
            unmanaged_pkgs = sum(len(pkgs) for pkgs in unmanaged_map.values())
        except Exception:
            unmanaged_pkgs = 0

    print()
    print_title("Next Steps")
    missing_tools = [
        name for name in ("git", "curl", "chezmoi", "editor") if not essential[name]
    ]
    if missing_tools:
        print(
            f"  [yellow]•[/] Install missing essential tool(s): [red]{', '.join(missing_tools)}[/]"
        )
    if pending_pkgs > 0:
        print(
            f"  [yellow]•[/] You have [cyan]{pending_pkgs}[/] pending package(s) to install -> run [cyan]dots sync pkgs[/]"
        )
    if pending_health > 0:
        print(
            f"  [yellow]•[/] You have [cyan]{pending_health}[/] health script(s) to configure -> run [cyan]dots sync health[/] (or [cyan]dots health check[/])"
        )
    if unmanaged_pkgs > 0:
        print(
            f"  [yellow]•[/] Found [cyan]{unmanaged_pkgs}[/] unmanaged package(s) on this machine -> consider running [cyan]dots pkg review[/]"
        )

    print(
        "\n[green]run 'dots sync' to synchronize all your packages, files and health scripts[/]"
    )

    return {
        "essential": essential,
        "pending_pkgs": pending_pkgs,
        "pending_health": pending_health,
        "unmanaged_pkgs": unmanaged_pkgs,
    }
