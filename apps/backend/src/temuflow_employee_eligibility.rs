//! Stage-internal JV intake eligibility; no identity/session minting.
use std::{fs::File, io::Read, os::unix::fs::MetadataExt, path::Path};

use axum::{
    extract::State,
    http::{header, HeaderMap, StatusCode},
    response::{IntoResponse, Response},
    Json,
};
use serde::{Deserialize, Serialize};
use subtle::ConstantTimeEq;
use uuid::Uuid;

use crate::AppState;

const TOKEN_HEADER: &str = "x-warehub-temuflow-eligibility-token";

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct EligibilityRequest {
    user_id: String,
}

#[derive(Serialize)]
struct EligibilityReply {
    eligible: bool,
}

fn no_store(response: impl IntoResponse) -> Response {
    (
        [(header::CACHE_CONTROL, "no-store")],
        response.into_response(),
    )
        .into_response()
}

fn permitted(headers: &HeaderMap, configured: &str) -> bool {
    let bytes = configured.as_bytes();
    if !(32..=128).contains(&bytes.len())
        || !bytes
            .iter()
            .all(|b| b.is_ascii_alphanumeric() || matches!(*b, b'-' | b'_'))
    {
        return false;
    }
    let token_values = headers.get_all(TOKEN_HEADER);
    let mut values = token_values.iter();
    match (values.next(), values.next()) {
        (Some(value), None) => bool::from(bytes.ct_eq(value.as_bytes())),
        _ => false,
    }
}

fn configured_token() -> Option<String> {
    let raw = std::env::var("TEMUFLOW_JV_ELIGIBILITY_TOKEN_FILE").ok()?;
    let path = Path::new(&raw);
    if !path.is_absolute() || !path.symlink_metadata().ok()?.file_type().is_file() {
        return None;
    }
    // Fixed, read-only Stage mount; it must remain a private regular file.
    let file = File::open(path).ok()?;
    let metadata = file.metadata().ok()?;
    if !metadata.is_file() || metadata.mode() & 0o077 != 0 || metadata.nlink() != 1 {
        return None;
    }
    let mut data = String::new();
    file.take(130).read_to_string(&mut data).ok()?;
    if data.len() > 129 {
        return None;
    }
    if data.ends_with('\n') {
        data.pop();
    }
    Some(data)
}

pub(crate) async fn employee_eligible(
    State(state): State<AppState>,
    headers: HeaderMap,
    Json(body): Json<EligibilityRequest>,
) -> Response {
    if state.app_env != "stage" {
        return no_store(StatusCode::NOT_FOUND);
    }
    let configured = configured_token().unwrap_or_default();
    if !permitted(&headers, &configured) {
        return no_store(StatusCode::UNAUTHORIZED);
    }
    let id = match Uuid::parse_str(&body.user_id) {
        Ok(id) if !id.is_nil() && id.to_string() == body.user_id => id,
        _ => return no_store(StatusCode::BAD_REQUEST),
    };
    // Existing authorization model: all currently approved employees are
    // eligible under the JV-only owner policy. Inventory/account gating stays
    // separately enforced by the orchestrator. No per-account grants exist.
    match sqlx::query_scalar::<_, bool>(
        "SELECT EXISTS(SELECT 1 FROM users WHERE id=$1 AND status='approved' AND role IN ('user','admin'))",
    )
    .bind(id)
    .fetch_one(&state.db)
    .await
    {
        Ok(eligible) => no_store(Json(EligibilityReply { eligible })),
        Err(_) => no_store(StatusCode::SERVICE_UNAVAILABLE),
    }
}

#[cfg(test)]
mod tests {
    use super::{permitted, TOKEN_HEADER};
    use axum::http::{HeaderMap, HeaderValue};

    #[test]
    fn requires_one_exact_dedicated_header_and_valid_configuration() {
        let configured = "0123456789abcdefghijklmnopqrstuvwxyz";
        let mut headers = HeaderMap::new();
        assert!(!permitted(&headers, configured));
        headers.insert(TOKEN_HEADER, HeaderValue::from_static("wrong"));
        assert!(!permitted(&headers, configured));
        headers.insert(
            TOKEN_HEADER,
            HeaderValue::from_static("0123456789abcdefghijklmnopqrstuvwxyz"),
        );
        assert!(permitted(&headers, configured));
        assert!(!permitted(&headers, ""));
        headers.append(TOKEN_HEADER, HeaderValue::from_static("extra"));
        assert!(!permitted(&headers, configured));
    }
}
