# Multi-classifier Auto Router example

Clients send `model: multi-classifier` to `/v1/chat/completions`. The YAML-configured plugin reads the latest human request. An intent classifier recognizes simple tasks such as translation and more complex tasks such as design. A separate length classifier votes for `MEDIUM` at 40 words or more. The higher tier wins when they disagree. If both abstain, the plugin returns no verdict and LiteLLM serves `poc-default`. A plugin exception, timeout, or unknown tier also sends the request to that deployment.

From the repository root, run this with the checkout's proxy dependencies installed. The example uses built-in tiers and mock deployments, so it runs without a LiteLLM license, provider credentials, or a database.

```sh
export LITELLM_MASTER_KEY="sk-$(openssl rand -hex 32)"
env -u LITELLM_LICENSE PYTHON_DOTENV_DISABLED=1 LITELLM_OFFLINE_MODE=True \
  python -m litellm.proxy.proxy_cli \
  --config litellm/proxy/example_config_yaml/multi_classifier_router/proxy.yaml \
  --host 127.0.0.1 --port 4000
```

```sh
curl -sS -i http://127.0.0.1:4000/v1/chat/completions \
  -H "Authorization: Bearer ${LITELLM_MASTER_KEY}" \
  -H 'Content-Type: application/json' \
  -d '{"model":"multi-classifier","messages":[{"role":"user","content":"Translate this sentence."}]}'
```

Use the generated key in the request shell. The response body contains `Served by poc-simple` and the routing cause is `classifier_plugin`. Try `Design a scheduler.` for `poc-complex` or `Hello there.` for `poc-default` with cause `default_model_fallback`. The mock responses identify which deployment served the request. They provide no signal about model quality.

Run the routing tests with `python -m pytest tests/unit/router_strategy/test_multi_classifier_router_example.py`.
