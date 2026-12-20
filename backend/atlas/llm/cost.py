"""Cost from the price table in models.yaml (USD per million tokens)."""

from fnmatch import fnmatchcase

from atlas.config.models import Price


def cost_usd(prices: dict[str, Price], model: str, input_tokens: int, output_tokens: int) -> float:
    price = prices.get(model) or next(
        (p for pattern, p in prices.items() if fnmatchcase(model, pattern)), None
    )
    if price is None:
        return 0.0
    return (input_tokens * price.input + output_tokens * price.output) / 1_000_000
