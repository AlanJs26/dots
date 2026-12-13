use crate::config::{archdots_config_dir, TrayConfig};
use crate::dots_cli::resolve_dots_command;
use std::process::Command;

fn command_exists(name: &str) -> bool {
    #[cfg(target_os = "windows")]
    let check_cmd = Command::new("where").arg(name).output();
    #[cfg(not(target_os = "windows"))]
    let check_cmd = Command::new("which").arg(name).output();

    matches!(check_cmd, Ok(out) if out.status.success())
}

pub fn run_in_external_terminal(dots_args: &[&str], cfg: &TrayConfig) -> Result<(), String> {
    let dots_bin = resolve_dots_command();
    let full_cmd = if dots_args.is_empty() {
        dots_bin
    } else {
        format!("{} {}", dots_bin, dots_args.join(" "))
    };

    #[cfg(target_os = "windows")]
    {
        let ps_script = format!(
            "& {}; Write-Host ''; Read-Host 'Press Enter to close'",
            full_cmd
        );
        if let Some(ref term) = cfg.terminal {
            Command::new(term)
                .args(["powershell", "-NoLogo", "-Command", &ps_script])
                .spawn()
                .map_err(|e| format!("Failed to launch terminal `{term}`: {e}"))?;
            return Ok(());
        }
        if command_exists("wt") {
            Command::new("wt")
                .args(["powershell", "-NoLogo", "-Command", &ps_script])
                .spawn()
                .map_err(|e| format!("Failed to launch Windows Terminal: {e}"))?;
        } else {
            Command::new("powershell")
                .args(["-NoLogo", "-Command", &ps_script])
                .spawn()
                .map_err(|e| format!("Failed to launch PowerShell: {e}"))?;
        }
        return Ok(());
    }

    #[cfg(not(target_os = "windows"))]
    {
        let shell_cmd = format!(
            "{full_cmd}; echo ''; printf 'Press Enter to close...'; read -r _"
        );
        let candidates = [
            cfg.terminal.clone(),
            std::env::var("TERMINAL").ok(),
            Some("kitty".to_string()),
            Some("alacritty".to_string()),
            Some("wezterm".to_string()),
            Some("foot".to_string()),
            Some("gnome-terminal".to_string()),
            Some("konsole".to_string()),
            Some("xfce4-terminal".to_string()),
            Some("xterm".to_string()),
        ];

        for candidate in candidates.into_iter().flatten() {
            if candidate.trim().is_empty() || !command_exists(&candidate) {
                continue;
            }
            let spawn_res = match candidate.as_str() {
                "gnome-terminal" => Command::new(&candidate)
                    .args(["--", "sh", "-c", &shell_cmd])
                    .spawn(),
                "wezterm" => Command::new(&candidate)
                    .args(["start", "--", "sh", "-c", &shell_cmd])
                    .spawn(),
                _ => Command::new(&candidate)
                    .args(["-e", "sh", "-c", &shell_cmd])
                    .spawn(),
            };
            if spawn_res.is_ok() {
                return Ok(());
            }
        }
        Err("No supported terminal emulator found".to_string())
    }
}

pub fn open_config_in_editor(cfg: &TrayConfig) -> Result<(), String> {
    let config_dir = archdots_config_dir();
    let editor = cfg
        .editor
        .clone()
        .or_else(|| std::env::var("EDITOR").ok())
        .filter(|s| !s.trim().is_empty());

    if let Some(ed) = editor {
        let lower = ed.to_lowercase();
        let is_tui_editor = ["nvim", "vim", "vi", "nano", "hx", "helix", "emacs"]
            .iter()
            .any(|name| lower == *name || lower.ends_with(&format!("/{name}")));

        if is_tui_editor {
            #[cfg(not(target_os = "windows"))]
            {
                let shell_cmd = format!("{} \"{}\"", ed, config_dir.display());
                let term = cfg
                    .terminal
                    .clone()
                    .or_else(|| std::env::var("TERMINAL").ok())
                    .unwrap_or_else(|| "xterm".to_string());
                Command::new(&term)
                    .args(["-e", "sh", "-c", &shell_cmd])
                    .spawn()
                    .map_err(|e| format!("Failed to open editor `{ed}` in `{term}`: {e}"))?;
                return Ok(());
            }
        }

        Command::new(&ed)
            .arg(&config_dir)
            .spawn()
            .map_err(|e| format!("Failed to open editor `{ed}`: {e}"))?;
        return Ok(());
    }

    #[cfg(target_os = "windows")]
    {
        Command::new("explorer")
            .arg(&config_dir)
            .spawn()
            .map_err(|e| format!("Failed to open Explorer: {e}"))?;
    }
    #[cfg(not(target_os = "windows"))]
    {
        Command::new("xdg-open")
            .arg(&config_dir)
            .spawn()
            .map_err(|e| format!("Failed to run xdg-open: {e}"))?;
    }
    Ok(())
}
