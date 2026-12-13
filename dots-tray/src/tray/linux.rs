use crate::config::load_tray_config;
use crate::runner::{execute_action, TrayAction};
use crate::state::{AppState, TrayIconKind};
use crate::tray::{format_status_lines, icon_bytes};
use ksni::blocking::{Handle, TrayMethods};
use ksni::menu::StandardItem;
use ksni::{Icon, MenuItem, ToolTip, Tray};
use std::sync::{Arc, Mutex};

fn decode_argb32_icon(kind: TrayIconKind) -> Icon {
    let img = image::load_from_memory(icon_bytes(kind))
        .expect("embedded PNG icon must be valid")
        .to_rgba8();
    let (width, height) = (img.width() as i32, img.height() as i32);
    let mut data = Vec::with_capacity((width * height * 4) as usize);
    for px in img.pixels() {
        data.push(px[3]);
        data.push(px[0]);
        data.push(px[1]);
        data.push(px[2]);
    }
    Icon {
        width,
        height,
        data,
    }
}

pub struct LinuxTray {
    state: Arc<Mutex<AppState>>,
    on_refresh: Arc<dyn Fn() + Send + Sync>,
    icon_ok: Icon,
    icon_alert: Icon,
    icon_syncing: Icon,
}

impl LinuxTray {
    fn trigger(&self, action: TrayAction) {
        let cfg = load_tray_config();
        execute_action(action, &cfg, Arc::clone(&self.on_refresh));
    }
}

impl Tray for LinuxTray {
    fn id(&self) -> String {
        "archdots-tray".to_string()
    }

    fn title(&self) -> String {
        "archdots".to_string()
    }

    fn icon_pixmap(&self) -> Vec<Icon> {
        let kind = self
            .state
            .lock()
            .map(|s| s.icon_kind())
            .unwrap_or(TrayIconKind::Ok);
        let icon = match kind {
            TrayIconKind::Ok => self.icon_ok.clone(),
            TrayIconKind::Alert => self.icon_alert.clone(),
            TrayIconKind::Syncing => self.icon_syncing.clone(),
        };
        vec![icon]
    }

    fn tool_tip(&self) -> ToolTip {
        let summary = self
            .state
            .lock()
            .map(|s| format_status_lines(&s).tooltip)
            .unwrap_or_else(|_| "archdots".to_string());
        ToolTip {
            title: "archdots".to_string(),
            description: summary,
            ..Default::default()
        }
    }

    fn activate(&mut self, _x: i32, _y: i32) {
        (self.on_refresh)();
    }

    fn menu(&self) -> Vec<MenuItem<Self>> {
        let summary = self
            .state
            .lock()
            .map(|s| format_status_lines(&s))
            .unwrap_or_else(|_| format_status_lines(&AppState::default()));

        vec![
            StandardItem {
                label: "Refresh status".to_string(),
                activate: Box::new(|this: &mut Self| this.trigger(TrayAction::Refresh)),
                ..Default::default()
            }
            .into(),
            StandardItem {
                label: summary.packages,
                enabled: false,
                ..Default::default()
            }
            .into(),
            StandardItem {
                label: summary.files,
                enabled: false,
                ..Default::default()
            }
            .into(),
            StandardItem {
                label: summary.health,
                enabled: false,
                ..Default::default()
            }
            .into(),
            MenuItem::Separator,
            StandardItem {
                label: "Run Sync".to_string(),
                activate: Box::new(|this: &mut Self| this.trigger(TrayAction::Sync)),
                ..Default::default()
            }
            .into(),
            StandardItem {
                label: "Run Review".to_string(),
                activate: Box::new(|this: &mut Self| this.trigger(TrayAction::Review)),
                ..Default::default()
            }
            .into(),
            StandardItem {
                label: "Configure Health".to_string(),
                activate: Box::new(|this: &mut Self| this.trigger(TrayAction::HealthConfigureAll)),
                ..Default::default()
            }
            .into(),
            StandardItem {
                label: "Open config".to_string(),
                activate: Box::new(|this: &mut Self| this.trigger(TrayAction::OpenConfig)),
                ..Default::default()
            }
            .into(),
            MenuItem::Separator,
            StandardItem {
                label: "Quit".to_string(),
                activate: Box::new(|this: &mut Self| this.trigger(TrayAction::Quit)),
                ..Default::default()
            }
            .into(),
        ]
    }
}

pub struct TrayController {
    handle: Handle<LinuxTray>,
}

impl TrayController {
    pub fn notify_state_changed(&self) {
        self.handle.update(|_| {});
    }
}

pub fn start_tray_loop(
    state: Arc<Mutex<AppState>>,
    on_refresh: Arc<dyn Fn() + Send + Sync>,
) -> Result<(TrayController, impl FnOnce()), String> {
    let tray = LinuxTray {
        state,
        on_refresh,
        icon_ok: decode_argb32_icon(TrayIconKind::Ok),
        icon_alert: decode_argb32_icon(TrayIconKind::Alert),
        icon_syncing: decode_argb32_icon(TrayIconKind::Syncing),
    };
    let handle = tray
        .spawn()
        .map_err(|e| format!("Failed to spawn ksni tray: {e}"))?;

    let controller = TrayController { handle };
    let run_loop = || loop {
        std::thread::sleep(std::time::Duration::from_secs(60));
    };
    Ok((controller, run_loop))
}
