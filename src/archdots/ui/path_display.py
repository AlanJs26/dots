"""File path display and tree rendering utilities."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path
import re
import subprocess

from rich import print
from rich.text import Text
from rich.tree import Tree
from archdots.core.constants import CHEZMOI_FOLDER
from archdots.core.exceptions import CommandException
from archdots.ui.pager import print_paged


_DIFF_HEADER_RE = re.compile(r'^diff --git "?a/(.+?)"? "?b/(.+?)"?$')
_CHEZMOI_SEGMENT_PREFIXES = (
    "create_",
    "modify_",
    "remove_",
    "exact_",
    "literal_",
    "encrypted_",
    "private_",
    "readonly_",
    "empty_",
    "executable_",
    "once_",
    "onchange_",
    "before_",
    "after_",
    "run_",
    "symlink_",
)
_CHEZMOI_METADATA_PREFIXES = (
    ".chezmoiignore",
    ".chezmoiremove",
    ".chezmoiroot",
    ".chezmoiversion",
    ".chezmoitemplates/",
    ".chezmoiscripts/",
    ".chezmoiexternal.",
    ".chezmoidata.",
)


def _is_ignorable_mode_only_block(body_lines: list[str]) -> bool:
    old_mode: int | None = None
    new_mode: int | None = None

    for line in body_lines:
        if not line:
            continue
        if line.startswith("old mode "):
            try:
                old_mode = int(line[9:].strip(), 8)
            except ValueError:
                return False
        elif line.startswith("new mode "):
            try:
                new_mode = int(line[9:].strip(), 8)
            except ValueError:
                return False
        else:
            # Any content hunk, index line, new/deleted file mode, rename, binary diff, etc.
            return False

    if old_mode is None or new_mode is None:
        return True

    # Ignore directory permission-only diffs (git does not track directory modes)
    if (old_mode & 0o170000) == 0o040000 or (new_mode & 0o170000) == 0o040000:
        return True

    # For regular files, ignore non-executable permission-only diffs (e.g. 100644 vs 100664 from umask)
    if (old_mode & 0o170000) == 0o100000 and (new_mode & 0o170000) == 0o100000:
        return bool(old_mode & 0o100) == bool(new_mode & 0o100)

    return False


def filter_chezmoi_diff(stdout: str) -> tuple[str, list[str]]:
    """Strip umask/directory mode-only blocks from `chezmoi diff` output and return (filtered_diff, changed_paths)."""
    kept_blocks: list[str] = []
    changed_paths: list[str] = []

    current_header: str | None = None
    current_path: str | None = None
    current_body: list[str] = []

    def flush() -> None:
        if current_header is None or current_path is None:
            return
        if not _is_ignorable_mode_only_block(current_body):
            changed_paths.append(current_path)
            block_lines = [current_header, *current_body]
            kept_blocks.append("\n".join(block_lines))

    for line in stdout.splitlines():
        match = _DIFF_HEADER_RE.match(line)
        if match:
            flush()
            current_header = line
            current_path = match.group(1)
            current_body = []
        elif current_header is not None:
            current_body.append(line)

    flush()
    filtered_text = ("\n".join(kept_blocks) + "\n") if kept_blocks else ""
    return filtered_text, changed_paths


def parse_chezmoi_diff_files(stdout: str) -> list[str]:
    """Return target-relative paths with real changes from `chezmoi diff` output."""
    _, paths = filter_chezmoi_diff(stdout)
    return paths


def _decode_chezmoi_segment(segment: str, is_last: bool) -> str:
    changed = True
    while changed:
        changed = False
        for prefix in _CHEZMOI_SEGMENT_PREFIXES:
            if segment.startswith(prefix):
                segment = segment[len(prefix) :]
                changed = True
        if segment.startswith("dot_"):
            segment = "." + segment[4:]
            changed = True

    if is_last:
        for suffix in (".tmpl", ".literal"):
            if segment.endswith(suffix):
                segment = segment[: -len(suffix)]
                break
    return segment


def parse_chezmoi_git_paths(stdout: str) -> list[str]:
    """Convert `chezmoi git -- diff --cached --name-only` source paths into target display paths."""
    root_prefix = ""
    chezmoi_root_file = Path(CHEZMOI_FOLDER) / ".chezmoiroot"
    if chezmoi_root_file.is_file():
        try:
            root_val = chezmoi_root_file.read_text(encoding="utf-8").strip().strip("/")
            if root_val:
                root_prefix = root_val + "/"
        except OSError:
            pass

    results: list[str] = []
    for raw_line in stdout.splitlines():
        rel = raw_line.strip().strip('"')
        if not rel:
            continue

        if root_prefix:
            if rel.startswith(root_prefix):
                rel = rel[len(root_prefix) :]
            elif rel == "archdots" or rel.startswith("archdots/"):
                rel = f".config/{rel}"
            else:
                continue

        if any(rel == m.rstrip("/") or rel.startswith(m) for m in _CHEZMOI_METADATA_PREFIXES):
            continue

        parts = [p for p in rel.split("/") if p]
        if not parts:
            continue

        decoded = [
            _decode_chezmoi_segment(part, idx == len(parts) - 1)
            for idx, part in enumerate(parts)
        ]
        results.append("/".join(decoded))

    return results


def run_capture(command: list[str]) -> tuple[int, str, str]:
    try:
        process = subprocess.run(command, check=False, capture_output=True, text=True)
    except FileNotFoundError as exc:
        if command and command[0] == "chezmoi":
            raise CommandException(
                'chezmoi is not installed. Run "dots init" to install it and setup your repository'
            ) from exc
        raise CommandException(f"Required command not found: {command[0]}") from exc
    return process.returncode, process.stdout, process.stderr


def line_paths(stdout: str) -> list[str]:
    return [line.strip() for line in stdout.splitlines() if line.strip()]


def normalize_display_path(path: str) -> str:
    fixed = path.strip().replace("\\", "/")
    home_str = str(Path.home()).replace("\\", "/").rstrip("/")
    if fixed.startswith("~/"):
        return fixed
    if fixed == home_str:
        return "~"
    if fixed.startswith(home_str + "/"):
        return "~" + fixed[len(home_str) :]
    if fixed.startswith("/"):
        return f"~{fixed}"
    while fixed.startswith("./"):
        fixed = fixed[2:]
    return f"~/{fixed}"


def print_paths(paths: Iterable[str], use_tree: bool, level: int) -> None:
    normalized = sorted({normalize_display_path(path) for path in paths if path.strip()})
    if not normalized:
        return

    if not use_tree:
        print_paged("\n".join(normalized))
        return

    tree = Tree(Text("~", style="bold cyan"))
    hierarchy: dict[str, dict] = lambda_dict()
    for path in normalized:
        rel = path[2:] if path.startswith("~/") else path
        parts = [chunk for chunk in rel.split("/") if chunk]
        if not parts:
            continue
        for idx, _chunk in enumerate(parts):
            if idx + 1 > level:
                break
            hierarchy = insert_chunk(hierarchy, parts[: idx + 1])

    render_hierarchy(tree, hierarchy)
    print_paged(tree)


def lambda_dict() -> dict[str, dict]:
    return defaultdict(lambda: defaultdict(dict))


def insert_chunk(tree: dict[str, dict], chunks: list[str]) -> dict[str, dict]:
    current = tree
    for chunk in chunks:
        if chunk not in current:
            current[chunk] = {}
        current = current[chunk]
    return tree


def render_hierarchy(parent: Tree, hierarchy: dict[str, dict]) -> None:
    for name in sorted(hierarchy):
        is_dir = bool(hierarchy[name])
        label = Text(name, style="bold blue" if is_dir else "green")
        child = parent.add(label)
        if is_dir:
            render_hierarchy(child, hierarchy[name])
