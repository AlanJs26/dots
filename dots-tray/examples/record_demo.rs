use eframe::egui;
use std::fs;
use std::io::Write;
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};

#[derive(Clone)]
struct MockDiffFile {
    path: &'static str,
    added: u32,
    deleted: u32,
}

#[derive(Clone)]
enum MockPrompt {
    Confirm {
        message: &'static str,
        default: bool,
        highlight_yes: bool,
        highlight_no: bool,
    },
    Text {
        message: &'static str,
        typed: String,
        is_password: bool,
        highlight_send: bool,
    },
}

struct DemoRecorderApp {
    output_path: PathBuf,
    warmup_frames: usize,
    frame_idx: usize,
    total_frames: usize,
    awaiting_screenshot: bool,
    locked_size: Option<(usize, usize)>,
    ffmpeg: Option<Child>,
    status_text: String,
    progress_fraction: Option<f32>,
    diff_stat: Option<(Vec<MockDiffFile>, &'static str)>,
    prompt: Option<MockPrompt>,
    show_logs: bool,
    logs: Vec<&'static str>,
    finished: bool,
    needs_review: bool,
}

impl DemoRecorderApp {
    fn new(output_path: PathBuf) -> Self {
        Self {
            output_path,
            warmup_frames: 4,
            frame_idx: 0,
            total_frames: 735, // ~24.5s @ 30fps
            awaiting_screenshot: false,
            locked_size: None,
            ffmpeg: None,
            status_text: "Starting sync...".to_string(),
            progress_fraction: None,
            diff_stat: None,
            prompt: None,
            show_logs: false,
            logs: Vec::new(),
            finished: false,
            needs_review: false,
        }
    }

    fn apply_timeline(&mut self, f: usize) {
        self.prompt = None;
        self.finished = false;
        self.needs_review = false;
        self.show_logs = false;

        match f {
            // 0..30 (1.0s): initial dotfiles sync
            0..=29 => {
                self.status_text = "Syncing dotfiles...".to_string();
                self.progress_fraction = None;
                self.diff_stat = None;
                self.logs = vec!["[files] Re-adding chezmoi files..."];
            }
            // 30..64 (1.1s): file 1
            30..=64 => {
                self.status_text = "Adding ~/.zshrc".to_string();
                self.progress_fraction = Some(1.0 / 3.0);
                self.logs = vec![
                    "[files] Re-adding chezmoi files...",
                    "adding ~/.zshrc",
                ];
            }
            // 65..99 (1.1s): file 2
            65..=99 => {
                self.status_text = "Adding ~/.config/hypr/hyprland.conf".to_string();
                self.progress_fraction = Some(2.0 / 3.0);
                self.logs = vec![
                    "[files] Re-adding chezmoi files...",
                    "adding ~/.zshrc",
                    "adding ~/.config/hypr/hyprland.conf",
                ];
            }
            // 100..134 (1.1s): file 3
            100..=134 => {
                self.status_text = "Adding ~/.config/archdots/config.yaml".to_string();
                self.progress_fraction = Some(1.0);
                self.logs = vec![
                    "[files] Re-adding chezmoi files...",
                    "adding ~/.zshrc",
                    "adding ~/.config/hypr/hyprland.conf",
                    "adding ~/.config/archdots/config.yaml",
                    "Staging git files...",
                ];
            }
            // 135..224 (3.0s): staged diff + Push changes?
            135..=224 => {
                self.status_text = "Staging git files...".to_string();
                self.progress_fraction = None;
                self.diff_stat = Some((
                    vec![
                        MockDiffFile {
                            path: "dot_zshrc",
                            added: 4,
                            deleted: 1,
                        },
                        MockDiffFile {
                            path: "dot_config/hypr/hyprland.conf",
                            added: 12,
                            deleted: 3,
                        },
                        MockDiffFile {
                            path: "archdots/config.yaml",
                            added: 8,
                            deleted: 0,
                        },
                    ],
                    "3 files changed, 24 insertions(+), 4 deletions(-)",
                ));
                self.prompt = Some(MockPrompt::Confirm {
                    message: "Push changes?",
                    default: true,
                    highlight_yes: f >= 205,
                    highlight_no: false,
                });
            }
            // 225..279 (1.8s): Use default commit message? -> No
            225..=279 => {
                self.status_text = "Preparing commit...".to_string();
                self.progress_fraction = None;
                self.prompt = Some(MockPrompt::Confirm {
                    message: "Use default commit message (13-12-26 10:00:00)?",
                    default: true,
                    highlight_yes: false,
                    highlight_no: f >= 260,
                });
            }
            // 280..379 (3.3s): natural typing of commit message (~12 chars/sec)
            280..=379 => {
                self.status_text = "Waiting for commit message...".to_string();
                let full = "feat: enable hyprland + dots-tray";
                let elapsed = f.saturating_sub(288);
                let count = (elapsed / 2).min(full.len());
                self.prompt = Some(MockPrompt::Text {
                    message: "Enter new commit message:",
                    typed: full[..count].to_string(),
                    is_password: false,
                    highlight_send: f >= 365,
                });
            }
            // 380..434 (1.8s): Install 2 pending package(s)?
            380..=434 => {
                self.diff_stat = None;
                self.status_text = "Syncing packages...".to_string();
                self.progress_fraction = None;
                self.prompt = Some(MockPrompt::Confirm {
                    message: "Install 2 pending package(s)?",
                    default: true,
                    highlight_yes: f >= 415,
                    highlight_no: false,
                });
            }
            // 435..529 (3.1s): sudo password prompt + typing
            435..=529 => {
                self.status_text = "Installing 2 package(s) via pacman...".to_string();
                self.progress_fraction = Some(0.5);
                let elapsed = f.saturating_sub(450);
                let dots_count = (elapsed / 6).min(8);
                self.prompt = Some(MockPrompt::Text {
                    message: "[sudo] password for alan:",
                    typed: "secretpw"[..dots_count].to_string(),
                    is_password: true,
                    highlight_send: f >= 512,
                });
                self.logs = vec![
                    ":: Synchronizing package databases...",
                    "resolving dependencies...",
                ];
            }
            // 530..599 (2.3s): Show logs open while installing packages
            530..=599 => {
                self.status_text = "Installing 2 package(s) via pacman...".to_string();
                self.progress_fraction = Some(1.0);
                self.show_logs = true;
                self.logs = vec![
                    ":: Synchronizing package databases...",
                    "resolving dependencies...",
                    "installing ripgrep (14.1.1-1)...",
                    "installing fd (10.2.0-1)...",
                ];
            }
            // 600..644 (1.5s): health script setup
            600..=644 => {
                self.status_text = "Configuring health script: dots-tray-setup...".to_string();
                self.progress_fraction = Some(1.0);
                self.show_logs = true;
                self.logs = vec![
                    "installing ripgrep (14.1.1-1)... done",
                    "installing fd (10.2.0-1)... done",
                    ":: Configuring dots-tray-setup",
                    "Created symlink ~/.config/systemd/user/default.target.wants/dots-tray.service",
                ];
            }
            // 645..735 (3.0s): finished + Open Review in Terminal
            _ => {
                self.status_text = "Finished — unmanaged packages available for review".to_string();
                self.progress_fraction = Some(1.0);
                self.finished = true;
                self.needs_review = true;
            }
        }
    }

