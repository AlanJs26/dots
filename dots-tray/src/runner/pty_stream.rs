use crate::dots_cli::resolve_dots_command;
use portable_pty::{native_pty_system, Child, CommandBuilder, PtySize};
use serde::Deserialize;
use std::io::{Read, Write};
use std::sync::mpsc::{self, Receiver};
use std::thread;

pub const STREAM_PREFIX: &str = "@@DOTS_EVENT@@ ";

#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
pub struct DiffStatFile {
    pub path: String,
    #[serde(default)]
    pub added: u32,
    #[serde(default)]
    pub deleted: u32,
}

#[derive(Debug, Clone, PartialEq)]
pub enum StreamEvent {
    Phase {
        phase: String,
        message: String,
    },
    Progress {
        current: Option<u32>,
        total: Option<u32>,
        message: String,
    },
    DiffStat {
        files: Vec<DiffStatFile>,
        summary: String,
    },
    PromptConfirm {
        message: String,
        default: bool,
    },
    PromptText {
        message: String,
        default: String,
    },
    InputRequested {
        prompt: String,
        is_password: bool,
    },
    NeedsReview {
        count: u32,
        message: String,
    },
    Done {
        success: bool,
        needs_review: bool,
    },
    LogLine(String),
    Exited(i32),
}

#[derive(Debug, Deserialize)]
struct RawJsonEvent {
    #[serde(rename = "type")]
    kind: String,
    #[serde(default)]
    phase: String,
    #[serde(default)]
    message: String,
    #[serde(default)]
    current: Option<u32>,
    #[serde(default)]
    total: Option<u32>,
    #[serde(default)]
    count: u32,
    #[serde(default)]
    success: bool,
    #[serde(default)]
    needs_review: bool,
    #[serde(default)]
    files: Vec<DiffStatFile>,
    #[serde(default)]
    summary: String,
    #[serde(default)]
    default: serde_json::Value,
}

pub fn strip_ansi_escape_codes(input: &str) -> String {
    let mut out = String::with_capacity(input.len());
    let mut chars = input.chars().peekable();
    while let Some(c) = chars.next() {
        if c == '\x1b' {
            match chars.peek().copied() {
                // CSI: ESC [ ... <final byte 0x40..=0x7E>
                Some('[') => {
                    chars.next();
                    while let Some(ch) = chars.next() {
                        if ('@'..='~').contains(&ch) {
                            break;
                        }
                    }
                    continue;
                }
                // OSC: ESC ] ... (BEL \x07 or ST ESC \)
                // DCS: ESC P ... ST (ESC \)
                Some(']') | Some('P') => {
                    chars.next();
                    while let Some(ch) = chars.next() {
                        if ch == '\x07' {
                            break;
                        }
                        if ch == '\x1b' && chars.peek() == Some(&'\\') {
                            chars.next();
                            break;
                        }
                    }
                    continue;
                }
                _ => {
                    chars.next();
                    continue;
                }
            }
        }
        if c != '\r' {
            out.push(c);
        }
    }
    out
}

pub fn detect_input_prompt(raw_partial: &str) -> Option<(String, bool)> {
    let clean = strip_ansi_escape_codes(raw_partial);
    let trimmed = clean.trim();
    if trimmed.is_empty() || trimmed.contains(STREAM_PREFIX) {
        return None;
    }

    let lower = trimmed.to_lowercase();
    let is_password = lower.contains("password")
        || lower.contains("passphrase")
        || lower.contains("senha");

    let looks_like_prompt = is_password
        || trimmed.ends_with(':')
        || trimmed.ends_with('?')
        || lower.contains("[y/n]")
        || lower.contains("(y/n)")
        || lower.contains("[s/n]")
        || lower.contains("enter to continue")
        || lower.contains("return to continue");

    if looks_like_prompt {
        Some((trimmed.to_string(), is_password))
    } else {
        None
    }
}

pub fn parse_stream_line(raw_line: &str) -> StreamEvent {
    let clean = strip_ansi_escape_codes(raw_line);
    if let Some(pos) = clean.find(STREAM_PREFIX) {
        let json_part = clean[pos + STREAM_PREFIX.len()..].trim();
        if let Ok(ev) = serde_json::from_str::<RawJsonEvent>(json_part) {
            return match ev.kind.as_str() {
                "phase" => StreamEvent::Phase {
                    phase: ev.phase,
                    message: ev.message,
                },
                "progress" => StreamEvent::Progress {
                    current: ev.current,
                    total: ev.total,
                    message: ev.message,
                },
                "diff_stat" => StreamEvent::DiffStat {
                    files: ev.files,
                    summary: ev.summary,
                },
                "prompt_confirm" => StreamEvent::PromptConfirm {
                    message: ev.message,
                    default: ev.default.as_bool().unwrap_or(true),
                },
                "prompt_text" => StreamEvent::PromptText {
                    message: ev.message,
                    default: ev.default.as_str().unwrap_or("").to_string(),
                },
                "needs_review" => StreamEvent::NeedsReview {
                    count: ev.count,
                    message: ev.message,
                },
                "done" => StreamEvent::Done {
                    success: ev.success,
                    needs_review: ev.needs_review,
                },
                _ => StreamEvent::LogLine(clean),
            };
        }
    }
    StreamEvent::LogLine(clean)
}

