pub mod pty_stream;
pub mod terminal;
pub mod ui_window;

use crate::config::{TrayConfig, ViewMode};
use crate::notifier::send_notification;
use crate::runner::terminal::{open_config_in_editor, run_in_external_terminal};
use std::process::Command;
use std::sync::Arc;
use std::thread;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TrayAction {
    Refresh,
    Sync,
    Review,
    HealthConfigureAll,
    OpenConfig,
    Quit,
}

pub fn spawn_ui_subprocess<F>(action_arg: &str, on_done: F)
where
    F: FnOnce() + Send + 'static,
{
    let arg = action_arg.to_string();
    thread::spawn(move || {
        match std::env::current_exe() {
            Ok(exe) => {
                let _ = Command::new(exe).args(["--ui-action", &arg]).status();
            }
            Err(e) => {
                send_notification("archdots", &format!("Failed to launch UI action: {e}"));
            }
        }
        on_done();
    });
}

pub fn execute_action(
    action: TrayAction,
    cfg: &TrayConfig,
    on_refresh: Arc<dyn Fn() + Send + Sync>,
) {
    match action {
        TrayAction::Refresh => {
            on_refresh();
        }
        TrayAction::Sync => match cfg.view_mode {
            ViewMode::Ui => {
                spawn_ui_subprocess("sync", move || on_refresh());
            }
            ViewMode::Terminal => {
                if let Err(e) = run_in_external_terminal(&["sync"], cfg) {
                    send_notification("archdots", &e);
                }
            }
        },
        TrayAction::HealthConfigureAll => match cfg.view_mode {
            ViewMode::Ui => {
                spawn_ui_subprocess("health", move || on_refresh());
            }
            ViewMode::Terminal => {
                if let Err(e) = run_in_external_terminal(&["health", "_sync"], cfg) {
                    send_notification("archdots", &e);
                }
            }
        },
        TrayAction::Review => {
            if let Err(e) = run_in_external_terminal(&["pkg", "review"], cfg) {
                send_notification("archdots", &e);
            }
        }
        TrayAction::OpenConfig => {
            if let Err(e) = open_config_in_editor(cfg) {
                send_notification("archdots", &e);
            }
        }
        TrayAction::Quit => {
            std::process::exit(0);
        }
    }
}
