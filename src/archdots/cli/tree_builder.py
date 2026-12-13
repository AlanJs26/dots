from pathlib import Path
from typing import Callable, Sequence

from archdots.schema import CommandTreeNode

CommandRoot = str | Path | tuple[str | Path, Callable[[str], bool] | None]


def _scan_dir(
    current_dir: Path,
    root_path: Path,
    target_node: CommandTreeNode,
    cmd_filter: Callable[[str], bool] | None,
) -> None:
    excluded_folders = {"__pycache__"}
    entries = sorted(current_dir.iterdir(), key=lambda p: p.name)

    py_files = [p for p in entries if p.is_file() and p.suffix == ".py"]
    subdirs = [p for p in entries if p.is_dir() and p.name not in excluded_folders]

    existing_leaf_names = {n.name for n in target_node.subcommands if not n.subcommands}

    for py_file in py_files:
        dotted = ".".join(py_file.relative_to(root_path).with_suffix("").parts)
        if cmd_filter is not None and not cmd_filter(dotted):
            continue
        if current_dir != root_path and py_file.stem == current_dir.name:
            target_node.path = py_file
            continue
        if py_file.stem not in existing_leaf_names:
            target_node.subcommands.append(
                CommandTreeNode(
                    name=py_file.stem,
                    subcommands=[],
                    path=py_file,
                    mtime=py_file.stat().st_mtime,
                )
            )
            existing_leaf_names.add(py_file.stem)

    for subdir in subdirs:
        existing_group = next(
            (n for n in target_node.subcommands if n.name == subdir.name and n.subcommands),
            None,
        )
        sub_node = existing_group or CommandTreeNode(
            name=subdir.name,
            subcommands=[],
            path=subdir,
            mtime=0,
        )
        _scan_dir(subdir, root_path, sub_node, cmd_filter)
        if existing_group is None and sub_node.subcommands:
            target_node.subcommands.append(sub_node)


def build_command_tree(roots: Sequence[CommandRoot], command_name: str):
    root_node = CommandTreeNode(name=command_name, subcommands=[], path=Path(), mtime=0)

    for entry in roots:
        if isinstance(entry, tuple):
            raw_path, cmd_filter = entry
        else:
            raw_path, cmd_filter = entry, None

        root_path = Path(raw_path)
        if not root_path.is_dir():
            continue

        _scan_dir(root_path, root_path, root_node, cmd_filter)

    return root_node
