import json
import logging
from typing import Final
from unittest.mock import MagicMock

import pytest
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey

from litellm.proxy.auth.litellm_license import LicenseCheck


def test_read_public_key_loads_successfully():
    """Ensure public_key.pem is valid PEM with no leading whitespace."""
    license_check = LicenseCheck()
    assert license_check.public_key is not None, (
        "public_key.pem could not be loaded — check for leading whitespace or malformed PEM header"
    )


def test_is_over_limit():
    license_check = LicenseCheck()
    license_check.airgapped_license_data = {"max_users": 100}
    assert license_check.is_over_limit(101) is True
    assert license_check.is_over_limit(100) is False
    assert license_check.is_over_limit(99) is False

    license_check.airgapped_license_data = {}
    assert license_check.is_over_limit(101) is False
    assert license_check.is_over_limit(100) is False
    assert license_check.is_over_limit(99) is False

    license_check.airgapped_license_data = None
    assert license_check.is_over_limit(101) is False
    assert license_check.is_over_limit(100) is False
    assert license_check.is_over_limit(99) is False


def test_auto_router_capability_limit() -> None:
    """The signed license's auto_router feature or its "*" wildcard lifts the one-router limit; an
    API-verified license (no airgapped data) and an airgapped license without either keep it."""
    license_check = LicenseCheck()
    license_check.airgapped_license_data = {"expiration_date": "2999-01-01", "allowed_features": ["auto_router"]}
    assert license_check.auto_router_capability_limit() is None

    license_check.airgapped_license_data = {
        "expiration_date": "2999-01-01",
        "allowed_features": ["sso", "auto_router", "audit_logs"],
    }
    assert license_check.auto_router_capability_limit() is None

    license_check.airgapped_license_data = {"expiration_date": "2999-01-01", "allowed_features": ["*"]}
    assert license_check.auto_router_capability_limit() is None

    license_check.airgapped_license_data = {"expiration_date": "2999-01-01", "allowed_features": ["sso", "*"]}
    assert license_check.auto_router_capability_limit() is None

    license_check.airgapped_license_data = {"expiration_date": "2999-01-01", "allowed_features": ["sso"]}
    assert license_check.auto_router_capability_limit() == 1

    license_check.airgapped_license_data = {"expiration_date": "2999-01-01", "allowed_features": "*"}
    assert license_check.auto_router_capability_limit() is None

    license_check.airgapped_license_data = {"expiration_date": "2999-01-01"}
    assert license_check.auto_router_capability_limit() == 1

    license_check.airgapped_license_data = None
    assert license_check.auto_router_capability_limit() == 1


def _signed_license(
    expiration_date: str, allowed_features: tuple[str, ...] = ("auto_router",)
) -> tuple[RSAPublicKey, str]:
    import base64

    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding, rsa

    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    message = json.dumps(
        {"expiration_date": expiration_date, "user_id": "u", "allowed_features": list(allowed_features)}
    ).encode()
    signature = private_key.sign(
        message,
        padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=padding.PSS.MAX_LENGTH),
        hashes.SHA256(),
    )
    return private_key.public_key(), base64.b64encode(message + b"." + signature).decode()


def test_expired_or_unreadable_license_grants_no_features() -> None:
    """The verifier stores the signed payload only after the expiry check passes and clears it when a
    later verify rejects the license, so a stale payload cannot keep lifting the heuristic_v2 limit."""
    license_check = LicenseCheck()
    public_key, valid_key = _signed_license("2999-01-01")
    assert license_check.verify_license_without_api_request(public_key=public_key, license_key=valid_key) is True
    assert license_check.auto_router_capability_limit() is None

    _, expired_key = _signed_license("2000-01-01")
    assert license_check.verify_license_without_api_request(public_key=public_key, license_key=expired_key) is not True
    assert license_check.airgapped_license_data is None
    assert license_check.auto_router_capability_limit() == 1

    assert license_check.verify_license_without_api_request(public_key=public_key, license_key=valid_key) is True
    assert (
        license_check.verify_license_without_api_request(public_key=public_key, license_key="not-a-license") is not True
    )
    assert license_check.airgapped_license_data is None


def test_valid_signed_license_with_auto_router_lifts_the_limit() -> None:
    license_check = LicenseCheck()
    public_key, license_key = _signed_license("2999-01-01")

    assert license_check.verify_license_without_api_request(public_key=public_key, license_key=license_key) is True
    assert license_check.auto_router_capability_limit() is None


