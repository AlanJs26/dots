#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod config;
mod dots_cli;
mod notifier;
mod runner;
mod state;
mod tray;

use crate::config::load_tray_config;
use crate::dots_cli::fetch_status;
use crate::notifier::{send_notification, should_notify};
use crate::runner::ui_window::run_ui_action;
use crate::state::AppState;
use std::sync::mpsc::{self, Sender};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};

fn spawn_poller(
    state: Arc<Mutex<AppState>>,
    refresh_rx: mpsc::Receiver<()>,
    notify_ui: Box<dyn Fn() + Send>,
) {
    thread::spawn(move || loop {
        {
            if let Ok(mut guard) = state.lock() {
                guard.syncing = true;
            }
            notify_ui();
        }

        let result = fetch_status();
        let cfg = load_tray_config();
        let now = Instant::now();

        let mut notification_to_send: Option<String> = None;
        if let Ok(mut guard) = state.lock() {
            guard.syncing = false;
            match result {
                Ok(status) => {
                    guard.last_error = None;
                    if let Some(body) =
                        should_notify(&status, &cfg.notifications, guard.last_notified_at, now)
                    {
                        guard.last_notified_at = Some(now);
                        notification_to_send = Some(body);
                    }
                    guard.status = Some(status);
                }
                Err(err) => {
                    guard.last_error = Some(err);
                }
            }
        }
        notify_ui();

        if let Some(body) = notification_to_send {
            send_notification("archdots — attention required", &body);
        }

        let wait = Duration::from_secs(cfg.check_interval_minutes.saturating_mul(60));
        let _ = refresh_rx.recv_timeout(wait);
    });
}

fn main() {
    let mut args = std::env::args().skip(1);
    if let Some(flag) = args.next() {
        if flag == "--ui-action" {
            let action = args.next().unwrap_or_else(|| "sync".to_string());
            if let Err(err) = run_ui_action(&action) {
                eprintln!("{err}");
                std::process::exit(1);
            }
            return;
        }
    }

    let state = Arc::new(Mutex::new(AppState::default()));
    let (refresh_tx, refresh_rx): (Sender<()>, mpsc::Receiver<()>) = mpsc::channel();
    let on_refresh: Arc<dyn Fn() + Send + Sync> = Arc::new(move || {
        let _ = refresh_tx.send(());
    });

    #[cfg(target_os = "linux")]
    {
        match tray::linux::start_tray_loop(Arc::clone(&state), Arc::clone(&on_refresh)) {
            Ok((controller, run_loop)) => {
                spawn_poller(
                    Arc::clone(&state),
                    refresh_rx,
                    Box::new(move || controller.notify_state_changed()),
                );
                run_loop();
            }
            Err(err) => {
                eprintln!("{err}");
                std::process::exit(1);
            }
        }
    }

    #[cfg(target_os = "windows")]
    {
        let state_for_poller = Arc::clone(&state);
        if let Err(err) = tray::windows::run_windows_tray(state, on_refresh, move |controller| {
            spawn_poller(
                state_for_poller,
                refresh_rx,
                Box::new(move || controller.notify_state_changed()),
            );
        }) {
            eprintln!("{err}");
            std::process::exit(1);
        }
    }
}
