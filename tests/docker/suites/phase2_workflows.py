"""Phase 2 (Machine A): Full usability workflows for files, pkgs, review TUI, custom PKGBUILDs, health scripts, settings, custom commands, and final sync."""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import tarfile
import time
from pathlib import Path
from typing import Mapping

from fixtures.setup_fixtures import FIXTURE_PORT, create_bare_repo, prepare_fixtures, start_http_server
from suites.harness import PtySession, detect_native_pm, run_cmd, step


def _extract_workspace_src(dest: Path) -> None:
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open("/workspace/dots.tar.gz", "r:gz") as tf:
        tf.extractall(dest)


def _run_pty_auto_confirm(
    args: list[str],
    *,
    env: Mapping[str, str],
    cwd: str = "/tmp",
    timeout: float = 180.0,
) -> tuple[int, str]:
    """Run a command in a real PTY and automatically accept standard [y/n] / [Y/n] prompts."""
    pty = PtySession(args, env=env, cwd=cwd)
    deadline = time.monotonic() + timeout
    answered_cursors: set[int] = set()

    while pty.proc.poll() is None:
        if time.monotonic() >= deadline:
            pty.proc.kill()
            raise TimeoutError(f"Command {args!r} timed out.\n--- output ---\n{pty.output[-3000:]}")
        pty._drain(timeout=0.1)
        out = pty.output
        tail = out[-250:]
        tail_idx = len(out)
        if tail_idx not in answered_cursors and (
            "[yes/no" in tail
            or "[y/n]" in tail
            or "[Y/n]" in tail
            or "(y/n)" in tail.lower()
        ):
            # Avoid duplicate sends before prompt scrolls away
            if out.rstrip().endswith((":", "?", ")", "]")):
                answered_cursors.add(tail_idx)
                pty.send_line("yes" if "[yes/no" in tail else "y")
    return pty.wait(timeout=30.0)


def _dots_python() -> str:
    dots_path = shutil.which("dots") or str(Path.home() / ".local" / "bin" / "dots")
    first_line = Path(dots_path).read_text(encoding="utf-8").splitlines()[0]
    if first_line.startswith("#!"):
        return first_line[2:].strip().split()[0]
    raise RuntimeError(f"Could not resolve Python interpreter from {dots_path}")


def _load_yaml(path: Path) -> dict:
    out = subprocess.check_output(
        [
            _dots_python(),
            "-c",
            "import json, sys, yaml; print(json.dumps(yaml.safe_load(open(sys.argv[1])) or {}))",
            str(path),
        ],
        text=True,
    )
    data = json.loads(out)
    return data if isinstance(data, dict) else {}


def _save_yaml(path: Path, data: dict) -> None:
    subprocess.run(
        [
            _dots_python(),
            "-c",
            "import json, sys, yaml; data = json.load(sys.stdin); yaml.safe_dump(data, open(sys.argv[1], 'w'), sort_keys=False)",
            str(path),
        ],
        input=json.dumps(data),
        text=True,
        check=True,
    )


def _find_pkgbuild(root: Path, name: str) -> Path:
    for candidate in (root / "linux" / name / "PKGBUILD", root / name / "PKGBUILD"):
        if candidate.is_file():
            return candidate
    raise AssertionError(f"PKGBUILD for {name!r} not found under {root}")


