"""Deterministic policy for selecting a classifier, never a financial action."""

import re
from typing import Literal, NamedTuple


class Route(NamedTuple):
    path: Literal["rules", "model", "human"]
    reason: str


def choose(text: str, intent: str, available: bool, outage: bool) -> Route:
    message = " ".join(text.casefold().split())
    if re.search(
        r"\b(refund|iban|bank details|bank account|rückerstattung|bankverbindung|erstattung)\b",
        message,
    ):
        return Route(
            "human", "A refund or banking request requires independent verification."
        )
    if re.search(r"\b(not|never|nicht|kein|keine)\b", message):
        return Route(
            "human",
            "Negative wording needs confirmation before interpreting the payment.",
        )
    if intent == "duplicate" or re.search(
        r"\b(identical|same|identische|gleiche)\s+(payments?|transfers?|überweisungen|zahlungen)\b",
        message,
    ):
        return Route(
            "human", "A possible duplicate needs independent transfer references."
        )
    if outage:
        return Route("human", "Statement unavailable. Retry before acting.")
    if not re.search(r"\bINV-\d+\b", text):
        return Route("human", "No invoice reference to verify.")
    if intent == "unrelated":
        return Route("human", "No actionable invoice request detected.")
    if intent == "dispute":
        return Route("rules", "Explicit dispute. Check delivery records.")
    uncertain = re.search(r"\b(maybe|possibly|unsure|unklar|vielleicht)\b", message)
    if not uncertain and re.search(
        r"\b(paid|payment|settled|transferred|bezahlt|überwiesen)\b", message
    ):
        return Route("rules", "Explicit payment language. Verify against bank entries.")
    if available:
        return Route("model", "Ambiguous wording. Ask the local model for intent only.")
    return Route("human", "Ambiguous wording and local inference is disabled.")
