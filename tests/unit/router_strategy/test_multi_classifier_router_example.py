import asyncio
from dataclasses import dataclass
from typing import Final, Literal

import pytest
from pydantic import ValidationError

from litellm import Router
from litellm.proxy.example_config_yaml.multi_classifier_router.classifiers import (
    intent_classifier,
    length_classifier,
)
from litellm.router_strategy.complexity_router.config import ComplexityRouterConfig
from litellm.router_strategy.complexity_router.request_models import RequestComplexityRouterConfig
from litellm.types.router import ClassifierPlugin, RoutingContext
from litellm.types.utils import Choices, ModelResponse

_ALIAS: Final = "multi-classifier"
_LONG_TEXT: Final = "The meeting covered next quarter's roadmap and staffing. " * 6


def _router(classifiers: tuple[ClassifierPlugin, ...], *, timeout_ms: int = 1000) -> Router:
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
                        "classifier_plugins": classifiers,
                        "classifier_plugin_timeout_ms": timeout_ms,
                        "classifier_fallback": "default_model",
                        "tiers": {"SIMPLE": "simple", "MEDIUM": "medium", "COMPLEX": "complex"},
                        "tier_labels": {"COMPLEX": "Careful"},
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
    router: Final = _router((intent_classifier, length_classifier))
    assert await _served_by(router, prompt) == expected_backend


@dataclass(frozen=True, slots=True)
class FixedClassifier:
    verdict: str | None

    async def classify(self, _context: RoutingContext) -> str | None:
        return self.verdict


@pytest.mark.asyncio
async def test_classifier_votes_accept_tier_labels_and_use_severity_over_order() -> None:
    router: Final = _router((FixedClassifier("Careful"), FixedClassifier("SIMPLE")))
    assert await _served_by(router, "Compare two designs.") == "complex"


@dataclass(frozen=True, slots=True)
class FailingClassifier:
    failure: Literal["timeout", "exception"]

    async def classify(self, _context: RoutingContext) -> str | None:
        if self.failure == "exception":
            raise RuntimeError("classifier unavailable")
        await asyncio.Event().wait()
        return None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "classifier",
    [
        FixedClassifier("unknown"),
        FixedClassifier("REASONING"),
        FailingClassifier("exception"),
        FailingClassifier("timeout"),
    ],
    ids=["invalid-verdict", "unmapped-tier", "exception", "timeout"],
)
async def test_classifier_failure_uses_the_default_deployment_despite_another_vote(
    classifier: ClassifierPlugin,
) -> None:
    router: Final = _router((FixedClassifier("SIMPLE"), classifier), timeout_ms=5)
    assert await _served_by(router, "Translate this sentence.") == "default"


@pytest.mark.parametrize(
    ("config", "message"),
    [
        ({"classifier_type": "custom", "classifier_plugins": ()}, "classifier_plugins"),
        ({"classifier_type": "custom", "classifier_plugins": (intent_classifier,)}, "classifier_plugins"),
        (
            {
                "classifier_type": "custom",
                "classifier_plugin": intent_classifier,
                "classifier_plugins": (intent_classifier, length_classifier),
            },
            "classifier_plugin",
        ),
        (
            {"classifier_type": "heuristic", "classifier_plugins": (intent_classifier, length_classifier)},
            "classifier_plugins",
        ),
    ],
    ids=["empty-list", "one-plugin", "both-fields", "wrong-classifier-type"],
)
def test_classifier_list_rejects_ambiguous_or_incomplete_configuration(config: dict[str, object], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        ComplexityRouterConfig.model_validate(config)


def test_http_router_config_rejects_classifier_plugin_paths() -> None:
    config: Final = {"classifier_type": "custom", "classifier_plugins": ["classifiers.intent", "classifiers.length"]}
    with pytest.raises(ValidationError, match="classifier_plugins"):
        RequestComplexityRouterConfig.model_validate(config)
