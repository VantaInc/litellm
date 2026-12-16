use std::sync::LazyLock;

use base64::Engine;
use base64::engine::general_purpose::STANDARD;
use jiff::civil::date;
use rsa::RsaPrivateKey;
use rsa::pkcs8::{EncodePublicKey, LineEnding};
use rsa::pss::Pss;
use serde_json::json;
use sha2::{Digest, Sha256};

use crate::{Entitlements, License, PublicKey};

pub(crate) const MAX_SALT_FOR_2048_BIT_KEY: usize = 222;

pub(crate) static SIGNER: LazyLock<RsaPrivateKey> = LazyLock::new(key);
#[cfg(test)]
pub(crate) static OTHER_SIGNER: LazyLock<RsaPrivateKey> = LazyLock::new(key);

fn key() -> RsaPrivateKey {
    RsaPrivateKey::new(&mut rand::thread_rng(), 2048).unwrap()
}

pub fn public_key() -> PublicKey {
    PublicKey::from_pem(
        &SIGNER
            .to_public_key()
            .to_public_key_pem(LineEnding::LF)
            .unwrap(),
    )
    .unwrap()
}

pub fn sign_with(signer: &RsaPrivateKey, message: &[u8]) -> String {
    let signature = signer
        .sign_with_rng(
            &mut rand::thread_rng(),
            Pss::new_with_salt::<Sha256>(MAX_SALT_FOR_2048_BIT_KEY),
            &Sha256::digest(message),
        )
        .unwrap();
    STANDARD.encode([message, b".", &signature].concat())
}

pub fn sign(message: &[u8]) -> String {
    sign_with(&SIGNER, message)
}

pub fn license(expiration_date: &str) -> String {
    license_with_max_users(expiration_date, 5)
}

pub fn license_with_max_users(expiration_date: &str, max_users: i64) -> String {
    sign(
        json!({"expiration_date": expiration_date, "max_users": max_users})
            .to_string()
            .as_bytes(),
    )
}

pub fn signed_entitlements() -> Entitlements {
    Entitlements::Signed(License {
        expiration_date: date(2999, 1, 1),
        user_id: None,
        allowed_features: vec!["*".into()],
        max_users: None,
        max_teams: None,
    })
}