    fn ensure_ffmpeg(&mut self, width: usize, height: usize) {
        if self.ffmpeg.is_some() {
            return;
        }
        if let Some(parent) = self.output_path.parent() {
            let _ = fs::create_dir_all(parent);
        }
        self.locked_size = Some((width, height));
        let size = format!("{width}x{height}");
        let child = Command::new("ffmpeg")
            .args([
                "-y",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "rgba",
                "-s",
                &size,
                "-r",
                "30",
                "-i",
                "-",
                "-vf",
                "pad=ceil(iw/2)*2:ceil(ih/2)*2",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
            ])
            .arg(&self.output_path)
            .stdin(Stdio::piped())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .spawn()
            .expect("failed to spawn ffmpeg");
        self.ffmpeg = Some(child);
    }

    fn finish_recording(&mut self, ctx: &egui::Context) {
        if let Some(mut child) = self.ffmpeg.take() {
            drop(child.stdin.take());
            let _ = child.wait();
        }
        ctx.send_viewport_cmd(egui::ViewportCommand::Close);
    }
}

impl eframe::App for DemoRecorderApp {
    fn update(&mut self, ctx: &egui::Context, _frame: &mut eframe::Frame) {
        let screenshots: Vec<egui::ColorImage> = ctx.input(|i| {
            i.events
                .iter()
                .filter_map(|ev| match ev {
                    egui::Event::Screenshot { image, .. } => Some((**image).clone()),
                    _ => None,
                })
                .collect()
        });

        if let Some(img) = screenshots.into_iter().next() {
            if self.awaiting_screenshot {
                self.awaiting_screenshot = false;
                if self.warmup_frames > 0 {
                    self.warmup_frames -= 1;
                } else {
                    let (w, h) = (img.size[0], img.size[1]);
                    self.ensure_ffmpeg(w, h);
                    if self.locked_size == Some((w, h)) && img.pixels.len() == w * h {
                        if let Some(ref mut child) = self.ffmpeg {
                            if let Some(ref mut stdin) = child.stdin {
                                let bytes: Vec<u8> = img
                                    .pixels
                                    .iter()
                                    .flat_map(|c| [c.r(), c.g(), c.b(), c.a()])
                                    .collect();
                                let _ = stdin.write_all(&bytes);
                            }
                        }
                    }
                    self.frame_idx += 1;
                    if self.frame_idx >= self.total_frames {
                        self.finish_recording(ctx);
                        return;
                    }
                }
            }
        }

        self.apply_timeline(self.frame_idx);

        egui::TopBottomPanel::bottom("controls").show(ctx, |ui| {
            ui.add_space(4.0);
            if let Some(ref prompt) = self.prompt {
                egui::Frame::group(ui.style()).show(ui, |ui| {
                    ui.set_width(ui.available_width());
                    match prompt {
                        MockPrompt::Confirm {
                            message,
                            default,
                            highlight_yes,
                            highlight_no,
                        } => {
                            ui.label(egui::RichText::new(*message).strong());
                            ui.horizontal(|ui| {
                                let yes_txt = if *default { "Yes (default)" } else { "Yes" };
                                let no_txt = if !*default { "No (default)" } else { "No" };
                                let mut yes_btn = egui::Button::new(yes_txt);
                                if *highlight_yes {
                                    yes_btn = yes_btn.fill(egui::Color32::from_rgb(37, 99, 235));
                                }
                                let mut no_btn = egui::Button::new(no_txt);
                                if *highlight_no {
                                    no_btn = no_btn.fill(egui::Color32::from_rgb(37, 99, 235));
                                }
                                let _ = ui.add(yes_btn);
                                let _ = ui.add(no_btn);
                            });
                        }
                        MockPrompt::Text {
                            message,
                            typed,
                            is_password,
                            highlight_send,
                        } => {
                            ui.label(egui::RichText::new(*message).strong());
                            ui.horizontal(|ui| {
                                let mut buf = typed.clone();
                                let mut pw = *is_password;
                                ui.add(
                                    egui::TextEdit::singleline(&mut buf)
                                        .password(pw)
                                        .desired_width((ui.available_width() - 140.0).max(160.0)),
                                );
                                let mut send_btn = egui::Button::new("Send");
                                if *highlight_send {
                                    send_btn = send_btn.fill(egui::Color32::from_rgb(37, 99, 235));
                                }
                                let _ = ui.add(send_btn);
                                ui.checkbox(&mut pw, "Password");
                            });
                        }
                    }
                });
                ui.add_space(4.0);
            }

            if self.finished && self.needs_review {
                egui::Frame::group(ui.style()).show(ui, |ui| {
                    ui.set_width(ui.available_width());
                    ui.horizontal(|ui| {
                        ui.label(egui::RichText::new("Unmanaged packages detected.").strong());
                        let _ = ui.button("Open Review in Terminal");
                    });
                });
                ui.add_space(4.0);
            }

            ui.horizontal(|ui| {
                let _ = ui.button(if self.show_logs { "Hide logs" } else { "Show logs" });
                if self.finished {
                    let _ = ui.button("Close");
                }
            });
            ui.add_space(4.0);
        });

        egui::CentralPanel::default().show(ctx, |ui| {
            ui.heading("archdots — Sync");
            ui.add_space(4.0);
            ui.label(&self.status_text);
            ui.add_space(6.0);

            match self.progress_fraction {
                Some(frac) => {
                    ui.add(egui::ProgressBar::new(frac).show_percentage());
                }
                None => {
                    let animated = ((self.frame_idx as f32 / 30.0) * 0.6).fract();
                    ui.add(egui::ProgressBar::new(animated).animate(true).text("Working..."));
                }
            }

            ui.add_space(8.0);
            egui::ScrollArea::vertical()
                .auto_shrink([false, false])
                .show(ui, |ui| {
                    if let Some((ref files, summary)) = self.diff_stat {
                        egui::Frame::group(ui.style()).show(ui, |ui| {
                            ui.set_width(ui.available_width());
                            ui.label(egui::RichText::new("Staged dotfile changes").strong());
                            ui.add_space(2.0);
                            for file in files {
                                ui.horizontal(|ui| {
                                    ui.monospace(file.path);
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
                            ui.add_space(2.0);
                            ui.small(summary);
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

        if !self.awaiting_screenshot {
            ctx.send_viewport_cmd(egui::ViewportCommand::Screenshot(Default::default()));
            self.awaiting_screenshot = true;
        }
        ctx.request_repaint();
    }
}

fn main() {
    let mut output = PathBuf::from("tray-sync-demo.mp4");
    let mut args = std::env::args().skip(1);
    while let Some(arg) = args.next() {
        if arg == "--output" {
            if let Some(p) = args.next() {
                output = PathBuf::from(p);
            }
        }
    }

    let options = eframe::NativeOptions {
        viewport: egui::ViewportBuilder::default()
            .with_app_id("dots-tray-popup")
            .with_resizable(false)
            .with_inner_size([580.0, 460.0]),
        ..Default::default()
    };

    eframe::run_native(
        "archdots — Sync Demo",
        options,
        Box::new(move |_cc| Ok(Box::new(DemoRecorderApp::new(output)))),
    )
    .expect("failed to run demo recorder");
}
