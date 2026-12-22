import re
from typing import Final

from litellm.litellm_core_utils.harness_context import iter_human_asks_newest_first
from litellm.router_strategy.complexity_router.config import ComplexityTier
from litellm.types.router import ClassifierPlugin, RoutingContext

_COMPLEX_TASK: Final = re.compile(r"\b(compare|debug|design|prove)\b", re.IGNORECASE)
_SIMPLE_TASK: Final = re.compile(r"\b(summarize|translate|rephrase)\b", re.IGNORECASE)
_LONG_PROMPT_WORDS: Final = 40


def _latest_user_prompt(context: RoutingContext) -> str:
    return next(iter_human_asks_newest_first(context.structured_messages), "")


class IntentClassifier:
    async def classify(self, context: RoutingContext) -> ComplexityTier | None:
        prompt: Final = _latest_user_prompt(context)
        if _COMPLEX_TASK.search(prompt):
            return ComplexityTier.COMPLEX
        if _SIMPLE_TASK.search(prompt):
            return ComplexityTier.SIMPLE
        return None


class LengthClassifier:
    async def classify(self, context: RoutingContext) -> ComplexityTier | None:
        words: Final = _latest_user_prompt(context).split(maxsplit=_LONG_PROMPT_WORDS - 1)
        return ComplexityTier.MEDIUM if len(words) >= _LONG_PROMPT_WORDS else None


intent_classifier: Final[ClassifierPlugin] = IntentClassifier()
length_classifier: Final[ClassifierPlugin] = LengthClassifier()
