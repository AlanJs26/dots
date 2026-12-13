use serde::Deserialize;
use std::time::Instant;

#[derive(Debug, Clone, Default, Deserialize)]
pub struct PackagesStatus {
    #[serde(default)]
    pub managed: u32,
    #[serde(default)]
    pub unmanaged: u32,
    #[serde(default)]
    pub pending: u32,
    #[serde(default)]
    pub dependencies: u32,
    #[serde(default)]
    pub registry: u32,
    #[serde(default)]
    pub ignored: u32,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct FilesStatus {
    #[serde(default)]
    pub managed: u32,
    #[serde(default)]
    pub pending: u32,
    #[serde(default)]
    pub unmanaged: u32,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct HealthStatus {
    #[serde(default)]
    pub configured: u32,
    #[serde(default)]
    pub pending: u32,
    #[serde(default)]
    pub unmanaged: u32,
    #[serde(default)]
    pub registry: u32,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct DotsStatus {
    #[serde(default)]
    pub packages: PackagesStatus,
    #[serde(default)]
    pub files: FilesStatus,
    #[serde(default)]
    pub health: HealthStatus,
}

impl DotsStatus {
    pub fn total_attention(&self) -> u32 {
        self.packages.pending
            + self.packages.unmanaged
            + self.files.pending
            + self.files.unmanaged
            + self.health.pending
            + self.health.unmanaged
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TrayIconKind {
    Ok,
    Alert,
    Syncing,
}

#[derive(Debug)]
pub struct AppState {
    pub status: Option<DotsStatus>,
    pub last_error: Option<String>,
    pub syncing: bool,
    pub last_notified_at: Option<Instant>,
}

impl Default for AppState {
    fn default() -> Self {
        Self {
            status: None,
            last_error: None,
            syncing: false,
            last_notified_at: None,
        }
    }
}

impl AppState {
    pub fn icon_kind(&self) -> TrayIconKind {
        if self.syncing {
            return TrayIconKind::Syncing;
        }
        if self.last_error.is_some() {
            return TrayIconKind::Alert;
        }
        if let Some(ref s) = self.status {
            if s.total_attention() > 0 {
                return TrayIconKind::Alert;
            }
        }
        TrayIconKind::Ok
    }
}
