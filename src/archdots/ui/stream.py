"""Structured NDJSON progress event streaming for UI consumers (dots-tray)."""

from __future__ import annotations

import json
import os
from typing import Any

from archdots.ui.progress import set_progress_enabled

STREAM_PREFIX = "@@DOTS_EVENT@@ "
_STREAM_ENABLED = False


def set_stream_enabled(enabled: bool) -> None:
    """Enable or disable NDJSON event emission (propagated to child commands via env)."""
    global _STREAM_ENABLED
    _STREAM_ENABLED = enabled
    if enabled:
        os.environ["ARCHDOTS_JSON_STREAM"] = "1"
        set_progress_enabled(False)
    else:
        os.environ.pop("ARCHDOTS_JSON_STREAM", None)
        set_progress_enabled(True)


def is_stream_enabled() -> bool:
    """Return True if structured progress events should be emitted."""
    return _STREAM_ENABLED or os.environ.get("ARCHDOTS_JSON_STREAM") == "1"


def emit_event(event_type: str, **data: Any) -> None:
    """Emit a single prefixed JSON event line when json-stream mode is active."""
    if not is_stream_enabled():
        return
    payload = {"type": event_type, **data}
    print(f"\n{STREAM_PREFIX}{json.dumps(payload, ensure_ascii=False)}", flush=True)


def emit_phase(phase: str, message: str) -> None:
    """Emit a phase transition event."""
    emit_event("phase", phase=phase, message=message)


def emit_progress(
    message: str,
    current: int | None = None,
    total: int | None = None,
) -> None:
    """Emit a progress update event (determinate when current/total are set)."""
    emit_event("progress", current=current, total=total, message=message)


def emit_diff_stat(files: list[dict[str, Any]], summary: str) -> None:
    """Emit structured git diff --stat data for rich UI rendering."""
    emit_event("diff_stat", files=files, summary=summary)


def emit_prompt_confirm(message: str, default: bool = True) -> None:
    """Emit a structured yes/no confirmation prompt event."""
    emit_event("prompt_confirm", message=message, default=default)


def emit_prompt_text(message: str, default: str = "") -> None:
    """Emit a structured text input prompt event."""
    emit_event("prompt_text", message=message, default=default)


def emit_done(success: bool, needs_review: bool = False) -> None:
    """Emit a completion event."""
    emit_event("done", success=success, needs_review=needs_review)
