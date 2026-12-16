# What is this?
## If litellm license in env, checks if it's valid
import base64
import json
import os
from collections.abc import Mapping
from datetime import datetime
from typing import TYPE_CHECKING, Final, Protocol

from pydantic import TypeAdapter
from typing_extensions import TypedDict

from litellm._logging import verbose_proxy_logger
from litellm.litellm_core_utils.core_helpers import as_str_mapping

if TYPE_CHECKING:
    from cryptography.hazmat.primitives.asymmetric.padding import AsymmetricPadding
    from cryptography.hazmat.primitives.hashes import HashAlgorithm

    from litellm.proxy._types import EnterpriseLicenseData


class _VerifyingKey(Protocol):
    def verify(
        self,
        signature: bytes,
        data: bytes,
        padding: "AsymmetricPadding",
        algorithm: "HashAlgorithm",
    ) -> None: ...


AUTO_ROUTER_LICENSE_FEATURE: Final = "auto_router"
LICENSE_ALL_FEATURES: Final = "*"
AUTO_ROUTER_LICENSE_REMEDY: Final = "A LiteLLM license with the 'auto_router' feature lifts the limit."
_LICENSE_VERDICT: Final = TypeAdapter(object)


class _LicenseFields(TypedDict, total=False, extra_items=object):
    pass


def _license_fields(license_data: object) -> Mapping[str, object]:
    fields: Final = as_str_mapping(license_data)
    if fields is None:
        raise TypeError(f"'{type(license_data).__name__}' object is not subscriptable")
    return fields


def _expiration_text(expiration_date: object) -> str:
    if isinstance(expiration_date, str):
        return expiration_date
    raise TypeError(f"strptime() argument 1 must be str, not {type(expiration_date).__name__}")


class LicenseCheck:
    """
    - Check if license in env
    - Returns if license is valid via local signature verification
    """

    def __init__(self) -> None:
        self.license_str = os.getenv("LITELLM_LICENSE", None)
        verbose_proxy_logger.debug("License configured: %s", self.license_str is not None)
        self._premium_check_logged = False
        self.public_key: _VerifyingKey | None = None
        self.read_public_key()
        self.airgapped_license_data: EnterpriseLicenseData | None = None

    def read_public_key(self):
        try:
            from cryptography.hazmat.primitives import serialization
            from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey

            # current dir
            current_dir: Final = os.path.dirname(os.path.realpath(__file__))

            # check if public_key.pem exists
            _path_to_public_key: Final = os.path.join(current_dir, "public_key.pem")
            if os.path.exists(_path_to_public_key):
                with open(_path_to_public_key, "rb") as key_file:
                    loaded: Final = serialization.load_pem_public_key(key_file.read())
                    self.public_key = loaded if isinstance(loaded, RSAPublicKey) else None
            else:
                self.public_key = None
        except Exception as e:
            verbose_proxy_logger.error("Error reading public key: %s", e)

    def is_premium(self) -> bool:
        """Verify license offline using the bundled public key."""
        try:
            if not self._premium_check_logged:
                verbose_proxy_logger.debug(
                    "litellm.proxy.auth.litellm_license.py::is_premium() - ENTERING 'IS_PREMIUM' - License configured: %s",
                    self.license_str is not None,
                )

            if self.license_str is None:
                self.license_str = os.getenv("LITELLM_LICENSE", None)

            if not self._premium_check_logged:
                verbose_proxy_logger.debug(
                    "litellm.proxy.auth.litellm_license.py::is_premium() - License configured after refresh: %s",
                    self.license_str is not None,
                )
                self._premium_check_logged = True

            if self.license_str is None:
                return False
            return (
                self.verify_license_without_api_request(public_key=self.public_key, license_key=self.license_str)
                is True
            )
        except Exception:
            return False

    def user_seat_limit(self) -> int | None:
        if self.airgapped_license_data is None:
            return None
        max_users: Final = self.airgapped_license_data.get("max_users")
        return max_users if isinstance(max_users, int) else None

    def is_over_limit(self, total_users: int) -> bool:
        """
        Check if the license is over the limit
        """
        seat_limit: Final = self.user_seat_limit()
        return seat_limit is not None and total_users > seat_limit

    def is_team_count_over_limit(self, team_count: int) -> bool:
        """
        Check if the license is over the limit
        """
        if self.airgapped_license_data is None:
            return False

        _max_teams_in_license: Final[int | None] = self.airgapped_license_data.get("max_teams")
        if "max_teams" not in self.airgapped_license_data or not isinstance(_max_teams_in_license, int):
            return False
        return team_count > _max_teams_in_license

    def grants_feature(self, feature: str) -> bool:
        if self.airgapped_license_data is None:
            return False
        allowed_features: Final = self.airgapped_license_data.get("allowed_features")
        granted: Final = allowed_features if isinstance(allowed_features, list) else (allowed_features,)
        return feature in granted or LICENSE_ALL_FEATURES in granted

    def auto_router_capability_limit(self) -> int | None:
        """
        How many auto-routers may claim each gated classifier or customization capability:
        unlimited (None) only when the signed license lists the auto_router feature or the
        "*" wildcard that grants every feature, otherwise one per capability.
        """
        if self.grants_feature(AUTO_ROUTER_LICENSE_FEATURE):
            return None
        return 1

    def verify_license_without_api_request(self, public_key: _VerifyingKey | None, license_key: str | None) -> bool:
        if public_key is None or not license_key:
            self.airgapped_license_data = None
            return False
        try:
            from cryptography.hazmat.primitives import hashes
            from cryptography.hazmat.primitives.asymmetric import padding

            from litellm.proxy._types import EnterpriseLicenseData

            # Decode the license key - add padding if needed for base64
            # Base64 strings need to be a multiple of 4 characters
            padding_needed: Final = len(license_key) % 4
            if padding_needed:
                license_key += "=" * (4 - padding_needed)

            decoded: Final = base64.b64decode(license_key)
            message, signature = decoded.split(b".", 1)

            # Verify the signature
            public_key.verify(
                signature,
                message,
                padding.PSS(
                    mgf=padding.MGF1(hashes.SHA256()),
                    salt_length=padding.PSS.MAX_LENGTH,
                ),
                hashes.SHA256(),
            )

            # Decode and parse the data
            license_data: Final = _license_fields(_LICENSE_VERDICT.validate_python(json.loads(message.decode())))

            # Check expiration date
            expiration_date: Final = datetime.strptime(_expiration_text(license_data["expiration_date"]), "%Y-%m-%d")
            if expiration_date < datetime.now():
                self.airgapped_license_data = None
                return False

            self.airgapped_license_data = EnterpriseLicenseData(**_LicenseFields(**license_data))

            return True

        except Exception as e:
            self.airgapped_license_data = None
            verbose_proxy_logger.debug(
                "litellm.proxy.auth.litellm_license.py::verify_license_without_api_request - "
                "Unable to verify license locally. error_type=%s",
                type(e).__name__,
            )
            return False
