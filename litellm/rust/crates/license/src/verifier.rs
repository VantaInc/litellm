use litellm_error::Report;

use crate::{Entitlements, PublicKey};

/// Verifies a license key locally against the trusted public key without making outbound network requests.
pub struct Verifier {
    public_key: PublicKey,
}

impl Verifier {
    pub fn new(public_key: PublicKey) -> Self {
        Self { public_key }
    }

    pub fn verify(&self, license: &str) -> Entitlements {
        match self.public_key.verify_now(license) {
            Ok(signed) => Entitlements::Signed(signed),
            Err(rejection) => {
                tracing::debug!("license not verified locally: {}", Report::new(&rejection));
                Entitlements::Community
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use rstest::rstest;

    use super::*;
    use crate::test_support::{license, public_key};

    const UNSIGNED: &str = "test-only-license-marker";

    fn verifier() -> Verifier {
        Verifier::new(public_key())
    }

    #[rstest]
    fn a_signed_license_is_verified_locally() {
        let entitlements = verifier().verify(&license("2999-01-01"));

        assert!(matches!(entitlements, Entitlements::Signed(_)));
    }

    #[rstest]
    fn an_unsigned_license_stays_community() {
        assert_eq!(verifier().verify(UNSIGNED), Entitlements::Community);
    }

    #[rstest]
    fn an_expired_signed_license_stays_community() {
        assert_eq!(
            verifier().verify(&license("2000-01-01")),
            Entitlements::Community
        );
    }
}
