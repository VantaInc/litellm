import re
from collections.abc import Callable
from enum import IntEnum
from typing import Final

from litellm.litellm_core_utils.harness_context import iter_human_asks_newest_first
from litellm.types.router import RoutingContext


class Tier(IntEnum):
    SIMPLE = 1
    MEDIUM = 2
    COMPLEX = 3


_COMPLEX_TASK: Final = re.compile(r"\b(compare|debug|design|prove)\b", re.IGNORECASE)
_SIMPLE_TASK: Final = re.compile(r"\b(summarize|translate|rephrase)\b", re.IGNORECASE)
_LONG_PROMPT_WORDS: Final = 40


def classify_intent(prompt: str) -> Tier | None:
    if _COMPLEX_TASK.search(prompt):
        return Tier.COMPLEX
    if _SIMPLE_TASK.search(prompt):
        return Tier.SIMPLE
    return None


def classify_length(prompt: str) -> Tier | None:
    return Tier.MEDIUM if len(prompt.split()) >= _LONG_PROMPT_WORDS else None


class MultiClassifier:
    def __init__(self, classifiers: tuple[Callable[[str], Tier | None], ...]) -> None:
        self.classifiers = classifiers

    async def classify(self, context: RoutingContext) -> str | None:
        prompt: Final = next(iter_human_asks_newest_first(context.structured_messages), "")
        votes: Final = (classify(prompt) for classify in self.classifiers)
        verdict: Final = max((vote for vote in votes if vote is not None), default=None)
        return verdict.name if verdict is not None else None


multi_classifier: Final = MultiClassifier((classify_intent, classify_length))
