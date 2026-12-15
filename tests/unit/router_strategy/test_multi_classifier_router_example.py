import asyncio
from typing import Final, Literal

import pytest

from litellm import Router
from litellm.proxy.example_config_yaml.multi_classifier_router.classifiers import (
    MultiClassifier,
    classify_intent,
    multi_classifier,
)
from litellm.types.router import ClassifierPlugin, RoutingContext
from litellm.types.utils import Choices, ModelResponse

_ALIAS: Final = "multi-classifier"
_LONG_TEXT: Final = "The meeting covered next quarter's roadmap and staffing. " * 6


def _router(classifier: ClassifierPlugin, *, timeout_ms: int = 1000) -> Router:
    backends: Final = ("simple", "medium", "complex", "default")
    return Router(
        model_list=[
            *(
                {
                    "model_name": backend,
                    "litellm_params": {"model": "openai/gpt-6-luna", "mock_response": backend},
                }
                for backend in backends
            ),
            {
                "model_name": _ALIAS,
                "litellm_params": {
                    "model": "auto_router/complexity_router",
                    "complexity_router_default_model": "default",
                    "complexity_router_config": {
                        "classifier_type": "custom",
                        "classifier_plugin": classifier,
                        "classifier_plugin_timeout_ms": timeout_ms,
                        "classifier_fallback": "default_model",
                        "tiers": {"SIMPLE": "simple", "MEDIUM": "medium", "COMPLEX": "complex"},
                    },
                },
            },
        ],
    )


async def _served_by(router: Router, prompt: str) -> str | None:
    response: Final = await router.acompletion(
        model=_ALIAS,
        messages=[
            {"role": "system", "content": "Design is a noun in these instructions."},
            {"role": "user", "content": [{"type": "text", "text": prompt}]},
        ],
    )
    assert isinstance(response, ModelResponse)
    choice: Final = response.choices[0]
    assert isinstance(choice, Choices)
    return choice.message.content


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("prompt", "expected_backend"),
    [
        ("Translate this sentence.", "simple"),
        (_LONG_TEXT, "medium"),
        ("Design a scheduler.", "complex"),
        ("Summarize this. " + _LONG_TEXT, "medium"),
        ("Compare the options. " + _LONG_TEXT, "complex"),
        ("Hello there.", "default"),
    ],
    ids=["simple-intent", "length-only", "complex-intent", "length-wins", "intent-wins", "both-decline"],
)
async def test_multiple_classifiers_route_behind_one_alias(prompt: str, expected_backend: str) -> None:
    assert await _served_by(_router(multi_classifier), prompt) == expected_backend


class FailingClassifier:
    def __init__(self, failure: Literal["timeout", "invalid-verdict"]) -> None:
        self.failure = failure

    async def classify(self, context: RoutingContext) -> str:
        match self.failure:
            case "timeout":
                await asyncio.Event().wait()
                return "SIMPLE"
            case "invalid-verdict":
                return "unknown"


@pytest.mark.asyncio
async def test_one_classifier_error_triggers_fallback_even_if_another_has_voted() -> None:
    def unavailable_classifier(_prompt: str) -> None:
        raise RuntimeError("classifier unavailable")

    router: Final = _router(MultiClassifier((classify_intent, unavailable_classifier)))
    assert await _served_by(router, "Translate this sentence.") == "default"


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["timeout", "invalid-verdict"])
async def test_classifier_failure_serves_the_default_deployment(
    failure: Literal["timeout", "invalid-verdict"],
) -> None:
    router: Final = _router(FailingClassifier(failure), timeout_ms=5)
    assert await _served_by(router, "Translate this sentence.") == "default"
