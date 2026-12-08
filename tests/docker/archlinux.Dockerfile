FROM archlinux:latest

ENV LANG=C.UTF-8
ENV LC_ALL=C.UTF-8

RUN pacman -Syu --noconfirm \
    sudo \
    base-devel \
    curl \
    ca-certificates \
    git \
    tar \
    unzip \
    gzip \
    python \
    nodejs \
    npm

RUN useradd -m -s /bin/bash tester && \
    echo "tester ALL=(ALL) NOPASSWD: ALL" > /etc/sudoers.d/tester && \
    chmod 0440 /etc/sudoers.d/tester

# Build and install yay-bin so Archdots Pacman(aur_helper="yay") works out of the box
USER tester
RUN git clone https://aur.archlinux.org/yay-bin.git /tmp/yay-bin && \
    cd /tmp/yay-bin && \
    makepkg -si --noconfirm && \
    rm -rf /tmp/yay-bin /home/tester/.cache /home/tester/.config /home/tester/.local

USER root
RUN mkdir -p /opt/uv /srv/git && \
    chown -R tester:tester /srv/git && \
    curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/opt/uv INSTALLER_NO_MODIFY_PATH=1 sh

USER tester
WORKDIR /home/tester
