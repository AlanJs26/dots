"""Phase 3 (Machine B): Restore Machine A setup onto a virgin container using editable install."""

from __future__ import annotations

import shutil
import tarfile
import time
from pathlib import Path
from typing import Mapping

from fixtures.setup_fixtures import FIXTURE_PORT, prepare_fixtures, start_http_server
from suites.harness import PtySession, detect_native_pm, run_cmd, step


def _extract_workspace_src(dest: Path) -> None:
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open("/workspace/dots.tar.gz", "r:gz") as tf:
        tf.extractall(dest)


def _wait_with_auto_confirm(pty: PtySession, timeout: float = 180.0) -> tuple[int, str]:
    deadline = time.monotonic() + timeout
    answered_cursors: set[int] = set()
    while pty.proc.poll() is None:
        if time.monotonic() >= deadline:
            pty.proc.kill()
            raise TimeoutError(f"Timed out waiting for process.\n--- output ---\n{pty.output[-3000:]}")
        pty._drain(timeout=0.1)
        out = pty.output
        tail = out[-250:]
        tail_idx = len(out)
        if tail_idx not in answered_cursors and (
            "[y/n]" in tail or "[Y/n]" in tail or "(y/n)" in tail.lower()
        ):
            if out.rstrip().endswith((":", "?", ")", "]")):
                answered_cursors.add(tail_idx)
                pty.send_line("y")
    return pty.wait(timeout=30.0)


def run_phase3() -> None:
    prepare_fixtures()
    server = start_http_server(FIXTURE_PORT)
    native_pm = detect_native_pm()
    machine_a_repo = Path("/srv/git/machine_a.git")
    assert machine_a_repo.is_dir(), "Phase 2 must run first to populate /srv/git/machine_a.git"

    home = Path.home()
    local_bin = home / ".local" / "bin"
    env = {
        "HOME": str(home),
        "PATH": f"{local_bin}:/opt/uv:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "UV_CACHE_DIR": "/tmp/uv-cache",
    }

    assert not (home / ".config" / "archdots").exists(), "Machine B must start clean"
    assert not (home / ".local" / "share" / "chezmoi").exists(), "Machine B must start without chezmoi repo"

    try:
        step("1.2: Install dots in editable mode on clean Machine B")
        editable_dir = Path("/tmp/dots_editable")
        _extract_workspace_src(editable_dir)
        run_cmd(
            ["/opt/uv/uv", "tool", "install", "--force", "--editable", str(editable_dir)],
            env=env,
            cwd="/tmp",
        )

        _, info_out, _ = run_cmd(["dots", "--info"], env=env, cwd="/tmp")
        assert ".config/archdots" in info_out

        step("2.3a: Restore existing Git setup from Machine A via `dots init`")
        pty_init = PtySession(["dots", "init"], env=env, cwd="/tmp")
        pty_init.expect("Ready to install: chezmoi")
        pty_init.send_line("y")
        pty_init.expect("initialize chezmoi from scratch")
        pty_init.send_line("n")
        pty_init.expect("remote git origin")
        pty_init.send_line(str(machine_a_repo))
        pty_init.expect("dry-run")
        pty_init.send_line("y")
        pty_init.expect("continue?")
        pty_init.send_line("y")
        pty_init.expect("Done!", timeout=90.0)
        rc_init, out_init = pty_init.wait(timeout=30.0)
        assert rc_init == 0, f"`dots init` restore failed:\n{out_init}"

        assert (home / ".config" / "archdots").is_symlink()
        assert (home / ".test_rc").is_file()
        assert (home / ".config" / "demoapp" / "app.toml").is_file()
        assert (local_bin / "demo_script.sh").is_file()

        step("2.3b: Machine A custom commands work immediately on Machine B")
        run_cmd(["dots", "--clear-argument-cache"], env=env)
        _, greet_out, _ = run_cmd(["dots", "greet"], env=env)
        assert greet_out.strip() == "hello-from-custom-cmd"

        step("2.3c: Full `dots sync` restores packages, dependencies, custom PKGBUILDs, and health scripts")
        pty_sync = PtySession(["dots", "sync"], env=env, cwd="/tmp")
        rc_sync, out_sync = _wait_with_auto_confirm(pty_sync, timeout=180.0)
        assert rc_sync == 0, f"Machine B `dots sync` failed:\n{out_sync}"

        assert shutil.which("tree") is not None
        assert shutil.which("dos2unix") is not None
        assert shutil.which("pv") is not None
        assert shutil.which("jq") is not None
        assert (local_bin / "pycowsay").exists() or shutil.which("pycowsay") is not None
        assert (local_bin / "hello-tool").is_file()
        assert (local_bin / "main-app").is_file()
        assert (home / ".marker_health_ok").is_file()

        step("2.3d: Convergence verification (`dots status` == 0 and `dots sync` == Already Synced)")
        _, status_out, _ = run_cmd(["dots", "status"], env=env)
        for line in status_out.splitlines():
            if line.strip().startswith(("unmanaged", "pending")) and ":" in line:
                val = line.split(":", 1)[1].strip()
                assert val == "0", f"Expected 0 in status line {line!r}, full status:\n{status_out}"

        _, sync_again_out, _ = run_cmd(["dots", "sync"], env=env)
        assert "Already Synced" in sync_again_out, f"Expected Already Synced, got:\n{sync_again_out}"

        _, pkg_deps_out, _ = run_cmd(["dots", "pkg", "list", "-s", "dependencies"], env=env)
        assert "custom:dep-helper" in pkg_deps_out
        assert f"{native_pm}:jq" in pkg_deps_out
    finally:
        server.shutdown()
