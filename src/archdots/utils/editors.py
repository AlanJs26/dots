"""Integration with external editors and tools."""

import os
import shlex
import shutil
import subprocess
import webbrowser
from pathlib import Path

from archdots.core.platform import is_windows
from archdots.ui.console import warn_console


def default_editor(file: Path | str):
    """Open a file in the default editor (platform-specific).

    On Windows: opens in the default web browser
    On Linux: uses $EDITOR, $VISUAL, or a common terminal editor fallback
    """
    if is_windows():
        webbrowser.open(str(file))
        return

    editor = os.environ.get("EDITOR") or os.environ.get("VISUAL")
    if not editor:
        for candidate in ("nano", "vim", "vi", "xdg-open"):
            if shutil.which(candidate):
                editor = candidate
                break

    if not editor:
        warn_console.print(f"No editor found ($EDITOR is unset). File saved at: {file}")
        return

    subprocess.run([*shlex.split(editor), str(file)], check=False)
