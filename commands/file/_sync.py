"""
ARCHDOTS
help: sync dotfiles with chezmoi
flags:
    - long: --commit
      type: bool
      help: do not re-add files, only do a commit/push
    - long: --no-stat
      type: bool
      help: skip showing git diff --stat before committing
    - long: --json-stream
      type: bool
      help: emit structured progress events for UI consumers
ARCHDOTS
"""

# this prevents the language server to throwing warnings
args = args  # type: ignore

import subprocess
import threading
from rich.progress import Progress, TaskID
from rich.prompt import Confirm, Prompt
import os
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor

from archdots.config.manager import ConfigManager
from archdots.core.exceptions import CommandException
from archdots.ui.console import title
from archdots.ui.stream import (
    emit_diff_stat,
    emit_done,
    emit_phase,
    emit_progress,
    emit_prompt_confirm,
    emit_prompt_text,
    is_stream_enabled,
    set_stream_enabled,
)

if args.get("json_stream"):
    set_stream_enabled(True)


def run_command(command: list[str], capture_output=False, text=False) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            command,
            check=False,
            capture_output=capture_output,
            text=text,
        )
    except FileNotFoundError as exc:
        if command and command[0] == "chezmoi":
            raise CommandException(
                'chezmoi is not installed. Run "dots init" to install it and setup your repository'
            ) from exc
        raise CommandException(f"Required command not found: {command[0]}") from exc


def _emit_git_diff_stat() -> None:
    numstat_cp = run_command(
        ["chezmoi", "git", "--", "--no-pager", "diff", "--cached", "--numstat"],
        capture_output=True,
        text=True,
    )
    shortstat_cp = run_command(
        ["chezmoi", "git", "--", "--no-pager", "diff", "--cached", "--shortstat"],
        capture_output=True,
        text=True,
    )
    files = []
    for line in (numstat_cp.stdout or "").splitlines():
        parts = line.split("\t", 2)
        if len(parts) == 3:
            added_raw, deleted_raw, path = parts
            added = int(added_raw) if added_raw.isdigit() else 0
            deleted = int(deleted_raw) if deleted_raw.isdigit() else 0
            files.append({"path": path, "added": added, "deleted": deleted})
    summary = (shortstat_cp.stdout or "").strip()
    emit_diff_stat(files=files, summary=summary)


def commit_changes():
    if not args.get("no_stat"):
        if is_stream_enabled():
            _emit_git_diff_stat()
        else:
            run_command(["chezmoi", "git", "--", "--no-pager", "diff", "--cached", "--stat"])

    emit_prompt_confirm("Push changes?", default=True)
    if Confirm.ask(title("push changes?"), default=True):
        message = datetime.now().strftime("%d-%m-%y %H:%M:%S")
        emit_prompt_confirm(f"Use default commit message ({message})?", default=True)
        if not Confirm.ask(title(f"use default message: {message}?"), default=True):
            emit_prompt_text("Enter new commit message:")
            while not (message := Prompt.ask(title("new message"))):
                emit_prompt_text("Enter new commit message:")
        git_identity_args: list[str] = []
        name_cp = run_command(["chezmoi", "git", "--", "config", "user.name"], capture_output=True, text=True)
        email_cp = run_command(["chezmoi", "git", "--", "config", "user.email"], capture_output=True, text=True)
        if not (name_cp.stdout or "").strip():
            git_identity_args.extend(["-c", "user.name=archdots"])
        if not (email_cp.stdout or "").strip():
            git_identity_args.extend(["-c", "user.email=archdots@localhost"])

        commit_result = run_command(["chezmoi", "git", "--", *git_identity_args, "commit", "-m", message])
        if commit_result.returncode != 0:
            return commit_result.returncode

        push_result = run_command(["chezmoi", "git", "--", "push"])
        return push_result.returncode

    return 0


if args["commit"]:
    exit(commit_changes())

commands = {
    "re-add": ["chezmoi", "re-add"],
    "git add": ["chezmoi", "git", "add", "."],
    "chezmoi update": ["chezmoi", "update", "--force", "--apply=false"],
}


def run_and_wait(command: list[str], progress_console=None) -> int:
    try:
        # Capture output during progress to avoid terminal corruption
        result = run_command(command, capture_output=True, text=True)
        if result.returncode != 0 and result.stderr:
            msg = result.stderr.strip()
            if progress_console:
                progress_console.print(f"[red]error:[/] {msg}")
            else:
                from archdots.ui.console import err_console
                err_console.print(msg)
        return result.returncode
    except KeyboardInterrupt:
        from rich import print

        print("[yellow]KeyboardInterrupt")
        return 130


config = ConfigManager().load()
had_error = False


with Progress(transient=True, disable=is_stream_enabled()) as progress:
    emit_phase("files", "Re-adding chezmoi files...")
    emit_progress("Re-adding chezmoi files...")
    task = progress.add_task("Re-adding chezmoi files", total=None)
    had_error = run_and_wait(commands["re-add"], progress.console) != 0 or had_error
    progress.update(task, completed=1, total=1, visible=False)

    failures: list[str] = []
    failures_lock = threading.Lock()

    def chezmoi_forget_thread(task_id: TaskID, file: str):
        progress.update(task_id, advance=1, description=f"forgetting {file}")
        returncode = run_and_wait(
            ["chezmoi", "forget", "--force", os.path.expanduser(file)],
            progress.console
        )
        if returncode != 0:
            with failures_lock:
                failures.append(file)

    if "chezmoi" in config and isinstance(config["chezmoi"], list):
        total_files = len(config["chezmoi"])
        emit_progress("Refreshing configured chezmoi files...", 0, total_files)
        task_forget = progress.add_task(
            "forgettting configured chezmoi files", total=total_files
        )
        with ThreadPoolExecutor(max_workers=4) as pool:
            for file in config["chezmoi"]:
                pool.submit(chezmoi_forget_thread, task_forget, file)
        
        progress.update(task_forget, visible=False)

        task_add = progress.add_task(
            "adding configured chezmoi files", total=total_files + 1
        )
        for idx, file in enumerate(config["chezmoi"], start=1):
            emit_progress(f"Adding {file}", idx, total_files)
            progress.update(task_add, advance=1, description=f"adding {file}")
            returncode = run_and_wait(
                ["chezmoi", "add", "--force", os.path.expanduser(file)],
                progress.console
            )
            if returncode != 0:
                failures.append(file)
        
        progress.update(task_add, visible=False)

    if failures:
        had_error = True

    emit_progress("Staging git files...")
    task_git = progress.add_task("adding git files", total=None)
    had_error = run_and_wait(commands["git add"], progress.console) != 0 or had_error
    progress.update(task_git, completed=1, total=1, visible=False)

    # task = progress.add_task("running 'chezmoi update'", total=None)
    # had_error = run_and_wait(commands["chezmoi update"]) != 0 or had_error
    # progress.update(task, completed=1, total=1)

# run_command(["chezmoi", "git", "--", "diff", "--cached", "--stat"])

result = run_command(
    ["chezmoi", "git", "--", "diff", "--numstat", "--staged"],
    capture_output=True,
    text=True,
)

stdout = result.stdout

if len(stdout.strip().splitlines()) == 0:
    emit_done(success=not had_error)
    exit(1 if had_error else 0)

commit_result = commit_changes()
emit_done(success=not (had_error or commit_result != 0))
exit(1 if had_error or commit_result != 0 else 0)


