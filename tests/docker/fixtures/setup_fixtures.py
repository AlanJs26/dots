"""Local deterministic fixtures (HTTP artifacts & bare Git repos) for Docker usability tests."""

from __future__ import annotations

import functools
import http.server
import io
import os
import shutil
import socketserver
import subprocess
import tarfile
import threading
from pathlib import Path

HTTP_DIR = Path("/tmp/fixtures/http")
GIT_DIR = Path("/srv/git")
FIXTURE_PORT = 18765


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:
        pass


class _ThreadingTCPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def create_bare_repo(name: str) -> Path:
    repo_path = GIT_DIR / name
    if repo_path.exists():
        shutil.rmtree(repo_path)
    repo_path.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["git", "init", "--bare", "--initial-branch=main", str(repo_path)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return repo_path


def _build_hello_tool_tarball(dest: Path) -> None:
    script = b"#!/bin/sh\necho hello-tool-ok\n"
    with tarfile.open(dest, "w:gz") as tf:
        info = tarfile.TarInfo(name="hello-tool")
        info.size = len(script)
        info.mode = 0o755
        tf.addfile(info, io.BytesIO(script))


def _build_tiny_npm_tarball(dest: Path) -> None:
    pkg_json = (
        b'{\n'
        b'  "name": "archdots-dummy-npm",\n'
        b'  "version": "1.0.0",\n'
        b'  "description": "dummy npm package for docker test",\n'
        b'  "bin": { "archdots-dummy-npm": "index.js" }\n'
        b'}\n'
    )
    index_js = b"#!/usr/bin/env node\nconsole.log('dummy-npm-ok');\n"
    with tarfile.open(dest, "w:gz") as tf:
        for name, data, mode in (
            ("package/package.json", pkg_json, 0o644),
            ("package/index.js", index_js, 0o755),
        ):
            info = tarfile.TarInfo(name=name)
            info.size = len(data)
            info.mode = mode
            tf.addfile(info, io.BytesIO(data))


def _build_dummy_deb(dest: Path) -> None:
    if not shutil.which("dpkg-deb"):
        return
    staging = Path("/tmp/fixtures/deb_build")
    if staging.exists():
        shutil.rmtree(staging)
    (staging / "DEBIAN").mkdir(parents=True)
    (staging / "usr" / "bin").mkdir(parents=True)

    (staging / "DEBIAN" / "control").write_text(
        "Package: dummy-hello\n"
        "Version: 1.0.0\n"
        "Section: utils\n"
        "Priority: optional\n"
        "Architecture: all\n"
        "Maintainer: archdots-test <test@localhost>\n"
        "Description: Dummy deb package for archdots usability tests\n",
        encoding="utf-8",
    )
    bin_path = staging / "usr" / "bin" / "dummy-hello"
    bin_path.write_text("#!/bin/sh\necho dummy-hello-ok\n", encoding="utf-8")
    os.chmod(bin_path, 0o755)

    subprocess.run(
        ["dpkg-deb", "--build", str(staging), str(dest)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def prepare_fixtures(dots_tarball: Path = Path("/workspace/dots.tar.gz")) -> None:
    HTTP_DIR.mkdir(parents=True, exist_ok=True)
    GIT_DIR.mkdir(parents=True, exist_ok=True)

    if dots_tarball.is_file():
        shutil.copy2(dots_tarball, HTTP_DIR / "dots.tar.gz")

    _build_hello_tool_tarball(HTTP_DIR / "hello-tool.tar.gz")
    _build_tiny_npm_tarball(HTTP_DIR / "archdots-dummy-npm-1.0.0.tgz")
    _build_dummy_deb(HTTP_DIR / "dummy-hello_1.0.0_all.deb")


def start_http_server(port: int = FIXTURE_PORT) -> _ThreadingTCPServer:
    handler = functools.partial(_QuietHandler, directory=str(HTTP_DIR))
    server = _ThreadingTCPServer(("127.0.0.1", port), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server
