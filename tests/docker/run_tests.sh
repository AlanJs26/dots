#!/usr/bin/env bash
set -euo pipefail

TARGET="${1:-all}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
WORK_STAGE="$(mktemp -d)"

cleanup() {
    rm -rf "$WORK_STAGE"
    if [[ -n "${GIT_VOL_UBUNTU:-}" ]]; then
        docker volume rm -f "$GIT_VOL_UBUNTU" >/dev/null 2>&1 || true
    fi
    if [[ -n "${GIT_VOL_ARCH:-}" ]]; then
        docker volume rm -f "$GIT_VOL_ARCH" >/dev/null 2>&1 || true
    fi
}
trap cleanup EXIT

echo "[host] Packaging current workspace into dots.tar.gz..."
tar -C "$REPO_ROOT" \
    --exclude='.git' \
    --exclude='.venv' \
    --exclude='__pycache__' \
    --exclude='*.pyc' \
    --exclude='build' \
    --exclude='tests/docker/.stage' \
    -czf "$WORK_STAGE/dots.tar.gz" .

cp "$REPO_ROOT/install.sh" "$WORK_STAGE/install.sh"
chmod +x "$WORK_STAGE/install.sh"
cp -r "$SCRIPT_DIR/fixtures" "$WORK_STAGE/fixtures"
cp -r "$SCRIPT_DIR/suites" "$WORK_STAGE/suites"
chmod -R a+rX "$WORK_STAGE"

docker volume create archdots-uv-cache >/dev/null

run_distro() {
    local distro="$1"
    local dockerfile="$SCRIPT_DIR/${distro}.Dockerfile"
    local image="archdots-test-${distro}"
    local git_vol="archdots-git-${distro}-$$"

    if [[ "$distro" == "ubuntu" ]]; then
        GIT_VOL_UBUNTU="$git_vol"
    else
        GIT_VOL_ARCH="$git_vol"
    fi

    echo ""
    echo "============================================================"
    echo "[host] Building Docker image: $image"
    echo "============================================================"
    docker build -f "$dockerfile" -t "$image" "$SCRIPT_DIR"

    docker volume create "$git_vol" >/dev/null

    for phase in phase1 phase2 phase3; do
        echo ""
        echo "------------------------------------------------------------"
        echo "[host] Running $distro -> $phase (fresh container)"
        echo "------------------------------------------------------------"
        docker run --rm \
            -v "$WORK_STAGE:/workspace:ro" \
            -v "$git_vol:/srv/git" \
            -v "archdots-uv-cache:/tmp/uv-cache" \
            "$image" \
            python3 /workspace/suites/run_all.py "$phase"
    done

    docker volume rm -f "$git_vol" >/dev/null 2>&1 || true
    echo ""
    echo "[PASS] All phases passed on $distro!"
}

case "$TARGET" in
    ubuntu|archlinux)
        run_distro "$TARGET"
        ;;
    all)
        run_distro ubuntu
        run_distro archlinux
        ;;
    *)
        echo "Usage: $0 [ubuntu|archlinux|all]" >&2
        exit 1
        ;;
esac