def test_valid_signed_wildcard_license_lifts_the_limit() -> None:
    """The license generator defaults allowed_features to ["*"], meaning every feature, so a wildcard
    license grants auto_router the same way a license that names it does."""
    license_check = LicenseCheck()
    public_key, license_key = _signed_license("2999-01-01", allowed_features=("*",))

    assert license_check.verify_license_without_api_request(public_key=public_key, license_key=license_key) is True
    assert license_check.grants_feature("auto_router") is True
    assert license_check.auto_router_capability_limit() is None

    named_public_key, named_key = _signed_license("2999-01-01", allowed_features=("sso", "audit_logs"))
    assert license_check.verify_license_without_api_request(public_key=named_public_key, license_key=named_key) is True
    assert license_check.grants_feature("auto_router") is False
    assert license_check.auto_router_capability_limit() == 1


def test_is_premium_rejects_unsigned_license_without_remote_call(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LITELLM_LICENSE", "license-the-public-key-did-not-sign")
    license_check: Final = LicenseCheck()

    assert not hasattr(license_check, "_verify")
    assert not hasattr(license_check, "base_url")
    assert license_check.is_premium() is False


def test_is_premium_denies_invalid_or_expired_licenses_without_network(monkeypatch: pytest.MonkeyPatch) -> None:
    import base64

    public_key, valid_license = _signed_license("2999-01-01")
    expired_public_key, expired_license = _signed_license("2000-01-01")
    _, wrong_signer_license = _signed_license("2999-01-01")

    raw_decoded = base64.b64decode(valid_license)
    raw_msg, raw_sig = raw_decoded.split(b".", 1)
    tampered_payload = base64.b64encode(raw_msg.replace(b"2999", b"3000") + b"." + raw_sig).decode()
    tampered_sig = base64.b64encode(raw_msg + b"." + bytes([raw_sig[0] ^ 0xFF]) + raw_sig[1:]).decode()

    # Valid signed license succeeds locally
    monkeypatch.setenv("LITELLM_LICENSE", valid_license)
    valid_check: Final = LicenseCheck()
    valid_check.public_key = public_key
    assert valid_check.is_premium() is True

    # Expired license signed by the matching key must return plain False (not a truthy tuple) and deny premium
    monkeypatch.setenv("LITELLM_LICENSE", expired_license)
    expired_check: Final = LicenseCheck()
    expired_check.public_key = expired_public_key
    assert expired_check.verify_license_without_api_request(expired_public_key, expired_license) is False
    assert expired_check.is_premium() is False

    # Tampered payload, tampered signature, and wrong signer all deny premium
    for bad_license in (tampered_payload, tampered_sig, wrong_signer_license):
        monkeypatch.setenv("LITELLM_LICENSE", bad_license)
        check = LicenseCheck()
        check.public_key = public_key
        assert check.is_premium() is False

    # Missing license denies premium
    monkeypatch.delenv("LITELLM_LICENSE", raising=False)
    missing_license_check: Final = LicenseCheck()
    missing_license_check.public_key = public_key
    assert missing_license_check.is_premium() is False

    # Missing public key denies premium
    monkeypatch.setenv("LITELLM_LICENSE", valid_license)
    missing_key_check: Final = LicenseCheck()
    missing_key_check.public_key = None
    assert missing_key_check.is_premium() is False


@pytest.fixture
def license_logs(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> pytest.LogCaptureFixture:
    logger: Final = logging.getLogger("test.license_verification")
    monkeypatch.setattr("litellm.proxy.auth.litellm_license.verbose_proxy_logger", logger)
    caplog.set_level(logging.DEBUG, logger=logger.name)
    return caplog


def _assert_no_license_in_logs(caplog: pytest.LogCaptureFixture, license_value: str) -> None:
    records: Final = tuple(record for record in caplog.records if record.name == "test.license_verification")
    assert records
    for record in records:
        assert license_value not in logging.Formatter().format(record)
        assert license_value not in repr(record.args)
        assert record.exc_info is None


@pytest.mark.parametrize("expiration_date", ["2999-01-01", "2000-01-01", "private-invalid-expiry-marker"])
def test_local_license_logs_omit_signed_payload_and_validation_errors(
    license_logs: pytest.LogCaptureFixture,
    expiration_date: str,
) -> None:
    payload_marker: Final = "test-only-private-payload-marker"
    public_key, license_value = _signed_license(expiration_date, allowed_features=(payload_marker,))
    license_check: Final = LicenseCheck()
    result: Final = license_check.verify_license_without_api_request(public_key, license_value)
    assert (result is True) is (expiration_date == "2999-01-01")
    _assert_no_license_in_logs(license_logs, license_value)
    assert payload_marker not in license_logs.text
    assert expiration_date not in license_logs.text


def test_local_license_exception_does_not_log_license(
    license_logs: pytest.LogCaptureFixture,
) -> None:
    _public_key, license_value = _signed_license("2999-01-01")
    failing_public_key: Final = MagicMock()
    failing_public_key.verify.side_effect = ValueError(license_value)
    license_check: Final = LicenseCheck()
    assert license_check.verify_license_without_api_request(failing_public_key, license_value) is False
    assert "error_type=ValueError" in license_logs.text
    _assert_no_license_in_logs(license_logs, license_value)
