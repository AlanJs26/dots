"""Progress indicators and decorators."""

import functools
import os
from collections.abc import Callable
from typing import TypeVar, ParamSpec
from rich.progress import Progress

T = TypeVar("T")  # function return value
P = ParamSpec("P")  # function parameters

_PROGRESS_ENABLED = True


def set_progress_enabled(enabled: bool) -> None:
    """Enable or suppress rich transient progress bars globally."""
    global _PROGRESS_ENABLED
    _PROGRESS_ENABLED = enabled
    if not enabled:
        os.environ["ARCHDOTS_NO_PROGRESS"] = "1"
    else:
        os.environ.pop("ARCHDOTS_NO_PROGRESS", None)


def is_progress_enabled() -> bool:
    """Return True if rich progress bars should be rendered."""
    return _PROGRESS_ENABLED and os.environ.get("ARCHDOTS_NO_PROGRESS") != "1"


def progress_decorator(description: str):
    """Decorator to show transient progress while function runs.

    Args:
        description: Description text for progress bar

    Returns:
        Decorated function
    """

    def decorator(f: Callable[P, T]) -> Callable[P, T]:
        @functools.wraps(f)
        def wrapper(*args: P.args, **kwargs: P.kwargs):
            if not is_progress_enabled():
                return f(*args, **kwargs)
            with Progress(transient=True) as progress:
                progress.add_task(str(description), total=None)
                return f(*args, **kwargs)

        return wrapper

    return decorator
