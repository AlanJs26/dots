use crate::config::load_tray_config;
use crate::runner::pty_stream::{spawn_pty_command, DiffStatFile, PtySession, StreamEvent};
use crate::runner::terminal::run_in_external_terminal;
use eframe::egui;
use std::io::Write;

enum ActivePrompt {
    Confirm { message: String, default: bool },
    Text { message: String },
    RawInput { prompt: String },
}

struct ActionWindowApp {
    title: String,
    session: Option<PtySession>,
    status_text: String,
    progress_fraction: Option<f32>,
    finished: bool,
    success: bool,
    needs_review: bool,
    show_logs: bool,
    hide_input: bool,
    logs: Vec<String>,
    diff_stat: Option<(Vec<DiffStatFile>, String)>,
    active_prompt: Option<ActivePrompt>,
    input_buffer: String,
    focus_input_next_frame: bool,
    spawn_error: Option<String>,
}

impl ActionWindowApp {
    fn new(action: &str) -> Self {
        let (title, cmd_args): (String, Vec<&str>) = match action {
            "health" => (
                "archdots — Health Configure".to_string(),
                vec!["health", "_sync", "--json-stream"],
            ),
            _ => (
                "archdots — Sync".to_string(),
                vec!["sync", "--json-stream"],
            ),
        };

        match spawn_pty_command(&cmd_args) {
            Ok(session) => Self {
                title,
                session: Some(session),
                status_text: "Starting...".to_string(),
                progress_fraction: None,
                finished: false,
                success: true,
                needs_review: false,
                show_logs: false,
                hide_input: false,
                logs: Vec::new(),
                diff_stat: None,
                active_prompt: None,
                input_buffer: String::new(),
                focus_input_next_frame: false,
                spawn_error: None,
            },
            Err(err) => Self {
                title,
                session: None,
                status_text: "Failed to start command".to_string(),
                progress_fraction: Some(1.0),
                finished: true,
                success: false,
                needs_review: false,
                show_logs: true,
                hide_input: false,
                logs: vec![err.clone()],
                diff_stat: None,
                active_prompt: None,
                input_buffer: String::new(),
                focus_input_next_frame: false,
                spawn_error: Some(err),
            },
        }
    }

    fn write_pty(&mut self, line: &str, echo_to_logs: bool) {
        if let Some(ref mut session) = self.session {
            let payload = format!("{line}\n");
            let _ = session.writer.write_all(payload.as_bytes());
            let _ = session.writer.flush();
            if echo_to_logs && !line.is_empty() {
                self.logs.push(format!("> {line}"));
            }
        }
    }

    fn poll_events(&mut self) {
        let mut exited = false;
        if let Some(ref mut session) = self.session {
            while let Ok(ev) = session.events.try_recv() {
                match ev {
                    StreamEvent::Phase { message, .. } => {
                        self.status_text = message;
                        self.progress_fraction = None;
                    }
                    StreamEvent::Progress {
                        current,
                        total,
                        message,
                    } => {
                        self.status_text = message;
                        self.progress_fraction = match (current, total) {
                            (Some(c), Some(t)) if t > 0 => {
                                Some((c as f32 / t as f32).clamp(0.0, 1.0))
                            }
                            _ => None,
                        };
                    }
                    StreamEvent::DiffStat { files, summary } => {
                        self.diff_stat = Some((files, summary));
                    }
                    StreamEvent::PromptConfirm { message, default } => {
                        self.active_prompt = Some(ActivePrompt::Confirm { message, default });
                        self.hide_input = false;
                    }
                    StreamEvent::PromptText { message, default } => {
                        self.input_buffer = default;
                        self.active_prompt = Some(ActivePrompt::Text { message });
                        self.hide_input = false;
                        self.focus_input_next_frame = true;
                    }
                    StreamEvent::InputRequested {
                        prompt,
                        is_password,
                    } => {
                        if !matches!(
                            self.active_prompt,
                            Some(ActivePrompt::Confirm { .. } | ActivePrompt::Text { .. })
                        ) {
                            self.active_prompt = Some(ActivePrompt::RawInput { prompt });
                            self.hide_input = is_password;
                            self.focus_input_next_frame = true;
                        }
                    }
                    StreamEvent::NeedsReview { message, .. } => {
                        self.needs_review = true;
                        self.logs.push(format!("[info] {message}"));
                    }
                    StreamEvent::Done {
                        success,
                        needs_review,
                    } => {
                        self.success = self.success && success;
                        if needs_review {
                            self.needs_review = true;
                        }
                    }
                    StreamEvent::LogLine(line) => {
                        if !line.trim().is_empty() {
                            self.logs.push(line);
                            if self.logs.len() > 2000 {
                                self.logs.remove(0);
                            }
                        }
                    }
                    StreamEvent::Exited(_) => {
                        exited = true;
                    }
                }
            }
        }

        if exited && !self.finished {
            if let Some(ref mut session) = self.session {
                if let Ok(status) = session.child.wait() {
                    if !status.success() {
                        self.success = false;
                    }
                }
            }
            self.finished = true;
            self.active_prompt = None;
            self.progress_fraction = Some(1.0);
            self.status_text = if self.success {
                if self.needs_review {
                    "Finished — unmanaged packages available for review".to_string()
                } else {
                    "Finished successfully".to_string()
                }
            } else {
                "Finished with errors".to_string()
            };
        }
    }
}

