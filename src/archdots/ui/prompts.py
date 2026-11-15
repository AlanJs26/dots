"""Prompting and interactive dialog abstractions supporting interactive, non-interactive, and auto-yes modes."""

from __future__ import annotations

import os
import sys
from typing import Any, Callable, Generic, Optional, TypeVar

from rich import print
from rich.prompt import Confirm as RichConfirm
from rich.prompt import Prompt as RichPrompt

import inquirer

from archdots.ui.console import title

T = TypeVar("T")


class PromptSession:
    """Manages prompting state, auto-yes behavior, and interactive vs non-interactive fallback."""

    def __init__(
        self,
        auto_yes: bool = False,
        non_interactive: Optional[bool] = None,
    ):
        self.auto_yes = auto_yes
        if non_interactive is None:
            env_val = os.environ.get("ARCHDOTS_NON_INTERACTIVE", "").lower()
            if env_val in ("1", "true", "yes", "on"):
                self.non_interactive = True
            elif not sys.stdin.isatty():
                self.non_interactive = True
            else:
                self.non_interactive = False
        else:
            self.non_interactive = non_interactive

    def confirm(self, message: str, default: bool = True, color: str = "cyan") -> bool:
        """Ask user for yes/no confirmation. Returns default if auto_yes is active."""
        if self.auto_yes:
            return True
        if self.non_interactive:
            return default
        return RichConfirm.ask(f"[{color}]:: [/]" + message, default=default)

    def ask(
        self,
        message: str,
        default: Optional[str] = None,
        required: bool = False,
        color: str = "cyan",
    ) -> str:
        """Prompt user for free-form text input."""
        if self.non_interactive:
            if default is not None:
                return default
            return ""

        while True:
            formatted_msg = f"[{color}]:: [/]" + message
            val = RichPrompt.ask(formatted_msg, default=default) if default is not None else RichPrompt.ask(formatted_msg)
            val = val.strip() if val else ""
            if required and not val:
                continue
            return val

    def choose(
        self,
        message: str,
        choices: list[Any],
        default: Optional[Any] = None,
        to_str: Optional[Callable[[Any], str]] = None,
    ) -> Optional[Any]:
        """Single-choice selection from a list of options."""
        if not choices:
            return None

        str_choices = [to_str(c) if to_str else str(c) for c in choices]
        choice_map = {str_choices[i]: choices[i] for i in range(len(choices))}

        default_str = None
        if default is not None:
            default_str = to_str(default) if to_str else str(default)
            if default_str not in choice_map and choices:
                default_str = str_choices[0]
        elif choices:
            default_str = str_choices[0]

        if self.auto_yes:
            return choice_map.get(default_str, choices[0])

        if self.non_interactive:
            raw_input = input(f":: {message} ({', '.join(str_choices)}) [{default_str}]: ").strip()
            if not raw_input:
                return choice_map.get(default_str, choices[0])
            if raw_input in choice_map:
                return choice_map[raw_input]
            # Try prefix / case-insensitive match
            for s, obj in choice_map.items():
                if s.lower() == raw_input.lower():
                    return obj
            print(f"[yellow]Invalid choice '{raw_input}', using default '{default_str}'[/]")
            return choice_map.get(default_str, choices[0])

        # Interactive inquirer List
        questions = [
            inquirer.List(
                "result",
                message=message,
                choices=str_choices,
                default=default_str,
            )
        ]
        answers = inquirer.prompt(questions)
        if not answers or "result" not in answers:
            return None
        return choice_map.get(answers["result"])

    def checkbox(
        self,
        message: str,
        choices: list[Any],
        default: Optional[list[Any]] = None,
        to_str: Optional[Callable[[Any], str]] = None,
    ) -> list[Any]:
        """Multiple-choice selection (checkbox) from a list of options."""
        if not choices:
            return []

        str_choices = [to_str(c) if to_str else str(c) for c in choices]
        choice_map = {str_choices[i]: choices[i] for i in range(len(choices))}

        default_strs: list[str] = []
        if default:
            for d in default:
                ds = to_str(d) if to_str else str(d)
                if ds in choice_map:
                    default_strs.append(ds)

        if self.auto_yes:
            return [choice_map[s] for s in default_strs] if default_strs else []

        if self.non_interactive:
            prompt_line = f":: {message} (comma-separated: {', '.join(str_choices)})"
            if default_strs:
                prompt_line += f" [{', '.join(default_strs)}]"
            prompt_line += ": "
            raw_input = input(prompt_line).strip()
            if not raw_input:
                return [choice_map[s] for s in default_strs]
            selected_items = []
            for part in raw_input.split(","):
                item_str = part.strip()
                if item_str in choice_map:
                    selected_items.append(choice_map[item_str])
                else:
                    matched = False
                    for s, obj in choice_map.items():
                        if s.lower() == item_str.lower():
                            selected_items.append(obj)
                            matched = True
                            break
                    if not matched and item_str:
                        print(f"[yellow]Unknown choice '{item_str}' ignored[/]")
            return selected_items

        questions = [
            inquirer.Checkbox(
                "result",
                message=message,
                choices=str_choices,
                default=default_strs if default_strs else None,
            )
        ]
        answers = inquirer.prompt(questions)
        if not answers or "result" not in answers:
            return []
        return [choice_map[s] for s in answers["result"] if s in choice_map]
