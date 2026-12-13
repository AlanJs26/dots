use serde::Deserialize;
use std::fs;
use std::path::PathBuf;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum ViewMode {
    Ui,
    Terminal,
}

impl Default for ViewMode {
    fn default() -> Self {
        Self::Ui
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
#[serde(default)]
pub struct CategoryThreshold {
    pub pending: u32,
    pub unmanaged: u32,
}

impl Default for CategoryThreshold {
    fn default() -> Self {
        Self {
            pending: 1,
            unmanaged: 5,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
#[serde(default)]
pub struct TrayThresholds {
    pub packages: CategoryThreshold,
    pub files: CategoryThreshold,
    pub health: CategoryThreshold,
}

impl Default for TrayThresholds {
    fn default() -> Self {
        Self {
            packages: CategoryThreshold {
                pending: 1,
                unmanaged: 5,
            },
            files: CategoryThreshold {
                pending: 1,
                unmanaged: 5,
            },
            health: CategoryThreshold {
                pending: 1,
                unmanaged: 1,
            },
        }
    }
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
#[serde(default)]
pub struct NotificationsConfig {
    pub enabled: bool,
    pub interval_hours: f64,
    pub thresholds: TrayThresholds,
}

impl Default for NotificationsConfig {
    fn default() -> Self {
        Self {
            enabled: true,
            interval_hours: 6.0,
            thresholds: TrayThresholds::default(),
        }
    }
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
#[serde(default)]
pub struct TrayConfig {
    pub view_mode: ViewMode,
    pub check_interval_minutes: u64,
    pub terminal: Option<String>,
    pub editor: Option<String>,
    pub notifications: NotificationsConfig,
}

impl Default for TrayConfig {
    fn default() -> Self {
        Self {
            view_mode: ViewMode::Ui,
            check_interval_minutes: 30,
            terminal: None,
            editor: None,
            notifications: NotificationsConfig::default(),
        }
    }
}

#[derive(Debug, Default, Deserialize)]
struct RootConfig {
    #[serde(default)]
    tray: Option<TrayConfig>,
}

pub fn archdots_config_dir() -> PathBuf {
    if let Some(home) = dirs::home_dir() {
        home.join(".config").join("archdots")
    } else {
        PathBuf::from(".config/archdots")
    }
}

pub fn load_tray_config() -> TrayConfig {
    let config_path = archdots_config_dir().join("config.yaml");
    match fs::read_to_string(config_path) {
        Ok(contents) => parse_tray_config_yaml(&contents),
        Err(_) => TrayConfig::default(),
    }
}

pub fn parse_tray_config_yaml(yaml: &str) -> TrayConfig {
    let mut cfg = serde_yaml::from_str::<RootConfig>(yaml)
        .ok()
        .and_then(|r| r.tray)
        .unwrap_or_default();

    if cfg.check_interval_minutes == 0 {
        cfg.check_interval_minutes = 1;
    }
    if cfg.notifications.interval_hours < 0.1 {
        cfg.notifications.interval_hours = 0.1;
    }
    cfg
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn defaults_when_tray_section_missing() {
        let cfg = parse_tray_config_yaml("pkgs:\n  pacman:\n    - git\n");
        assert_eq!(cfg, TrayConfig::default());
    }

    #[test]
    fn partial_override_keeps_defaults() {
        let yaml = r#"
tray:
  view_mode: terminal
  notifications:
    enabled: false
    thresholds:
      packages:
        pending: 3
"#;
        let cfg = parse_tray_config_yaml(yaml);
        assert_eq!(cfg.view_mode, ViewMode::Terminal);
        assert_eq!(cfg.check_interval_minutes, 30);
        assert!(!cfg.notifications.enabled);
        assert_eq!(cfg.notifications.thresholds.packages.pending, 3);
        assert_eq!(cfg.notifications.thresholds.packages.unmanaged, 5);
        assert_eq!(cfg.notifications.thresholds.health.unmanaged, 1);
    }
}
