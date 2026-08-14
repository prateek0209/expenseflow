"""Spending insight generation via the Anthropic Messages API."""

import logging
import os

from anthropic import Anthropic, APIError
from dotenv import load_dotenv

load_dotenv(override=True)

logger = logging.getLogger(__name__)

_MODEL = "claude-sonnet-4-6"
_MAX_TOKENS = 256
_FALLBACK_MESSAGE = "Insights are unavailable right now. Please try again later."


def _summarize_expenses(expenses: list[dict]) -> str:
    """Build a compact text summary of expenses for the model prompt."""
    lines = [
        f"- amount_base_minor={expense.get('amount_base_minor')}, "
        f"category={expense.get('category')}, "
        f"status={expense.get('status')}"
        for expense in expenses
    ]
    return "\n".join(lines)


def generate_insight(expenses: list[dict]) -> str:
    """Ask Claude for three short bullet insights about the given expenses.

    Args:
        expenses: Expense records, each expected to carry amount_base_minor,
            category, and status keys.

    Returns:
        The model's bullet-point insights, or a safe fallback string if the
        API call fails for any reason.
    """
    summary = _summarize_expenses(expenses)
    prompt = (
        "Here is a summary of recent expenses (amounts are in minor units, "
        f"e.g. paise):\n{summary}\n\n"
        "Give exactly three short bullet insights about this spending."
    )

    try:
        api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
        client = Anthropic(api_key=api_key)
        response = client.messages.create(
            model=_MODEL,
            max_tokens=_MAX_TOKENS,
            messages=[{"role": "user", "content": prompt}],
        )
    except APIError as exc:
        logger.error("Anthropic API call failed while generating insights: %s", exc)
        return _FALLBACK_MESSAGE

    for block in response.content:
        if block.type == "text":
            return block.text

    logger.error("Anthropic API returned no text content for insights")
    return _FALLBACK_MESSAGE
