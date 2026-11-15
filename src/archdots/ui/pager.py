"""Output helper with smart pager support for Unix terminals."""

from __future__ import annotations

import sys
from typing import Any
from rich.console import Console
from archdots.core.platform import is_windows

_console = Console()


def print_paged(*renderables: Any, console: Console | None = None, **kwargs: Any) -> None:
    """Print renderables to terminal, automatically using pager if output exceeds terminal height."""
    c = console or _console

    # Never page on Windows or non-interactive stdout (pipes/redirects)
    if is_windows() or not sys.stdout.isatty():
        c.print(*renderables, **kwargs)
        return

    with c.capture() as capture:
        c.print(*renderables, **kwargs)
    output = capture.get()

    line_count = len(output.splitlines())
    if line_count > c.height:
        with c.pager(styles=True):
            c.print(*renderables, **kwargs)
    else:
        c.print(*renderables, **kwargs)
