use crate::state::DotsStatus;
use std::process::Command;

pub fn resolve_dots_command() -> String {
    std::env::var("ARCHDOTS_BIN").unwrap_or_else(|_| "dots".to_string())
}

pub fn fetch_status() -> Result<DotsStatus, String> {
    let bin = resolve_dots_command();
    let output = Command::new(&bin)
        .args(["status", "--json"])
        .output()
        .map_err(|e| format!("Failed to run `{bin} status --json`: {e}"))?;

    if !output.status.success() {
        let stderr = String::from_utf8_lossy(&output.stderr);
        return Err(format!(
            "`{bin} status --json` exited with {}: {}",
            output.status,
            stderr.trim()
        ));
    }

    let stdout = String::from_utf8_lossy(&output.stdout);
    serde_json::from_str::<DotsStatus>(stdout.trim())
        .map_err(|e| format!("Invalid JSON from `{bin} status --json`: {e}"))
}
