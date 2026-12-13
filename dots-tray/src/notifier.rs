use crate::config::NotificationsConfig;
use crate::state::DotsStatus;
use notify_rust::Notification;
use std::time::{Duration, Instant};

pub fn exceeds_thresholds(status: &DotsStatus, cfg: &NotificationsConfig) -> Vec<String> {
    let mut alerts = Vec::new();
    let t = &cfg.thresholds;

    if status.packages.pending >= t.packages.pending && t.packages.pending > 0 {
        alerts.push(format!("Packages: {} pending", status.packages.pending));
    }
    if status.packages.unmanaged >= t.packages.unmanaged && t.packages.unmanaged > 0 {
        alerts.push(format!("Packages: {} unmanaged", status.packages.unmanaged));
    }
    if status.files.pending >= t.files.pending && t.files.pending > 0 {
        alerts.push(format!("Files: {} pending", status.files.pending));
    }
    if status.files.unmanaged >= t.files.unmanaged && t.files.unmanaged > 0 {
        alerts.push(format!("Files: {} unmanaged", status.files.unmanaged));
    }
    if status.health.pending >= t.health.pending && t.health.pending > 0 {
        alerts.push(format!("Health: {} pending", status.health.pending));
    }
    if status.health.unmanaged >= t.health.unmanaged && t.health.unmanaged > 0 {
        alerts.push(format!("Health: {} unmanaged", status.health.unmanaged));
    }

    alerts
}

pub fn should_notify(
    status: &DotsStatus,
    cfg: &NotificationsConfig,
    last_notified_at: Option<Instant>,
    now: Instant,
) -> Option<String> {
    if !cfg.enabled {
        return None;
    }

    let alerts = exceeds_thresholds(status, cfg);
    if alerts.is_empty() {
        return None;
    }

    let cooldown = Duration::from_secs_f64(cfg.interval_hours * 3600.0);
    if let Some(prev) = last_notified_at {
        if now.saturating_duration_since(prev) < cooldown {
            return None;
        }
    }

    Some(alerts.join("\n"))
}

pub fn send_notification(summary: &str, body: &str) {
    let _ = Notification::new()
        .summary(summary)
        .body(body)
        .appname("archdots")
        .show();
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::state::{FilesStatus, HealthStatus, PackagesStatus};

    fn sample_status() -> DotsStatus {
        DotsStatus {
            packages: PackagesStatus {
                pending: 2,
                unmanaged: 6,
                ..Default::default()
            },
            files: FilesStatus {
                pending: 0,
                unmanaged: 0,
                ..Default::default()
            },
            health: HealthStatus {
                pending: 1,
                unmanaged: 0,
                ..Default::default()
            },
        }
    }

    #[test]
    fn respects_thresholds_and_cooldown() {
        let cfg = NotificationsConfig::default();
        let status = sample_status();
        let t0 = Instant::now();

        let msg = should_notify(&status, &cfg, None, t0);
        assert!(msg.is_some());
        let text = msg.unwrap();
        assert!(text.contains("Packages: 2 pending"));
        assert!(text.contains("Packages: 6 unmanaged"));
        assert!(text.contains("Health: 1 pending"));
        assert!(!text.contains("Files:"));

        // Inside cooldown window -> suppressed
        let t1 = t0 + Duration::from_secs(3600);
        assert!(should_notify(&status, &cfg, Some(t0), t1).is_none());

        // After 6h cooldown -> notifies again
        let t2 = t0 + Duration::from_secs(6 * 3600 + 1);
        assert!(should_notify(&status, &cfg, Some(t0), t2).is_some());
    }

    #[test]
    fn disabled_notifications_never_fire() {
        let mut cfg = NotificationsConfig::default();
        cfg.enabled = false;
        assert!(should_notify(&sample_status(), &cfg, None, Instant::now()).is_none());
    }
}
