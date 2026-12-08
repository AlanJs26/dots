"""
ARCHDOTS
help: show diff since last dotfiles sync
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

import subprocess

from archdots.core.exceptions import CommandException
from archdots.ui.path_display import filter_chezmoi_diff


try:
    reverse_diff = subprocess.run(
        ["chezmoi", "diff", "--reverse"],
        check=False,
        capture_output=True,
        text=True,
    )
except FileNotFoundError as exc:
    raise CommandException(
        'chezmoi is not installed. Run "dots init" to install it and setup your repository'
    ) from exc

if reverse_diff.returncode != 0:
    if reverse_diff.stderr:
        print(reverse_diff.stderr, end="")
    exit(reverse_diff.returncode)

filtered_diff, _ = filter_chezmoi_diff(reverse_diff.stdout)
if filtered_diff.strip():
    print(filtered_diff, end="")
    exit(0)

fallback = subprocess.run(["chezmoi", "git", "--", "diff", "--cached"], check=False)
exit(fallback.returncode)


