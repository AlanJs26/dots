"""Phase 1: Zero-state bootstrap, install.sh, pre-init UX, and `dots init` from scratch."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from fixtures.setup_fixtures import FIXTURE_PORT, create_bare_repo, prepare_fixtures, start_http_server
from suites.harness import PtySession, run_cmd, step


def run_phase1() -> None:
    prepare_fixtures()
    bare_repo = create_bare_repo("scratch_remote.git")
    server = start_http_server(FIXTURE_PORT)

    home = Path.home()
    local_bin = home / ".local" / "bin"
    dots_bin = str(local_bin / "dots")
    chezmoi_bin = local_bin / "chezmoi"
    config_archdots = home / ".config" / "archdots"
    chezmoi_dir = home / ".local" / "share" / "chezmoi"

    # Verify truly virgin container state (no gitconfig, no chezmoi, no ~/.config/archdots)
    assert not (home / ".gitconfig").exists(), "~/.gitconfig must not exist in Phase 1"
    assert not config_archdots.exists(), "~/.config/archdots must not exist before init"
    assert not chezmoi_dir.exists(), "~/.local/share/chezmoi must not exist before init"

    # Intentionally exclude ~/.local/bin and /opt/uv from PATH
    clean_env = {
        "HOME": str(home),
        "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "UV_CACHE_DIR": "/tmp/uv-cache",
    }

    try:
        step("1.1 & 1.2: Zero-dependency bootstrap via install.sh (local archive)")
        run_cmd(
            [
                "sh",
                "/workspace/install.sh",
                "--repo-zip-url",
                f"http://127.0.0.1:{FIXTURE_PORT}/dots.tar.gz",
            ],
            env=clean_env,
            cwd="/tmp",
        )
        assert Path(dots_bin).is_file(), f"Expected installed CLI at {dots_bin}"

        step("1.3: Pre-init global flags and zero-state error handling (from /tmp)")
        _, out_help, _ = run_cmd([dots_bin, "--help"], env=clean_env, cwd="/tmp")
        assert "sync" in out_help and "init" in out_help

        _, out_info, _ = run_cmd([dots_bin, "--info"], env=clean_env, cwd="/tmp")
        assert "config folder" in out_info and "recognized platform" in out_info

        _, out_clear, _ = run_cmd([dots_bin, "--clear-argument-cache"], env=clean_env, cwd="/tmp")
        assert "cache cleared" in out_clear

        for pre_cmd in (["file", "list"], ["status"], ["pkg", "list"]):
            rc, out, err = run_cmd(
                [dots_bin, *pre_cmd],
                env=clean_env,
                cwd="/tmp",
                expect_ok=None,
            )
            combined = out + "\n" + err
            assert "Traceback" not in combined, f"Unexpected traceback for {pre_cmd}:\n{combined}"
            assert "dots init" in combined.lower(), f"Expected 'dots init' guidance for {pre_cmd}:\n{combined}"

        step("2.4a: `dots init` rejects invalid remote URL cleanly (no traceback)")
        pty_bad = PtySession([dots_bin, "init"], env=clean_env, cwd="/tmp")
        pty_bad.expect("Ready to install: chezmoi")
        pty_bad.send_line("y")
        pty_bad.expect("initialize chezmoi from scratch")
        pty_bad.send_line("n")
        pty_bad.expect("remote git origin")
        pty_bad.send_line("not_a_valid_url")
        rc, bad_out = pty_bad.wait(timeout=120)
        assert rc != 0, "Expected non-zero exit code for invalid git URL"
        assert "Traceback" not in bad_out, f"Unexpected traceback on invalid URL:\n{bad_out}"
        assert "valid url" in bad_out.lower(), f"Expected friendly invalid URL error:\n{bad_out}"
        assert chezmoi_bin.is_file(), f"chezmoi should be installed at {chezmoi_bin}"

        step("2.1 & 2.2: `dots init` from scratch without ~/.local/bin in PATH and without ~/.gitconfig")
        # Keep ~/.local/bin OUT of PATH to verify init.py resolves chezmoi in the same process
        pty_init = PtySession([dots_bin, "init"], env=clean_env, cwd="/tmp")
        pty_init.expect("initialize chezmoi from scratch")
        pty_init.send_line("y")
        pty_init.expect("use default template")
        pty_init.send_line("y")
        pty_init.expect("remote git origin")
        pty_init.send_line(str(bare_repo))
        pty_init.expect("Done!")
        rc, init_out = pty_init.wait(timeout=120)
        assert rc == 0, f"`dots init` failed (rc={rc}):\n{init_out}"

        assert config_archdots.is_symlink(), f"Expected {config_archdots} to be a symlink"
        assert (config_archdots / "config.yaml").is_file(), "config.yaml should exist via symlink"
        assert chezmoi_dir.joinpath(".git").is_dir(), "chezmoi git repo should exist"

        cp_remote = subprocess.run(
            ["git", "-C", str(bare_repo), "rev-parse", "--verify", "refs/heads/main"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert cp_remote.returncode == 0, f"Bare repo should have pushed main branch: {cp_remote.stderr}"

        step("2.4b: Idempotent re-run of `dots init` does not overwrite config.yaml")
        cfg_file = config_archdots / "config.yaml"
        original = cfg_file.read_text(encoding="utf-8")
        cfg_file.write_text(original + "\n# marker-keep-idempotent\n", encoding="utf-8")

        non_interactive_env = {**clean_env, "ARCHDOTS_ASSUME_YES": "1"}
        rc, rerun_out, rerun_err = run_cmd(
            [dots_bin, "init"],
            env=non_interactive_env,
            cwd="/tmp",
            expect_ok=True,
        )
        assert "# marker-keep-idempotent" in cfg_file.read_text(encoding="utf-8")
        assert "already configured" in (rerun_out + rerun_err).lower()
    finally:
        server.shutdown()
