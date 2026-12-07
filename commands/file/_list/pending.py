"""
ARCHDOTS
help: shows pending dotfiles
arguments:
  - name: folder
    required: false
    type: str
    nargs: "*"
    help: folders
flags:
  - long: --level
    type: int
    help: sets tree view max depth level
  - long: --tree
    type: bool
    help: display folders as a tree
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

from archdots.ui.path_display import (
    normalize_display_path,
    parse_chezmoi_diff_files,
    parse_chezmoi_git_paths,
    print_paths,
    run_capture,
)


def filter_by_folders(paths: list[str], folders: list[str]) -> list[str]:
    if not folders:
        return paths

    normalized_folders = [normalize_display_path(folder) for folder in folders]
    filtered: list[str] = []
    for path in paths:
        display_path = normalize_display_path(path)
        if any(
            display_path == folder or display_path.startswith(folder.rstrip("/") + "/")
            for folder in normalized_folders
        ):
            filtered.append(path)
    return filtered


folders = args["folder"] if args["folder"] else []
level = args["level"] if args["level"] else 99

cached_code, cached_stdout, cached_stderr = run_capture(
    ["chezmoi", "git", "--", "diff", "--cached", "--name-only"]
)
if cached_code != 0:
    if cached_stderr:
        print(cached_stderr, end="")
    exit(cached_code)

diff_code, diff_stdout, diff_stderr = run_capture(["chezmoi", "diff"])
if diff_code != 0:
    if diff_stderr:
        print(diff_stderr, end="")
    exit(diff_code)

pending = parse_chezmoi_git_paths(cached_stdout) + parse_chezmoi_diff_files(diff_stdout)
pending = sorted({normalize_display_path(path) for path in pending})
pending = sorted({normalize_display_path(path) for path in filter_by_folders(pending, folders)})

print_paths(pending, use_tree=bool(args["tree"]), level=level)
exit(0)
