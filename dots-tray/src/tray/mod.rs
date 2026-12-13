#[cfg(target_os = "linux")]
pub mod linux;
#[cfg(target_os = "windows")]
pub mod windows;

use crate::state::{AppState, TrayIconKind};

pub const ICON_OK_PNG: &[u8] = include_bytes!("../../assets/icon_ok.png");
pub const ICON_ALERT_PNG: &[u8] = include_bytes!("../../assets/icon_alert.png");
pub const ICON_SYNCING_PNG: &[u8] = include_bytes!("../../assets/icon_syncing.png");

pub fn icon_bytes(kind: TrayIconKind) -> &'static [u8] {
    match kind {
        TrayIconKind::Ok => ICON_OK_PNG,
        TrayIconKind::Alert => ICON_ALERT_PNG,
        TrayIconKind::Syncing => ICON_SYNCING_PNG,
    }
}

pub struct StatusSummaryLines {
    pub packages: String,
    pub files: String,
    pub health: String,
    pub tooltip: String,
}

pub fn format_status_lines(state: &AppState) -> StatusSummaryLines {
    if state.syncing && state.status.is_none() {
        return StatusSummaryLines {
            packages: "Packages: checking...".to_string(),
            files: "Files: checking...".to_string(),
            health: "Health: checking...".to_string(),
            tooltip: "archdots — Checking status...".to_string(),
        };
    }

    if let Some(ref err) = state.last_error {
        return StatusSummaryLines {
            packages: "Packages: unavailable".to_string(),
            files: "Files: unavailable".to_string(),
            health: format!("Error: {err}"),
            tooltip: format!("archdots — Error: {err}"),
        };
    }

    match state.status {
        Some(ref s) => {
            let packages = format!(
                "Packages: {} pending · {} unmanaged",
                s.packages.pending, s.packages.unmanaged
            );
            let files = format!(
                "Files: {} pending · {} unmanaged",
                s.files.pending, s.files.unmanaged
            );
            let health = if s.health.unmanaged > 0 {
                format!(
                    "Health: {} pending · {} unmanaged",
                    s.health.pending, s.health.unmanaged
                )
            } else {
                format!("Health: {} pending", s.health.pending)
            };
            let tooltip = format!("archdots\n{packages}\n{files}\n{health}");
            StatusSummaryLines {
                packages,
                files,
                health,
                tooltip,
            }
        }
        None => StatusSummaryLines {
            packages: "Packages: —".to_string(),
            files: "Files: —".to_string(),
            health: "Health: —".to_string(),
            tooltip: "archdots".to_string(),
        },
    }
}
