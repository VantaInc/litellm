use litellm_config::Config;
use litellm_license::{Entitlements, PublicKey, Verifier};
use litellm_secret_value::SecretValue;

use crate::Resources;

const LICENSE: &str = "LITELLM_LICENSE";

/// Verifies the license once at boot against the bundled public key without making outbound requests.
pub(crate) fn build_license(config: &Config, resources: &Resources) -> Entitlements {
    let verifier = Verifier::new(PublicKey::litellm());
    verify(&verifier, config, resources)
}

/// `LITELLM_LICENSE` is read through `resources.environment`, where the config's `environment_variables`
/// replaces the process environment's.
fn verify(verifier: &Verifier, config: &Config, resources: &Resources) -> Entitlements {
    verify_entitlements(
        verifier,
        resources.environment.get(LICENSE).as_deref(),
        config
            .general_settings
            .litellm_license
            .as_ref()
            .map(SecretValue::expose),
    )
}

/// `general_settings.litellm_license` wins unless only the environment's license is enterprise, as in
/// `proxy_server.py::_use_config_license`
fn verify_entitlements(
    verifier: &Verifier,
    env_license: Option<&str>,
    config_license: Option<&str>,
) -> Entitlements {
    let from_env = match env_license {
        Some(license) => verifier.verify(license),
        None => Entitlements::Community,
    };
    let Some(config_license) = config_license else {
        return from_env;
    };
    let from_config = verifier.verify(config_license);
    if from_env.is_enterprise() && !from_config.is_enterprise() {
        from_env
    } else {
        from_config
    }
}

#[cfg(test)]
mod tests {
    use std::sync::Arc;

    use litellm_license::test_support::{license_with_max_users, public_key};
    use rstest::rstest;

    use super::*;

    const INVALID: &str = "unsigned-license";

    #[rstest]
    #[case::no_license(None, None, None)]
    #[case::env_signed(Some(license_with_max_users("2999-01-01", 5)), None, Some(5))]
    #[case::env_invalid(Some(INVALID.to_owned()), None, None)]
    #[case::config_signed(None, Some(license_with_max_users("2999-01-01", 10)), Some(10))]
    #[case::config_signed_over_env_invalid(
        Some(INVALID.to_owned()),
        Some(license_with_max_users("2999-01-01", 10)),
        Some(10)
    )]
    #[case::env_signed_over_config_invalid(
        Some(license_with_max_users("2999-01-01", 5)),
        Some(INVALID.to_owned()),
        Some(5)
    )]
    #[case::config_signed_wins_when_both_valid(
        Some(license_with_max_users("2999-01-01", 5)),
        Some(license_with_max_users("2999-01-01", 100)),
        Some(100)
    )]
    #[case::both_invalid(Some(INVALID.to_owned()), Some(INVALID.to_owned()), None)]
    fn the_config_license_wins_unless_only_the_env_license_is_enterprise(
        #[case] env_license: Option<String>,
        #[case] config_license: Option<String>,
        #[case] expected_max_users: Option<i64>,
    ) {
        let verifier = Verifier::new(public_key());

        let entitlements =
            verify_entitlements(&verifier, env_license.as_deref(), config_license.as_deref());

        assert_eq!(entitlements.is_enterprise(), expected_max_users.is_some());
        assert_eq!(entitlements.max_users(), expected_max_users);
    }

    #[rstest]
    #[case::process_environment(false, None)]
    #[case::config_replaces_the_process_environment(true, Some(42))]
    fn the_environment_license_is_read_through_the_shared_resources(
        #[case] override_in_config: bool,
        #[case] expected_max_users: Option<i64>,
    ) {
        crate::install_crypto_provider();
        let verifier = Verifier::new(public_key());
        let signed = license_with_max_users("2999-01-01", 42);
        let yaml = if override_in_config {
            format!("model_list: []\nenvironment_variables:\n  LITELLM_LICENSE: {signed}\n")
        } else {
            "model_list: []".to_owned()
        };
        let config = Config::from_yaml(&yaml).unwrap();
        let resources = Resources::over(
            &config,
            Arc::new(|name: &str| (name == LICENSE).then(|| INVALID.to_owned())),
        )
        .unwrap();

        let entitlements = verify(&verifier, &config, &resources);
        assert_eq!(entitlements.is_enterprise(), expected_max_users.is_some());
        assert_eq!(entitlements.max_users(), expected_max_users);
    }
}
