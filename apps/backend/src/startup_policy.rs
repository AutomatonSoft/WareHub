//! Pure startup policy. Stage must not perform automatic destructive cleanup.

pub(crate) fn automatic_cleanup_allowed(app_env: &str, enabled: bool) -> bool {
    app_env != "stage" && enabled
}

pub(crate) fn skip_db_migrations(app_env: &str, configured: Option<&str>) -> bool {
    configured
        .map(|raw| {
            let normalized = raw.trim().to_ascii_lowercase();
            matches!(normalized.as_str(), "1" | "true" | "yes" | "on")
        })
        .unwrap_or_else(|| matches!(app_env, "dev" | "local"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn stage_never_starts_automatic_cleanup_even_when_enabled() {
        assert!(!automatic_cleanup_allowed("stage", true));
        assert!(!automatic_cleanup_allowed("stage", false));
    }

    #[test]
    fn non_stage_retains_existing_cleanup_switch() {
        for environment in ["prod", "production", "dev", "local"] {
            assert!(automatic_cleanup_allowed(environment, true));
            assert!(!automatic_cleanup_allowed(environment, false));
        }
    }

    #[test]
    fn migration_skip_flag_preserves_defaults_and_disables_stage_runner_explicitly() {
        assert!(!skip_db_migrations("stage", None));
        assert!(!skip_db_migrations("prod", None));
        assert!(skip_db_migrations("dev", None));
        assert!(skip_db_migrations("local", None));
        for value in ["1", "true", " YES ", "on"] {
            assert!(skip_db_migrations("stage", Some(value)));
        }
        for value in ["0", "false", "", "invalid"] {
            assert!(!skip_db_migrations("stage", Some(value)));
        }
        assert!(!skip_db_migrations("dev", Some("0")));
    }
}
