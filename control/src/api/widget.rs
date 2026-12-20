//! api/widget.rs - GET /api/widget: a small read-only summary for dashboards (gethomepage.dev's
//! `customapi` widget).
//!
//! Reachable with the widget token (auth.rs) as well as a WebUI session, so the payload must stay
//! harmless: counts, line names and states only. Never add phone numbers, message text, IMSI /
//! ICCID or status detail. It reads the poller's last status instead of computing one, so a
//! dashboard polling it neither drives the health state machine nor adds AMI/DNS traffic.
use axum::extract::State;
use serde_json::json;

use super::{ApiResult, AppState, ok};
use crate::hub::blocking;
use crate::status::State as LineState;
use crate::{config, store};

pub async fn summary(State(hub): State<AppState>) -> ApiResult {
    let (instances, counts) =
        blocking(|| (config::list_instances(), store::counts_today())).await;
    let counts = counts?;
    let (mut online, mut sms, mut missed) = (0, 0, 0);
    let mut lines = Vec::new();
    for inst in &instances {
        let state = hub.last_state(&inst.id);
        let c = counts.get(&inst.id).copied().unwrap_or_default();
        online += usize::from(state == Some(LineState::Ok));
        sms += c.sms;
        missed += c.missed;
        lines.push(json!({
            "name": inst.name.clone().filter(|n| !n.trim().is_empty())
                .unwrap_or_else(|| "Line".into()),
            // null until the poller's first pass after a manager start.
            "state": state,
            "label": state.map_or("Unknown", LineState::label),
            "sms_today": c.sms,
            "missed_today": c.missed,
        }));
    }
    let total = lines.len();
    ok(json!({
        "summary": format!("{online}/{total} online"),
        "online": online,
        "total": total,
        "sms_today": sms,
        "missed_today": missed,
        "lines": lines,
    }))
}
