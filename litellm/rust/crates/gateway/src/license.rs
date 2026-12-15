use litellm_config::{Config, Environment};
use litellm_license::{Entitlements, PublicKey, Verifier};
use litellm_secret_value::SecretValue;

use crate::Resources;

const LICENSE: &str = "LITELLM_LICENSE";

/// Verifies the license locally against the bundled public key once at boot.
pub(crate) async fn build_license(
    config: &Config,
    _environment: &Environment,
    resources: &Resources,
) -> Entitlements {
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

    use rstest::rstest;

    use super::*;

    const UNSIGNED: &str = "unsigned-license";

    #[rstest]
    #[case::no_license(None, None)]
    #[case::env_unsigned(Some(UNSIGNED), None)]
    #[case::config_unsigned(None, Some(UNSIGNED))]
    #[case::both_unsigned(Some(UNSIGNED), Some(UNSIGNED))]
    fn unsigned_licenses_leave_community(
        #[case] env_license: Option<&str>,
        #[case] config_license: Option<&str>,
    ) {
        let verifier = Verifier::new(PublicKey::litellm());

        let entitlements = verify_entitlements(&verifier, env_license, config_license);

        assert_eq!(entitlements, Entitlements::Community);
    }

    #[rstest]
    fn unsigned_environment_license_does_not_reach_network() {
        crate::install_crypto_provider();
        let verifier = Verifier::new(PublicKey::litellm());
        let config = Config::from_yaml("model_list: []").unwrap();
        let resources = Resources::over(
            &config,
            Arc::new(|name: &str| (name == LICENSE).then(|| UNSIGNED.to_owned())),
        )
        .unwrap();

        assert_eq!(verify(&verifier, &config, &resources), Entitlements::Community);
    }
}