def run_phase2() -> None:
    prepare_fixtures()
    bare_repo = create_bare_repo("machine_a.git")
    server = start_http_server(FIXTURE_PORT)
    native_pm = detect_native_pm()

    home = Path.home()
    local_bin = home / ".local" / "bin"
    npm_prefix = home / ".npm-global"
    (npm_prefix / "lib").mkdir(parents=True, exist_ok=True)
    (npm_prefix / "bin").mkdir(parents=True, exist_ok=True)

    env = {
        "HOME": str(home),
        "PATH": f"{local_bin}:{npm_prefix / 'bin'}:/opt/uv:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "UV_CACHE_DIR": "/tmp/uv-cache",
        "NPM_CONFIG_PREFIX": str(npm_prefix),
    }

    try:
        step("Setup Machine A: install dots via uv tool & initialize with bare remote")
        src_dir = Path("/tmp/dots_src")
        _extract_workspace_src(src_dir)
        run_cmd(
            ["/opt/uv/uv", "tool", "install", "--force", str(src_dir)],
            env=env,
            cwd="/tmp",
        )

        # Configure git identity for Machine A commits/pushes
        run_cmd(["git", "config", "--global", "user.name", "Tester A"], env=env)
        run_cmd(["git", "config", "--global", "user.email", "tester@localhost"], env=env)

        init_env = {
            **env,
            "ARCHDOTS_ASSUME_YES": "1",
            "ARCHDOTS_GIT_ORIGIN": str(bare_repo),
        }
        run_cmd(["dots", "init"], env=init_env, cwd="/tmp")

        config_path = home / ".config" / "archdots" / "config.yaml"
        chezmoi_home = home / ".local" / "share" / "chezmoi" / "home"
        assert config_path.is_file() and (home / ".config" / "archdots").is_symlink()

        # =====================================================================
        # SECTION 3: Dotfiles lifecycle & umask pending regression
        # =====================================================================
        step("3.1: `dots file list -s unmanaged`, `add`, `list --tree --level`, and `forget`")
        test_rc = home / ".test_rc"
        test_rc.write_text("# test rc line 1\n", encoding="utf-8")

        demo_dir = home / ".config" / "demoapp"
        demo_dir.mkdir(parents=True, exist_ok=True)
        demo_toml = demo_dir / "app.toml"
        demo_toml.write_text('name = "demo"\n', encoding="utf-8")

        demo_script = local_bin / "demo_script.sh"
        demo_script.write_text("#!/bin/sh\necho demo-script-ok\n", encoding="utf-8")
        os.chmod(demo_script, 0o755)

        forget_me = home / ".forget_me"
        forget_me.write_text("temporary tracked file\n", encoding="utf-8")

        _, unmanaged_out, _ = run_cmd(
            ["dots", "file", "list", "-s", "unmanaged", "~/.config/demoapp"],
            env=env,
        )
        assert "~/.config/demoapp" in unmanaged_out, f"Unexpected unmanaged output: {unmanaged_out}"

        run_cmd(
            [
                "dots",
                "file",
                "add",
                str(test_rc),
                str(demo_toml),
                str(demo_script),
                str(forget_me),
            ],
            env=env,
        )

        _, managed_out, _ = run_cmd(["dots", "file", "list"], env=env)
        assert "~/.test_rc" in managed_out
        assert "~/.config/demoapp/app.toml" in managed_out
        assert "~/.local/bin/demo_script.sh" in managed_out

        _, tree_out, _ = run_cmd(
            ["dots", "file", "list", "-s", "managed", "--tree", "--level", "2"],
            env=env,
        )
        assert ".config" in tree_out and "demoapp" in tree_out

        # Forget ~/.forget_me (chezmoi forget prompts yes/no/all/quit on tty)
        pty_forget = PtySession(["dots", "file", "forget", str(forget_me)], env=env)
        pty_forget.expect("yes/no/all/quit", timeout=30.0)
        pty_forget.send_line("yes")
        rc_forget, _ = pty_forget.wait(timeout=30.0)
        assert rc_forget == 0
        assert forget_me.is_file(), "forget should keep file on disk while untracking it"
        _, managed_after_forget, _ = run_cmd(["dots", "file", "list"], env=env)
        assert "~/.forget_me" not in managed_after_forget
        forget_me.unlink()

        step("3.2: Pending detection & anti-umask false-positive check (0644 vs 0664)")
        os.chmod(test_rc, 0o644)
        os.chmod(chezmoi_home / "dot_test_rc", 0o664)
        _, pending_umask, _ = run_cmd(["dots", "file", "list", "-s", "pending"], env=env)
        assert "~/.test_rc" not in pending_umask, (
            f"umask 0644 vs 0664 should NOT mark .test_rc as pending:\n{pending_umask}"
        )

        test_rc.write_text("# test rc line 1\n# local edit line 2\n", encoding="utf-8")
        _, pending_real, _ = run_cmd(["dots", "file", "list", "-s", "pending"], env=env)
        assert "~/.test_rc" in pending_real

        _, diff_out, _ = run_cmd(["dots", "file", "diff"], env=env)
        assert "local edit line 2" in diff_out

        step("3.3: `dots sync files` re-add, config.yaml chezmoi key, commit & `dots file git`")
        cfg = _load_yaml(config_path)
        cfg["chezmoi"] = ["~/.config/archdots"]
        _save_yaml(config_path, cfg)

        rc_fsync, fsync_out = _run_pty_auto_confirm(["dots", "sync", "files"], env=env)
        assert rc_fsync == 0, f"`dots sync files` failed:\n{fsync_out}"

        _, pending_after_sync, _ = run_cmd(["dots", "file", "list", "-s", "pending"], env=env)
        assert "~/.test_rc" not in pending_after_sync

        _, git_log_out, _ = run_cmd(["dots", "file", "git", "--", "log", "-n", "1", "--oneline"], env=env)
        assert git_log_out.strip() != ""

        # =====================================================================
        # SECTION 4: Packages, ignored_pkgs, apt base filtering & pkg review TUI
        # =====================================================================
        step("4.1 & 4.2: Direct pkg install/uninstall (`native`, `uv`, `npm`, `deb`) & pipe listing")
        # Install native package `tree` (using PTY so yay prompts work on Arch)
        rc_tree, tree_inst_out = _run_pty_auto_confirm(
            ["dots", "pkg", "install", f"{native_pm}:tree", "-y"],
            env=env,
        )
        assert rc_tree == 0, f"Installing {native_pm}:tree failed:\n{tree_inst_out}"
        assert "(not installed)" in tree_inst_out

        # Re-run check shows (installed)
        rc_tree2, tree_recheck_out = _run_pty_auto_confirm(
            ["dots", "pkg", "install", f"{native_pm}:tree", "-y"],
            env=env,
        )
        assert rc_tree2 == 0
        assert "(installed)" in tree_recheck_out

        # Add native tree to config.yaml and verify pipe output with `--filter`
        cfg = _load_yaml(config_path)
        cfg.setdefault("pkgs", {})
        cfg["pkgs"][native_pm] = ["tree"]
        _save_yaml(config_path, cfg)

        _, pipe_list_out, _ = run_cmd(
            f"dots pkg list --filter {native_pm} | grep '^{native_pm}:tree$'",
            env=env,
            shell=True,
        )
        assert f"{native_pm}:tree" in pipe_list_out

        if native_pm == "apt":
            _, apt_unmanaged, _ = run_cmd(
                ["dots", "pkg", "list", "-s", "unmanaged", "--filter", "apt"],
                env=env,
            )
            apt_unmanaged_lines = {line.strip() for line in apt_unmanaged.splitlines() if line.strip()}
            for base_pkg in ("apt:apt", "apt:dpkg", "apt:base-files", "apt:bash"):
                assert base_pkg not in apt_unmanaged_lines, f"Base OS pkg {base_pkg} leaked into unmanaged"

            # Deb install & uninstall from local HTTP server
            deb_spec = f"deb:dummy-hello@http://127.0.0.1:{FIXTURE_PORT}/dummy-hello_1.0.0_all.deb"
            run_cmd(["dots", "pkg", "install", deb_spec, "-y"], env=env)
            assert shutil.which("dummy-hello") is not None
            run_cmd(["dots", "pkg", "uninstall", "deb:dummy-hello", "-y"], env=env)
            assert shutil.which("dummy-hello") is None

        # uv tool install & uninstall
        run_cmd(["dots", "pkg", "install", "uv:pycowsay", "-y"], env=env)
        _, uv_list_out, _ = run_cmd(["dots", "pkg", "list", "-s", "unmanaged", "--filter", "uv"], env=env)
        assert "uv:pycowsay" in uv_list_out

        # npm install (from local fixture tarball, compatible with npm 9..12) & uninstall
        npm_tgz = "npm:/tmp/fixtures/http/archdots-dummy-npm-1.0.0.tgz"
        run_cmd(["dots", "pkg", "install", npm_tgz, "-y"], env=env)
        assert (npm_prefix / "bin" / "archdots-dummy-npm").exists()
        run_cmd(["dots", "pkg", "uninstall", "npm:archdots-dummy-npm", "-y"], env=env)
        assert not (npm_prefix / "bin" / "archdots-dummy-npm").exists()

        step("4.3: ignored_pkgs patterns (exact, glob:, re:) and conflict warning")
        _, all_native_unmanaged, _ = run_cmd(
            ["dots", "pkg", "list", "-s", "unmanaged", "--filter", native_pm],
            env=env,
        )
        preexisting_unmanaged = [
            line.split(":", 1)[1].strip()
            for line in all_native_unmanaged.splitlines()
            if line.strip().startswith(f"{native_pm}:")
        ]

        cfg = _load_yaml(config_path)
        cfg["pkgs"][native_pm] = ["tree", "nonexistent-remove-me"]
        cfg.setdefault("ignored_pkgs", {})
        # Test exact + glob + re + intentional conflict on tree? No, keep tree clean and test conflict separately
        cfg["ignored_pkgs"][native_pm] = preexisting_unmanaged + ["glob:nonexistent-glob-*", "re:^nonexistent-re-.*"]
        _save_yaml(config_path, cfg)

        # Temporarily trigger conflict warning with exact name
        cfg["ignored_pkgs"][native_pm].append("nonexistent-remove-me")
        _save_yaml(config_path, cfg)
        _, conflict_out, conflict_err = run_cmd(["dots", "pkg", "list", "-s", "pending"], env=env)
        assert "conflicts found" in (conflict_out + conflict_err).lower()
        assert "nonexistent-remove-me" not in conflict_out
        cfg["ignored_pkgs"][native_pm].remove("nonexistent-remove-me")
        _save_yaml(config_path, cfg)

        step("4.4: `dots pkg review` TUI (`q` empty, `q` discard partial, `i`, `r`, `a` + execution order)")
        # Install `pv` outside config.yaml -> becomes single predictable unmanaged package
        if native_pm == "apt":
            run_cmd(["sudo", "apt-get", "install", "-y", "pv"], env=env)
        else:
            run_cmd(["sudo", "pacman", "-S", "--noconfirm", "pv"], env=env)

        # Put `dos2unix` and `nonexistent-remove-me` as pending; `pycowsay` is unmanaged in `uv`, `pv` in native_pm.
        # Add pycowsay to pkgs.uv so it is managed too, leaving exact 3 rows in review:
        # Row 0: pending  <native_pm> dos2unix
        # Row 1: pending  <native_pm> nonexistent-remove-me
        # Row 2: unmanaged <native_pm> pv
        cfg = _load_yaml(config_path)
        cfg["pkgs"][native_pm] = ["tree", "dos2unix", "nonexistent-remove-me"]
        cfg["pkgs"]["uv"] = ["archdots", "pycowsay"]
        _save_yaml(config_path, cfg)

        # Run 1: Quit immediately without decisions -> no prompt
        pty_r1 = PtySession(["dots", "pkg", "review"], env=env)
        pty_r1.expect("dos2unix (0/3)")
        pty_r1.expect("(q)uit")
        pty_r1.send("q")
        rc_r1, out_r1 = pty_r1.wait(timeout=30)
        assert rc_r1 == 0
        assert "Apply partial decisions?" not in out_r1

        # Run 2: Make 1 decision then quit and discard ('n')
        pty_r2 = PtySession(["dots", "pkg", "review"], env=env)
        pty_r2.expect("dos2unix (0/3)")
        pty_r2.expect("(q)uit")
        pty_r2.send("s")  # skip dos2unix
        pty_r2.expect("nonexistent-remove-me (1/3)")
        pty_r2.expect("(q)uit")
        pty_r2.send("q")
        pty_r2.expect("Apply partial decisions?")
        pty_r2.send_line("n")
        rc_r2, _ = pty_r2.wait(timeout=30)
        assert rc_r2 == 0
        assert "nonexistent-remove-me" in _load_yaml(config_path)["pkgs"][native_pm]

        # Run 3: Review all 3 rows: install dos2unix (i), remove nonexistent (r), add pv (a)
        pty_r3 = PtySession(["dots", "pkg", "review"], env=env)
        pty_r3.expect("dos2unix (0/3)")
        pty_r3.expect("(q)uit")
        pty_r3.send("i")
        pty_r3.expect("nonexistent-remove-me (1/3)")
        pty_r3.expect("(q)uit")
        pty_r3.send("r")
        pty_r3.expect("pv (2/3)")
        pty_r3.expect("(q)uit")
        pty_r3.send("a")
        pty_r3.expect("about to install the following pending packages")
        pty_r3.expect("Proceed?")
        pty_r3.send_line("y")
        if native_pm == "pacman":
            pty_r3.expect("Proceed with installation?")
            pty_r3.send_line("y")
        rc_r3, out_r3 = pty_r3.wait(timeout=120)
        assert rc_r3 == 0, f"`dots pkg review` Run 3 failed:\n{out_r3}"

        cfg_after_review = _load_yaml(config_path)
        assert "nonexistent-remove-me" not in cfg_after_review["pkgs"][native_pm]
        assert "pv" in cfg_after_review["pkgs"][native_pm]
        assert "dos2unix" in cfg_after_review["pkgs"][native_pm]
        assert shutil.which("dos2unix") is not None

        # =====================================================================
        # SECTION 5: Custom Packages (PKGBUILD) & `dependencies` state
        # =====================================================================
        step("5.1 & 5.2: Custom PKGBUILD CRUD, `source=()`, topological deps, and `dependencies` state")
        run_cmd(
            [
                "dots",
                "pkg",
                "new",
                "dep-helper",
                "Helper tool",
                "--platform",
                "linux",
                "--url",
                "https://example.com/helper",
                "--sources",
                f"http://127.0.0.1:{FIXTURE_PORT}/hello-tool.tar.gz",
                "--no-edit",
                "-y",
            ],
            env=env,
        )
        packages_root = home / ".config" / "archdots" / "packages"
        dep_pkgbuild = _find_pkgbuild(packages_root, "dep-helper")

        # Keep dep-helper as an indirect dependency of main-app (not directly managed in config.yaml)
        cfg = _load_yaml(config_path)
        if isinstance(cfg.get("pkgs", {}).get("custom"), list) and "dep-helper" in cfg["pkgs"]["custom"]:
            cfg["pkgs"]["custom"].remove("dep-helper")
            _save_yaml(config_path, cfg)

        # Test `dots pkg edit` with non-interactive EDITOR and empty EDITOR fallback
        run_cmd(
            ["dots", "pkg", "edit", "dep-helper"],
            env={**env, "EDITOR": "sed -i s/Helper/UpdatedHelper/"},
        )
        assert "UpdatedHelper" in dep_pkgbuild.read_text(encoding="utf-8")
        # Empty EDITOR fallback test (with PATH keeping nano/vi out or EDITOR=true)
        run_cmd(["dots", "pkg", "edit", "dep-helper"], env={**env, "EDITOR": "true"})

        dep_pkgbuild.write_text(
            'description="UpdatedHelper tool"\n'
            'url="https://example.com/helper"\n'
            "depends=()\n"
            f'source=("http://127.0.0.1:{FIXTURE_PORT}/hello-tool.tar.gz")\n\n'
            "install() {\n"
            f'  mkdir -p "{local_bin}"\n'
            f'  command install -m 755 hello-tool "{local_bin / "hello-tool"}"\n'
            "}\n\n"
            "uninstall() {\n"
            f'  rm -f "{local_bin / "hello-tool"}"\n'
            "}\n\n"
            "check() {\n"
            f'  test -x "{local_bin / "hello-tool"}"\n'
            "}\n",
            encoding="utf-8",
        )

        # Create `main-app` depending on `custom:dep-helper` and `<native_pm>:jq`
        run_cmd(
            [
                "dots",
                "pkg",
                "new",
                "main-app",
                "Main application",
                "--platform",
                "linux",
                "--url",
                "https://example.com/main",
                "--depends",
                "custom:dep-helper",
                f"{native_pm}:jq",
                "--managed",
                "--no-edit",
                "-y",
            ],
            env=env,
        )
        main_pkgbuild = _find_pkgbuild(packages_root, "main-app")
        main_pkgbuild.write_text(
            'description="Main application"\n'
            'url="https://example.com/main"\n'
            f'depends=("custom:dep-helper" "{native_pm}:jq")\n'
            "source=()\n\n"
            "install() {\n"
            f'  mkdir -p "{local_bin}"\n'
            f'  printf "#!/bin/sh\\nhello-tool && jq --version\\n" > "{local_bin / "main-app"}"\n'
            f'  chmod +x "{local_bin / "main-app"}"\n'
            "}\n\n"
            "uninstall() {\n"
            f'  rm -f "{local_bin / "main-app"}"\n'
            "}\n\n"
            "check() {\n"
            f'  test -x "{local_bin / "main-app"}"\n'
            "}\n",
            encoding="utf-8",
        )

        # Windows-only custom pkg must be ignored by Linux pending/sync
        run_cmd(
            [
                "dots",
                "pkg",
                "new",
                "win-only",
                "Windows only package",
                "--platform",
                "windows",
                "--url",
                "https://example.com/win",
                "--managed",
                "--no-edit",
                "-y",
            ],
            env=env,
        )
        _, pending_pkgs_out, _ = run_cmd(["dots", "pkg", "list", "-s", "pending"], env=env)
        assert "custom:main-app" in pending_pkgs_out
        assert "custom:win-only" not in pending_pkgs_out

        # Test `dots pkg info main-app` multi-line output
        _, info_out, _ = run_cmd(["dots", "pkg", "info", "main-app"], env=env)
        assert "name" in info_out and "main-app" in info_out
        assert "\ndescription" in info_out and "\nmanaged" in info_out

        # Sync packages -> installs jq, dep-helper, then main-app
        rc_psync, psync_out = _run_pty_auto_confirm(["dots", "sync", "pkgs"], env=env)
        assert rc_psync == 0, f"`dots sync pkgs` failed:\n{psync_out}"
        assert (local_bin / "hello-tool").is_file()
        assert (local_bin / "main-app").is_file()
        assert shutil.which("jq") is not None

        # Verify `custom:dep-helper` and `<native_pm>:jq` are in `dependencies`, NOT in `unmanaged`
        _, deps_out, _ = run_cmd(["dots", "pkg", "list", "-s", "dependencies"], env=env)
        assert "custom:dep-helper" in deps_out
        assert f"{native_pm}:jq" in deps_out

        _, unm_out_after, _ = run_cmd(["dots", "pkg", "list", "-s", "unmanaged"], env=env)
        assert "custom:dep-helper" not in unm_out_after
        assert f"{native_pm}:jq" not in unm_out_after

        # State transition: add dep-helper to config.yaml -> moves from dependencies to installed
        cfg = _load_yaml(config_path)
        cfg["pkgs"].setdefault("custom", []).append("dep-helper")
        _save_yaml(config_path, cfg)
        _, deps_while_cfg, _ = run_cmd(["dots", "pkg", "list", "-s", "dependencies"], env=env)
        _, inst_while_cfg, _ = run_cmd(["dots", "pkg", "list"], env=env)
        assert "custom:dep-helper" not in deps_while_cfg
        assert "custom:dep-helper" in inst_while_cfg
        cfg["pkgs"]["custom"].remove("dep-helper")
        _save_yaml(config_path, cfg)

        # Create & delete temp custom package
        run_cmd(
            [
                "dots",
                "pkg",
                "new",
                "temp-pkg",
                "Disposable",
                "--platform",
                "linux",
                "--url",
                "https://example.com/temp",
                "--no-edit",
                "-y",
            ],
            env=env,
        )
        run_cmd(["dots", "pkg", "delete", "temp-pkg", "-y"], env=env)
        assert not (packages_root / "linux" / "temp-pkg").exists()
        assert not (packages_root / "temp-pkg").exists()

        # =====================================================================
        # SECTION 6: Health Scripts
        # =====================================================================
        step("6.1: Health script CRUD, check, `dots sync health`, `--unconfigure`, and delete")
        marker_health_file = home / ".marker_health_ok"
        run_cmd(
            [
                "dots",
                "health",
                "new",
                "marker-health",
                "Creates health marker file",
                "--platform",
                "linux",
                "--no-edit",
                "-y",
            ],
            env=env,
        )
        health_root = home / ".config" / "archdots" / "health"
        health_pkgbuild = _find_pkgbuild(health_root, "marker-health")
        health_pkgbuild.write_text(
            'description="Creates health marker file"\n'
            'url=""\n'
            "depends=()\n"
            "source=()\n\n"
            "install() {\n"
            f'  touch "{marker_health_file}"\n'
            "}\n\n"
            "uninstall() {\n"
            f'  rm -f "{marker_health_file}"\n'
            "}\n\n"
            "check() {\n"
            f'  test -f "{marker_health_file}"\n'
            "}\n",
            encoding="utf-8",
        )

        _, hlist_out, _ = run_cmd(["dots", "health", "list"], env=env)
        assert "marker-health" in hlist_out

        _, hinfo_out, _ = run_cmd(["dots", "health", "info", "marker-health"], env=env)
        assert "marker-health" in hinfo_out and "unconfigured" in hinfo_out

        _, hcheck_before, _ = run_cmd(["dots", "health", "check"], env=env)
        assert "marker-health" in hcheck_before and "(unconfigured)" in hcheck_before

        run_cmd(["dots", "sync", "health"], env=env)
        assert marker_health_file.is_file()

        _, hcheck_after, _ = run_cmd(["dots", "health", "check"], env=env)
        assert "marker-health" in hcheck_after and "(unconfigured)" not in hcheck_after

        # Idempotent re-run
        _, hsync_idem, _ = run_cmd(["dots", "sync", "health"], env=env)
        assert "all health scripts are configured" in hsync_idem.lower()

        # Unconfigure and re-sync
        run_cmd(["dots", "sync", "health", "--", "--unconfigure", "marker-health"], env=env)
        assert not marker_health_file.exists()
        run_cmd(["dots", "sync", "health"], env=env)
        assert marker_health_file.is_file()

        run_cmd(
            ["dots", "health", "new", "temp-health", "Disposable health", "--platform", "linux", "--no-edit", "-y"],
            env=env,
        )
        run_cmd(["dots", "health", "delete", "temp-health", "-y"], env=env)
        assert not (health_root / "linux" / "temp-health").exists()
        assert not (health_root / "temp-health").exists()

        # =====================================================================
        # SECTION 7: Settings, Custom User Commands, Full Sync/Push & `dots status`
        # =====================================================================
        step("7.1 & 7.2: `dots settings`, dynamic user commands, and `_` hidden filtering")
        _, dump_out, _ = run_cmd(["dots", "settings", "dump"], env=env)
        assert "main-app" in dump_out

        _, query_raw, _ = run_cmd(["dots", "settings", "query", ".pkgs.custom.0", "--raw"], env=env)
        assert query_raw.strip() == "main-app"

        user_cmds_dir = home / ".config" / "archdots" / "commands"
        user_cmds_dir.mkdir(parents=True, exist_ok=True)
        (user_cmds_dir / "greet.py").write_text(
            '"""\nARCHDOTS\nhelp: custom greeting command\nARCHDOTS\n"""\n'
            'print("hello-from-custom-cmd")\n',
            encoding="utf-8",
        )
        (user_cmds_dir / "_secret.py").write_text(
            '"""\nARCHDOTS\nhelp: hidden command\nARCHDOTS\n"""\nprint("hidden")\n',
            encoding="utf-8",
        )
        hidden_dir = user_cmds_dir / "_hidden_dir"
        hidden_dir.mkdir(exist_ok=True)
        (hidden_dir / "sub.py").write_text(
            '"""\nARCHDOTS\nhelp: hidden folder cmd\nARCHDOTS\n"""\nprint("hidden-dir")\n',
            encoding="utf-8",
        )

        run_cmd(["dots", "--clear-argument-cache"], env=env)
        _, help_with_custom, _ = run_cmd(["dots", "--help"], env=env)
        assert "greet" in help_with_custom
        assert "_secret" not in help_with_custom
        assert "_hidden_dir" not in help_with_custom

        _, greet_out, _ = run_cmd(["dots", "greet"], env=env)
        assert greet_out.strip() == "hello-from-custom-cmd"

        step("7.3: Full `dots sync` (files + pkgs + health + push) & clean `dots status`")
        # Remove `jq` and `dep-helper` if only managed indirectly so Phase 2 ends completely clean,
        # and also add `jq` cleanly if desired? Wait: `jq` is in `dependencies` already!
        rc_full_sync, full_sync_out = _run_pty_auto_confirm(["dots", "sync"], env=env)
        assert rc_full_sync == 0, f"Full `dots sync` failed:\n{full_sync_out}"
        assert "Already Synced" in full_sync_out

        _, status_out, _ = run_cmd(["dots", "status"], env=env)
        for line in status_out.splitlines():
            if line.strip().startswith(("unmanaged", "pending")) and ":" in line:
                val = line.split(":", 1)[1].strip()
                assert val == "0", f"Expected 0 in status line {line!r}, full status:\n{status_out}"

        # Confirm Machine A pushed latest state (including custom greet.py, packages, health scripts)
        cp_log = subprocess.run(
            ["git", "-C", str(bare_repo), "log", "--oneline", "-n", "5"],
            capture_output=True,
            text=True,
            check=True,
        )
        assert cp_log.stdout.strip() != "", "Expected commits pushed to /srv/git/machine_a.git"
    finally:
        server.shutdown()
