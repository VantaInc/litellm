# Okta OIDC for the LiteLLM dashboard

This example configures LiteLLM's native dashboard OIDC flow with authorization code and S256 PKCE. The example is for a dedicated gateway with one Okta org and one worker. New accounts default to `internal_user_viewer` when Okta supplies no LiteLLM role. Without an Enterprise license, LiteLLM admits a new SSO user only while there are fewer than five billable user records in the database. Existing accounts, including the emergency administrator, can consume that allowance. [LiteLLM OIDC guide](https://docs.litellm.ai/docs/proxy/admin_ui_sso)

## Configure the Okta application

Create an Okta OIDC Web Application with the Authorization Code grant, client secret authentication, and PKCE required. Register the exact sign-in redirect URI `https://<gateway-host>/sso/callback` and restrict app assignments to the group that should use the dashboard. Apply your Okta sign-on policy to that group. This configuration uses the Okta org authorization server and `client_secret_basic` for the token exchange. [Okta app setup](https://help.okta.com/en-us/Content/topics/apps/apps_app_integration_wizard_oidc.htm) · [LiteLLM Okta setup](https://docs.litellm.ai/docs/proxy/okta_oin)

## Configure the gateway

Install the proxy with PostgreSQL support and the built dashboard assets. Inject `DATABASE_URL`, `LITELLM_MASTER_KEY`, `GENERIC_CLIENT_ID`, and `GENERIC_CLIENT_SECRET` from the deployment environment. Set `PROXY_BASE_URL` to the stable public HTTPS origin so LiteLLM builds the correct callback and sets Secure session cookies, including when TLS terminates at a reverse proxy. Set `general_settings.trusted_proxy_ranges` to the actual proxy addresses or CIDRs for sign-in rate limiting. For direct TLS, use an empty list. Leave `GENERIC_CLIENT_STATE` unset so each login gets fresh state.

Start with a fresh staging database. Before enabling the example's `disable_env_credential_login` setting on an existing gateway, create a database-backed emergency administrator with a password, store the credential in your vault, and confirm that account can sign in through `/fallback/login`. The setting disables dashboard login with the environment credentials or master key. [LiteLLM dashboard recovery](https://docs.litellm.ai/docs/proxy/ui)

```sh
export PROXY_BASE_URL="https://<gateway-host>"
export GENERIC_AUTHORIZATION_ENDPOINT="https://<okta-org>/oauth2/v1/authorize"
export GENERIC_TOKEN_ENDPOINT="https://<okta-org>/oauth2/v1/token"
export GENERIC_USERINFO_ENDPOINT="https://<okta-org>/oauth2/v1/userinfo"
export GENERIC_SCOPE="openid profile email"
export GENERIC_INCLUDE_CLIENT_ID=false
export GENERIC_CLIENT_USE_PKCE=true
export PKCE_STRICT_CACHE_MISS=true
export GENERIC_USER_ID_ATTRIBUTE=sub
export GENERIC_USER_EMAIL_ATTRIBUTE=email
export GENERIC_USER_DISPLAY_NAME_ATTRIBUTE=name
export GENERIC_USER_FIRST_NAME_ATTRIBUTE=given_name
export GENERIC_USER_LAST_NAME_ATTRIBUTE=family_name
export ALLOWED_EMAIL_DOMAINS="<pilot-email-domain>"

env -u LITELLM_LICENSE PYTHON_DOTENV_DISABLED=1 \
  python -m litellm.proxy.proxy_cli \
  --config litellm/proxy/example_config_yaml/okta_oidc/proxy.yaml --num_workers 1
```

For more than one worker or replica, configure shared Redis for the PKCE verifier cache and verify that sign-in works while different replicas handle the start and callback. Confirm that the host and Okta org selected for your deployment stay consistent across replicas.

## Verify access before rollout

Open `/ui` and choose SSO, or start at `/sso/key/generate`. Confirm an assigned Okta user reaches the dashboard with viewer permissions, an administrative operation is denied, and a second sign-in reuses the account. In a fresh browser, confirm an unassigned user is denied and receives no LiteLLM dashboard session. Check the emergency administrator sign-in and verify the dashboard session cookie has the Secure attribute on your HTTPS gateway.

The integration test uses a local OIDC provider double. It verifies the callback's browser binding, S256 token exchange, viewer session, and authenticated dashboard API permissions. Live acceptance also requires an Okta tenant and the HTTPS gateway above. Use the repository's [integration harness](../../../../tests/integration/README.md) to run the local cases.

```sh
python -m pytest tests/integration/management/test_sso_sign_in.py \
  -k 'unlicensed_okta_example or free_sso_admission or rejects_a_private_domain'
```

## Add SCIM provisioning

Okta's LiteLLM catalog app provides sign-in and just-in-time account creation. For lifecycle provisioning, confirm your tenant exposes provisioning for a custom OIDC app created in the Integration Wizard, or use a separate private SCIM connector. With Enterprise, configure the native `/scim/v2` endpoint and a dedicated SCIM bearer token. For an unlicensed deployment, a separate SCIM 2.0 adapter can translate provisioning operations to LiteLLM's user, team, and key management APIs. Estimate two to four engineering weeks for user lifecycle and four to six weeks total with group push and tenant acceptance. [Okta provisioning setup](https://help.okta.com/en-us/content/topics/apps/apps_app_integration_wizard_scim.htm) · [LiteLLM SCIM guide](https://docs.litellm.ai/docs/tutorials/scim_litellm)

Start with filtered user lookup, pagination, idempotent creation, profile updates, and deactivation and reactivation via `active`. Capture actual Okta OIDC and SCIM payloads to map the stable OIDC issuer and subject and the SCIM directory identifier to one LiteLLM user. The native SCIM handler can write `externalId` to `sso_user_id` on update, so verify the mapping before enabling profile updates. Test SCIM-first and sign-in-first, duplicate delivery, and email changes. Group push can follow once user lifecycle is reliable. [Okta SCIM 2.0](https://developer.okta.com/docs/api/openapi/okta-scim/guides/scim-20) · [LiteLLM SCIM handler](../../management_endpoints/scim/scim_v2.py)

Okta unassignment blocks fresh sign-ins. The offboarding test must also prove that an already-open dashboard session and personal virtual keys lose access across replicas, that service accounts keep access, and that reactivation preserves independent key blocks. SCIM-managed active users still count toward the free SSO admission cap. [LiteLLM Okta behavior](https://docs.litellm.ai/docs/proxy/okta_oin)
