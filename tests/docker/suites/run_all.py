"""Container entrypoint for running Docker usability test phases."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _ensure_volume_perms() -> None:
    uid_gid = f"{os.getuid()}:{os.getgid()}"
    for path in ("/tmp/uv-cache", "/srv/git"):
        p = Path(path)
        if p.exists() and not os.access(p, os.W_OK):
            subprocess.run(["sudo", "chown", "-R", uid_gid, path], check=False)


def main() -> int:
    _ensure_volume_perms()
    parser = argparse.ArgumentParser(description="Run archdots Docker usability test suite")
    parser.add_argument(
        "phase",
        choices=["phase1", "phase2", "phase3"],
        help="Test phase to run in this fresh container",
    )
    args = parser.parse_args()

    if args.phase == "phase1":
        from suites.phase1_bootstrap import run_phase1
        run_phase1()
    elif args.phase == "phase2":
        from suites.phase2_workflows import run_phase2
        run_phase2()
    elif args.phase == "phase3":
        from suites.phase3_restore import run_phase3
        run_phase3()

    print(f"\n[PASS] {args.phase} completed successfully!", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