pub struct PtySession {
    pub events: Receiver<StreamEvent>,
    pub writer: Box<dyn Write + Send>,
    pub child: Box<dyn Child + Send + Sync>,
}

pub fn spawn_pty_command(args: &[&str]) -> Result<PtySession, String> {
    let pty_system = native_pty_system();
    let pair = pty_system
        .openpty(PtySize {
            rows: 24,
            cols: 120,
            pixel_width: 0,
            pixel_height: 0,
        })
        .map_err(|e| format!("Failed to open PTY: {e}"))?;

    let bin = resolve_dots_command();
    let mut cmd = CommandBuilder::new(bin);
    cmd.env("GIT_PAGER", "cat");
    cmd.env("PAGER", "cat");
    cmd.env("TERM", "xterm-256color");
    for arg in args {
        cmd.arg(arg);
    }

    let child = pair
        .slave
        .spawn_command(cmd)
        .map_err(|e| format!("Failed to spawn command in PTY: {e}"))?;
    drop(pair.slave);

    let mut reader = pair
        .master
        .try_clone_reader()
        .map_err(|e| format!("Failed to clone PTY reader: {e}"))?;
    let writer = pair
        .master
        .take_writer()
        .map_err(|e| format!("Failed to acquire PTY writer: {e}"))?;

    let (tx, rx) = mpsc::channel();
    thread::spawn(move || {
        let _master = pair.master;
        let mut buf = [0u8; 4096];
        let mut pending = String::new();
        let mut last_prompt_emitted = String::new();

        loop {
            match reader.read(&mut buf) {
                Ok(0) => break,
                Ok(n) => {
                    let chunk = String::from_utf8_lossy(&buf[..n]);
                    pending.push_str(&chunk);

                    while let Some(nl_idx) = pending.find('\n') {
                        let line = pending[..nl_idx].to_string();
                        pending.drain(..=nl_idx);
                        last_prompt_emitted.clear();

                        let ev = parse_stream_line(&line);
                        if tx.send(ev).is_err() {
                            return;
                        }
                    }

                    if let Some((prompt, is_password)) = detect_input_prompt(&pending) {
                        if prompt != last_prompt_emitted {
                            last_prompt_emitted = prompt.clone();
                            let _ = tx.send(StreamEvent::InputRequested {
                                prompt,
                                is_password,
                            });
                        }
                    }
                }
                Err(_) => break,
            }
        }

        if !pending.trim().is_empty() {
            let _ = tx.send(parse_stream_line(&pending));
        }
        let _ = tx.send(StreamEvent::Exited(0));
    });

    Ok(PtySession {
        events: rx,
        writer,
        child,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_phase_progress_diff_prompt_and_done_events() {
        assert_eq!(
            parse_stream_line("@@DOTS_EVENT@@ {\"type\":\"phase\",\"phase\":\"files\",\"message\":\"Syncing...\"}"),
            StreamEvent::Phase {
                phase: "files".to_string(),
                message: "Syncing...".to_string(),
            }
        );

        assert_eq!(
            parse_stream_line("noise@@DOTS_EVENT@@ {\"type\":\"progress\",\"current\":2,\"total\":5,\"message\":\"Adding ~/.zshrc\"}"),
            StreamEvent::Progress {
                current: Some(2),
                total: Some(5),
                message: "Adding ~/.zshrc".to_string(),
            }
        );

        assert_eq!(
            parse_stream_line("@@DOTS_EVENT@@ {\"type\":\"diff_stat\",\"files\":[{\"path\":\"config.yaml\",\"added\":4,\"deleted\":1}],\"summary\":\"1 file changed\"}"),
            StreamEvent::DiffStat {
                files: vec![DiffStatFile {
                    path: "config.yaml".to_string(),
                    added: 4,
                    deleted: 1,
                }],
                summary: "1 file changed".to_string(),
            }
        );

        assert_eq!(
            parse_stream_line("@@DOTS_EVENT@@ {\"type\":\"prompt_confirm\",\"message\":\"Push changes?\",\"default\":true}"),
            StreamEvent::PromptConfirm {
                message: "Push changes?".to_string(),
                default: true,
            }
        );
    }

    #[test]
    fn strips_csi_and_osc_sequences() {
        let ev = parse_stream_line("\x1b]11;?\x1b\\\x1b[32mAlready Synced\x1b[0m");
        assert_eq!(ev, StreamEvent::LogLine("Already Synced".to_string()));
    }

    #[test]
    fn detects_sudo_and_confirm_prompts_without_newline() {
        assert_eq!(
            detect_input_prompt("[sudo] password for alan: "),
            Some(("[sudo] password for alan:".to_string(), true))
        );
        assert_eq!(
            detect_input_prompt("Proceed? [Y/n]:"),
            Some(("Proceed? [Y/n]:".to_string(), false))
        );
        assert_eq!(detect_input_prompt("Adding ~/.zshrc"), None);
    }
}
