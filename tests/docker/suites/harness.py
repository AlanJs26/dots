"""Shared subprocess and PTY test harness for Docker usability suites."""

from __future__ import annotations

import errno
import fcntl
import os
import pty
import re
import select
import shutil
import struct
import subprocess
import termios
import time
from typing import Mapping, Optional

_ANSI_RE = re.compile(
    r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*(?:\x07|\x1b\\)"
)


def strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text).replace("\r\n", "\n").replace("\r", "\n")


def detect_native_pm() -> str:
    if shutil.which("apt-get"):
        return "apt"
    if shutil.which("pacman"):
        return "pacman"
    raise RuntimeError("Could not detect apt-get or pacman in container")


def step(title: str) -> None:
    print(f"\n=== {title} ===", flush=True)


def run_cmd(
    args: list[str] | str,
    *,
    env: Optional[Mapping[str, str]] = None,
    cwd: str = "/tmp",
    input_text: Optional[str] = None,
    expect_ok: Optional[bool] = True,
    shell: bool = False,
) -> tuple[int, str, str]:
    merged_env = dict(os.environ)
    if env is not None:
        merged_env.update(env)

    proc = subprocess.run(
        args,
        cwd=cwd,
        env=merged_env,
        input=input_text,
        shell=shell,
        capture_output=True,
        text=True,
        check=False,
    )
    out = strip_ansi(proc.stdout or "")
    err = strip_ansi(proc.stderr or "")

    if expect_ok is True and proc.returncode != 0:
        raise AssertionError(
            f"Command failed (rc={proc.returncode}): {args!r}\n"
            f"--- stdout ---\n{out}\n--- stderr ---\n{err}"
        )
    if expect_ok is False and proc.returncode == 0:
        raise AssertionError(
            f"Command unexpectedly succeeded (rc=0): {args!r}\n"
            f"--- stdout ---\n{out}\n--- stderr ---\n{err}"
        )
    return proc.returncode, out, err


class PtySession:
    """Drives interactive CLI and raw-mode TUI commands over a real Linux PTY."""

    def __init__(
        self,
        args: list[str],
        *,
        env: Optional[Mapping[str, str]] = None,
        cwd: str = "/tmp",
        rows: int = 35,
        cols: int = 120,
    ) -> None:
        merged_env = dict(os.environ)
        merged_env.setdefault("TERM", "xterm-256color")
        if env is not None:
            merged_env.update(env)

        master_fd, slave_fd = pty.openpty()
        winsize = struct.pack("HHHH", rows, cols, 0, 0)
        fcntl.ioctl(slave_fd, termios.TIOCSWINSZ, winsize)

        self.proc = subprocess.Popen(
            args,
            cwd=cwd,
            env=merged_env,
            stdin=slave_fd,
            stdout=slave_fd,
            stderr=slave_fd,
            close_fds=True,
            start_new_session=True,
        )
        os.close(slave_fd)
        self.master_fd = master_fd
        self._raw_buffer = ""
        self._clean_cursor = 0

    def _drain(self, timeout: float = 0.05) -> bool:
        try:
            ready, _, _ = select.select([self.master_fd], [], [], timeout)
        except OSError:
            return False
        if not ready:
            return False
        try:
            chunk = os.read(self.master_fd, 4096)
        except OSError as exc:
            if exc.errno in (errno.EIO, errno.EBADF):
                return False
            raise
        if not chunk:
            return False
        self._raw_buffer += chunk.decode("utf-8", errors="replace")
        return True

    @property
    def output(self) -> str:
        return strip_ansi(self._raw_buffer)

    def expect(self, pattern: str, *, timeout: float = 60.0, regex: bool = False) -> str:
        deadline = time.monotonic() + timeout
        compiled = re.compile(pattern, re.MULTILINE) if regex else None

        while True:
            clean = self.output
            tail = clean[self._clean_cursor :]
            if compiled:
                match = compiled.search(tail)
                if match:
                    self._clean_cursor += match.end()
                    return clean
            else:
                idx = tail.find(pattern)
                if idx != -1:
                    self._clean_cursor += idx + len(pattern)
                    return clean

            if time.monotonic() >= deadline:
                raise TimeoutError(
                    f"Timed out waiting for {pattern!r} after {timeout}s.\n"
                    f"--- PTY output tail ---\n{tail[-2500:]}"
                )

            got_data = self._drain(timeout=0.1)
            if not got_data and self.proc.poll() is not None:
                # Final drain after exit
                while self._drain(timeout=0.02):
                    pass
                clean = self.output
                tail = clean[self._clean_cursor :]
                if compiled:
                    match = compiled.search(tail)
                    if match:
                        self._clean_cursor += match.end()
                        return clean
                elif pattern in tail:
                    idx = tail.find(pattern)
                    self._clean_cursor += idx + len(pattern)
                    return clean
                raise AssertionError(
                    f"Process exited (rc={self.proc.returncode}) before matching {pattern!r}.\n"
                    f"--- PTY output ---\n{clean[-3000:]}"
                )

    def send(self, text: str) -> None:
        os.write(self.master_fd, text.encode("utf-8"))

    def send_line(self, text: str = "") -> None:
        self.send(text + "\n")

    def wait(self, timeout: float = 120.0) -> tuple[int, str]:
        deadline = time.monotonic() + timeout
        while self.proc.poll() is None:
            if time.monotonic() >= deadline:
                self.proc.kill()
                raise TimeoutError(
                    f"Process did not exit within {timeout}s.\n"
                    f"--- PTY output ---\n{self.output[-3000:]}"
                )
            self._drain(timeout=0.1)
        while self._drain(timeout=0.02):
            pass
        try:
            os.close(self.master_fd)
        except OSError:
            pass
        return self.proc.returncode, self.output