impl eframe::App for ActionWindowApp {
    fn update(&mut self, ctx: &egui::Context, _frame: &mut eframe::Frame) {
        self.poll_events();
        if !self.finished {
            ctx.request_repaint_after(std::time::Duration::from_millis(80));
        }

        egui::TopBottomPanel::bottom("controls").show(ctx, |ui| {
            ui.add_space(4.0);

            let mut prompt_action: Option<String> = None;
            if let Some(ref prompt) = self.active_prompt {
                egui::Frame::group(ui.style()).show(ui, |ui| {
                    ui.set_width(ui.available_width());
                    match prompt {
                        ActivePrompt::Confirm { message, default } => {
                            ui.label(egui::RichText::new(message).strong());
                            ui.horizontal(|ui| {
                                let yes_label = if *default { "Yes (default)" } else { "Yes" };
                                let no_label = if !*default { "No (default)" } else { "No" };
                                if ui.button(yes_label).clicked() {
                                    prompt_action = Some("y".to_string());
                                }
                                if ui.button(no_label).clicked() {
                                    prompt_action = Some("n".to_string());
                                }
                            });
                        }
                        ActivePrompt::Text { message }
                        | ActivePrompt::RawInput { prompt: message } => {
                            ui.label(egui::RichText::new(message).strong());
                            ui.horizontal(|ui| {
                                let resp = ui.add(
                                    egui::TextEdit::singleline(&mut self.input_buffer)
                                        .password(self.hide_input)
                                        .hint_text("Type response and press Enter")
                                        .desired_width((ui.available_width() - 140.0).max(160.0)),
                                );
                                if self.focus_input_next_frame {
                                    resp.request_focus();
                                    self.focus_input_next_frame = false;
                                }
                                let enter_pressed = resp.lost_focus()
                                    && ui.input(|i| i.key_pressed(egui::Key::Enter));
                                if enter_pressed || ui.button("Send").clicked() {
                                    let val = std::mem::take(&mut self.input_buffer);
                                    prompt_action = Some(val);
                                }
                                ui.checkbox(&mut self.hide_input, "Password");
                            });
                        }
                    }
                });
                ui.add_space(4.0);
            }
            if let Some(val) = prompt_action {
                let echo = !self.hide_input;
                self.write_pty(&val, echo);
                self.active_prompt = None;
                self.hide_input = false;
            }

            if self.finished && self.needs_review {
                egui::Frame::group(ui.style()).show(ui, |ui| {
                    ui.set_width(ui.available_width());
                    ui.horizontal(|ui| {
                        ui.label(
                            egui::RichText::new("Unmanaged packages detected.").strong(),
                        );
                        if ui.button("Open Review in Terminal").clicked() {
                            let cfg = load_tray_config();
                            let _ = run_in_external_terminal(&["pkg", "review"], &cfg);
                            ctx.send_viewport_cmd(egui::ViewportCommand::Close);
                        }
                    });
                });
                ui.add_space(4.0);
            }

            if !self.finished && self.show_logs && self.active_prompt.is_none() {
                ui.horizontal(|ui| {
                    let resp = ui.add(
                        egui::TextEdit::singleline(&mut self.input_buffer)
                            .password(self.hide_input)
                            .hint_text("Input / password (Enter to send)")
                            .desired_width((ui.available_width() - 140.0).max(160.0)),
                    );
                    if resp.lost_focus() && ui.input(|i| i.key_pressed(egui::Key::Enter)) {
                        let val = std::mem::take(&mut self.input_buffer);
                        let echo = !self.hide_input;
                        self.write_pty(&val, echo);
                    }
                    if ui.button("Send").clicked() {
                        let val = std::mem::take(&mut self.input_buffer);
                        let echo = !self.hide_input;
                        self.write_pty(&val, echo);
                    }
                    ui.checkbox(&mut self.hide_input, "Password");
                });
                ui.add_space(4.0);
            }

            ui.horizontal(|ui| {
                let toggle_label = if self.show_logs {
                    "Hide logs"
                } else {
                    "Show logs"
                };
                if ui.button(toggle_label).clicked() {
                    self.show_logs = !self.show_logs;
                }

                if self.finished {
                    if ui.button("Close").clicked() {
                        ctx.send_viewport_cmd(egui::ViewportCommand::Close);
                    }
                }
            });
            ui.add_space(4.0);
        });

        egui::CentralPanel::default().show(ctx, |ui| {
            ui.heading(&self.title);
            ui.add_space(4.0);
            ui.label(&self.status_text);
            ui.add_space(6.0);

            match self.progress_fraction {
                Some(frac) => {
                    ui.add(egui::ProgressBar::new(frac).show_percentage());
                }
                None => {
                    let t = ui.input(|i| i.time) as f32;
                    let animated = (t * 0.6).fract();
                    ui.add(egui::ProgressBar::new(animated).animate(true).text("Working..."));
                }
            }

            if let Some(ref err) = self.spawn_error {
                ui.add_space(6.0);
                ui.colored_label(egui::Color32::RED, err);
            }

            ui.add_space(8.0);
            egui::ScrollArea::vertical()
                .auto_shrink([false, false])
                .show(ui, |ui| {
                    if let Some((ref files, ref summary)) = self.diff_stat {
                        egui::Frame::group(ui.style()).show(ui, |ui| {
                            ui.set_width(ui.available_width());
                            ui.label(egui::RichText::new("Staged dotfile changes").strong());
                            ui.add_space(2.0);
                            for file in files {
                                ui.horizontal(|ui| {
                                    ui.monospace(&file.path);
                                    if file.added > 0 {
                                        ui.colored_label(
                                            egui::Color32::from_rgb(74, 222, 128),
                                            format!("+{}", file.added),
                                        );
                                    }
                                    if file.deleted > 0 {
                                        ui.colored_label(
                                            egui::Color32::from_rgb(248, 113, 113),
                                            format!("-{}", file.deleted),
                                        );
                                    }
                                });
                            }
                            if !summary.is_empty() {
                                ui.add_space(2.0);
                                ui.small(summary);
                            }
                        });
                        ui.add_space(6.0);
                    }

                    if self.show_logs {
                        let joined = self.logs.join("\n");
                        ui.add(
                            egui::TextEdit::multiline(&mut joined.as_str())
                                .font(egui::TextStyle::Monospace)
                                .desired_width(f32::INFINITY),
                        );
                    }
                });
        });
    }
}

pub fn run_ui_action(action: &str) -> Result<(), String> {
    let options = eframe::NativeOptions {
        viewport: egui::ViewportBuilder::default()
            .with_app_id("dots-tray-popup")
            .with_window_level(egui::WindowLevel::AlwaysOnTop)
            .with_resizable(false)
            .with_inner_size([580.0, 460.0]),
        ..Default::default()
    };
    let action_owned = action.to_string();
    eframe::run_native(
        "archdots",
        options,
        Box::new(move |_cc| Ok(Box::new(ActionWindowApp::new(&action_owned)))),
    )
    .map_err(|e| format!("Failed to open UI window: {e}"))
}
