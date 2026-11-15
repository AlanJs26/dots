"""User interface layer: console I/O, formatting, progress."""

from archdots.ui.console import (
    warn_console,
    err_console,
    title,
    print_title,
    confirm,
    prompt,
    transient_progress,
)
from archdots.ui.prompts import PromptSession
from archdots.ui.pager import print_paged
from archdots.ui.progress import progress_decorator

__all__ = [
    "warn_console",
    "err_console",
    "title",
    "print_title",
    "confirm",
    "prompt",
    "PromptSession",
    "print_paged",
    "transient_progress",
    "progress_decorator",
]
