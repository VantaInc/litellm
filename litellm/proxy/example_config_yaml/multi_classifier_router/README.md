# Multi-classifier Auto Router

Configure `classifier_plugins` on a custom complexity router to run multiple classifier plugins behind a single model alias. Each entry is a dotted path to an object with an async `classify(context)` method. Clients send requests to `multi-classifier`, and the router selects the deployment for the highest mapped tier returned by the classifiers.

The example registers two local classifiers. Intent recognizes tasks such as translation (`SIMPLE`) and design (`COMPLEX`). Length votes for `MEDIUM` when the latest human request contains at least 40 words. For a 40-word summary request, length wins and the router selects `routing-medium`. Both classifiers abstain on a short request with no recognized intent, such as “Hello there.”

The full classifier list shares the configured 250 ms deadline. Plugins run in YAML order and should treat the shared request context as read-only. If all classifiers abstain, a classifier returns an invalid tier or raises an exception, or the deadline expires, the router follows `classifier_fallback`. This example uses `routing-fallback` as its default model. Provider retries and deployment failover use the usual LiteLLM router settings.

Existing configurations with a single `classifier_plugin` still work. Configure either `classifier_plugin` or `classifier_plugins` for an alias. The example uses built-in tiers and runs without an Enterprise license.

## Configure model deployments

Set `MULTI_CLASSIFIER_SIMPLE_MODEL`, `MULTI_CLASSIFIER_MEDIUM_MODEL`, `MULTI_CLASSIFIER_COMPLEX_MODEL`, and `MULTI_CLASSIFIER_FALLBACK_MODEL` to your provider-qualified LiteLLM model IDs. Use the `openai/` prefix for an OpenAI-compatible endpoint. Set `MULTI_CLASSIFIER_API_BASE` to that endpoint's base URL, including `/v1` where required, and inject `MULTI_CLASSIFIER_API_KEY` and `LITELLM_MASTER_KEY` through your deployment's secret configuration.

Choose a fallback deployment that can handle the requests intended for the alias. Review access to the alias alongside the tier and fallback deployments before allowing clients to use it. The example classifiers use simple, deterministic rules. Calibrate or replace them with classifiers that match the traffic you intend to serve.

With proxy dependencies installed and those variables set, start the gateway from the repository root.

```sh
python -m litellm.proxy.proxy_cli \
  --config litellm/proxy/example_config_yaml/multi_classifier_router/proxy.yaml \
  --host 127.0.0.1 --port 4000
```

```sh
curl -sS -i http://127.0.0.1:4000/v1/chat/completions \
  -H "Authorization: Bearer ${LITELLM_MASTER_KEY}" \
  -H 'Content-Type: application/json' \
  -d '{"model":"multi-classifier","messages":[{"role":"user","content":"Translate this sentence into French: The train arrives at noon."}]}'
```

The response should include `x-litellm-complexity-router-tier: SIMPLE` and `x-litellm-complexity-router-cause: classifier_plugin`. To check fallback, send “Hello there.” and look for `x-litellm-complexity-router-cause: default_model_fallback`.
