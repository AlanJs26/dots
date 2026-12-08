FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive
ENV LANG=C.UTF-8
ENV LC_ALL=C.UTF-8

# Keep apt lists cached so `apt-get install` in tests works without needing another `apt-get update`
RUN apt-get update && apt-get install -y --no-install-recommends \
    sudo \
    curl \
    ca-certificates \
    git \
    tar \
    unzip \
    gzip \
    dpkg-dev \
    python3 \
    nodejs \
    npm \
    xz-utils

# Install uv outside default PATH so Phase 1 tests install.sh bootstrapping uv,
# while Phases 2 & 3 can use /opt/uv/uv directly.
RUN mkdir -p /opt/uv && \
    curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/opt/uv INSTALLER_NO_MODIFY_PATH=1 sh

RUN useradd -m -s /bin/bash tester && \
    echo "tester ALL=(ALL) NOPASSWD: ALL" > /etc/sudoers.d/tester && \
    chmod 0440 /etc/sudoers.d/tester

RUN mkdir -p /srv/git && chown -R tester:tester /srv/git

USER tester
WORKDIR /home/tester
