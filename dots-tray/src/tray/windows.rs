use crate::config::load_tray_config;
use crate::runner::{execute_action, TrayAction};
use crate::state::{AppState, TrayIconKind};
use crate::tray::{format_status_lines, icon_bytes};
use muda::{Menu, MenuEvent, MenuItem, PredefinedMenuItem};
use std::sync::mpsc::{self, Sender};
use std::sync::{Arc, Mutex};
use tray_icon::{Icon, TrayIcon, TrayIconBuilder};
use windows_sys::Win32::UI::WindowsAndMessaging::{
    DispatchMessageW, GetMessageW, TranslateMessage, MSG,
};

fn decode_win_icon(kind: TrayIconKind) -> Icon {
    let img = image::load_from_memory(icon_bytes(kind))
        .expect("embedded PNG icon must be valid")
        .to_rgba8();
    let (w, h) = (img.width(), img.height());
    Icon::from_rgba(img.into_raw(), w, h).expect("valid icon RGBA")
}

#[derive(Clone)]
pub struct TrayController {
    tx: Sender<()>,
}

impl TrayController {
    pub fn notify_state_changed(&self) {
        let _ = self.tx.send(());
    }
}

pub fn run_windows_tray(
    state: Arc<Mutex<AppState>>,
    on_refresh: Arc<dyn Fn() + Send + Sync>,
    start_poller: impl FnOnce(TrayController),
) -> Result<(), String> {
    let icon_ok = decode_win_icon(TrayIconKind::Ok);
    let icon_alert = decode_win_icon(TrayIconKind::Alert);
    let icon_syncing = decode_win_icon(TrayIconKind::Syncing);

    let item_pkgs = MenuItem::new("Packages: —", false, None);
    let item_files = MenuItem::new("Files: —", false, None);
    let item_health = MenuItem::new("Health: —", false, None);

    let item_refresh = MenuItem::new("Refresh status", true, None);
    let item_sync = MenuItem::new("Run Sync", true, None);
    let item_review = MenuItem::new("Run Review", true, None);
    let item_health_cfg = MenuItem::new("Configure Health", true, None);
    let item_open_cfg = MenuItem::new("Open config", true, None);
    let item_quit = MenuItem::new("Quit", true, None);

    let menu = Menu::new();
    let _ = menu.append_items(&[
        &item_refresh,
        &item_pkgs,
        &item_files,
        &item_health,
        &PredefinedMenuItem::separator(),
        &item_sync,
        &item_review,
        &item_health_cfg,
        &item_open_cfg,
        &PredefinedMenuItem::separator(),
        &item_quit,
    ]);

    let tray_icon: TrayIcon = TrayIconBuilder::new()
        .with_menu(Box::new(menu))
        .with_tooltip("archdots")
        .with_icon(icon_ok.clone())
        .build()
        .map_err(|e| format!("Failed to create Windows tray icon: {e}"))?;
    tray_icon.set_show_menu_on_left_click(true);

    let (tx, rx) = mpsc::channel();
    start_poller(TrayController { tx });

    let refresh_id = item_refresh.id().clone();
    let sync_id = item_sync.id().clone();
    let review_id = item_review.id().clone();
    let health_id = item_health_cfg.id().clone();
    let open_cfg_id = item_open_cfg.id().clone();
    let quit_id = item_quit.id().clone();

    let menu_rx = MenuEvent::receiver();

    let mut msg: MSG = unsafe { std::mem::zeroed() };
    loop {
        while rx.try_recv().is_ok() {
            if let Ok(guard) = state.lock() {
                let summary = format_status_lines(&guard);
                item_pkgs.set_text(summary.packages);
                item_files.set_text(summary.files);
                item_health.set_text(summary.health);
                let _ = tray_icon.set_tooltip(Some(summary.tooltip));
                let icon = match guard.icon_kind() {
                    TrayIconKind::Ok => icon_ok.clone(),
                    TrayIconKind::Alert => icon_alert.clone(),
                    TrayIconKind::Syncing => icon_syncing.clone(),
                };
                let _ = tray_icon.set_icon(Some(icon));
            }
        }

        while let Ok(event) = menu_rx.try_recv() {
            let cfg = load_tray_config();
            let action = if event.id == refresh_id {
                Some(TrayAction::Refresh)
            } else if event.id == sync_id {
                Some(TrayAction::Sync)
            } else if event.id == review_id {
                Some(TrayAction::Review)
            } else if event.id == health_id {
                Some(TrayAction::HealthConfigureAll)
            } else if event.id == open_cfg_id {
                Some(TrayAction::OpenConfig)
            } else if event.id == quit_id {
                Some(TrayAction::Quit)
            } else {
                None
            };
            if let Some(act) = action {
                execute_action(act, &cfg, Arc::clone(&on_refresh));
            }
        }

        let res = unsafe { GetMessageW(&mut msg, std::ptr::null_mut(), 0, 0) };
        if res <= 0 {
            break;
        }
        unsafe {
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
    }

    Ok(())
}
