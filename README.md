<div align="center">
  <img src="./assets/logo.svg" alt="archdots logo" width="84" height="84" />
  <h1>archdots</h1>
  <p><strong>Replicate your entire workstation&mdash;dotfiles, packages, custom builds, and setup scripts&mdash;from a single Git repository.</strong></p>
  <p>
    <a href="https://alanjs26.github.io/dots_docs/">Documentation</a> &bull;
    <a href="https://alanjs26.github.io/dots_docs/getting-started/quickstart/">Quick Start</a> &bull;
    <a href="https://alanjs26.github.io/dots_docs/reference/cli/core/">CLI Reference</a>
  </p>
</div>

<p align="center">
  <img src="./assets/demo.gif" alt="archdots demo: dots status and dots sync" width="760" />
</p>

## What is archdots?

**archdots** (`dots`) is a cross-platform declarative workstation manager for **Linux** (`pacman`/`yay`, `apt`, `deb`) and **Windows** (`winget`, `scoop`, Git Bash), alongside language tooling (`uv`, `npm`).

Once initialized on a machine, `dots sync` keeps your configuration files, installed software, custom build recipes, and post-setup OS hooks synchronized with Git.

## Core Capabilities

- **Declarative Dotfiles (`chezmoi`):** Track and sync home configuration with anti-umask diff filtering and parallel re-add commits.
- **Multi-Manager Packages & Review TUI:** Manage system and language packages across 7 managers and audit `unmanaged` / `pending` software interactively with `dots pkg review`.
- **Custom PKGBUILDs & Health Scripts:** Author portable, Lark-parsed `PKGBUILD` recipes for custom software builds and idempotent system checks/tweaks with dependency graph ordering.
- **External Repositories & Extensible CLI:** Share modular `packages/`, `health/`, and drop-in Python/shell `commands/` across machines with pinned Git commit lockfiles.

## Quick Installation

Bootstrap `uv`, `archdots`, and interactive setup (`dots init`) in one command:

**Linux (Bash)**
```sh
curl -fsSL https://raw.githubusercontent.com/AlanJs26/dots/main/install.sh | sh -s -- --run-init
```

**Windows (PowerShell)**
```powershell
irm https://raw.githubusercontent.com/AlanJs26/dots/main/install.ps1 | iex
```

## Documentation

Full guides, architecture concepts, specs, and CLI references are available in the **[archdots Documentation](https://alanjs26.github.io/dots_docs/)**:

- [Getting Started & Installation](https://alanjs26.github.io/dots_docs/getting-started/introduction/)
- [Core Concepts & Package States](https://alanjs26.github.io/dots_docs/concepts/states/)
- [Guides (Dotfiles, PKGBUILDs, Health Scripts, External Repos)](https://alanjs26.github.io/dots_docs/guides/dotfiles/)
- [CLI & Configuration Reference](https://alanjs26.github.io/dots_docs/reference/cli/core/)
