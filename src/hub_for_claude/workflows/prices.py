"""An estimate of what a reply would cost at the API list price, in US dollars.

A subscription does not pay per token, so the page shows this number as an estimate only.
Prices are dollars per million tokens: (input, output, cache read). A cache write costs 1.25 times
the input price for the 5 minute cache and 2 times for the 1 hour cache. Fast mode costs 2 times.
"""

import re

MILLION = 1_000_000
CACHE_WRITE_5M = 1.25
CACHE_WRITE_1H = 2.0
FAST_FACTOR = 2.0
HAIKU_LONG_PROMPT = 100_000

PRICES = {
    "fable-5-2": (8.0, 40.0, 0.20),
    "mythos-5-2": (8.0, 40.0, 0.20),
    "fable-5-1": (10.0, 50.0, 0.25),
    "mythos-5-1": (10.0, 50.0, 0.25),
    "fable-5": (10.0, 50.0, 1.00),
    "mythos-5": (10.0, 50.0, 1.00),
    "opus-5-5": (4.0, 20.0, 0.20),
    "opus-5": (5.0, 25.0, 0.50),
    "opus-4-8": (5.0, 25.0, 0.50),
    "opus-4-7": (5.0, 25.0, 0.50),
    "opus-4-6": (5.0, 25.0, 0.50),
    "sonnet-5-5": (2.0, 10.0, 0.10),
    "sonnet-5": (2.0, 10.0, 0.20),
    "sonnet-4-6": (3.0, 15.0, 0.30),
    "haiku-5-5": (0.10, 0.50, 0.01),
    "haiku-4-5": (1.0, 5.0, 0.10),
}
LONG_PROMPT_PRICES = {"haiku-5-5": (0.50, 2.50, 0.05)}
DATE_SUFFIX = re.compile(r"-\d{8}$")
CONTEXT_SUFFIX = re.compile(r"\[[^\]]*\]$")


def model_key(model):
    """`claude-opus-5-5[1m]` and `claude-haiku-4-5-20251001` become `opus-5-5` and `haiku-4-5`."""
    name = CONTEXT_SUFFIX.sub("", str(model or "")).removeprefix("claude-")
    return DATE_SUFFIX.sub("", name)


def usage_counts(usage):
    """Tokens of one reply by kind: input, cache read, cache write (5 minute and 1 hour) and output."""
    write = usage.get("cache_creation_input_tokens") or 0
    split = usage.get("cache_creation") if isinstance(usage.get("cache_creation"), dict) else {}
    write_1h = split.get("ephemeral_1h_input_tokens") or 0
    return {
        "input": usage.get("input_tokens") or 0,
        "cacheRead": usage.get("cache_read_input_tokens") or 0,
        "cacheWrite5m": max(write - write_1h, 0),
        "cacheWrite1h": write_1h,
        "output": usage.get("output_tokens") or 0,
    }


def price_row(key, counts):
    prompt = counts["input"] + counts["cacheRead"] + counts["cacheWrite5m"] + counts["cacheWrite1h"]
    if key in LONG_PROMPT_PRICES and prompt > HAIKU_LONG_PROMPT:
        return LONG_PROMPT_PRICES[key]
    return PRICES.get(key)


def reply_cost(model, usage):
    """Dollars for one reply, or None for a model without a known price."""
    counts = usage_counts(usage)
    row = price_row(model_key(model), counts)
    if row is None:
        return None
    input_price, output_price, read_price = row
    dollars = (
        counts["input"] * input_price
        + counts["cacheRead"] * read_price
        + counts["cacheWrite5m"] * input_price * CACHE_WRITE_5M
        + counts["cacheWrite1h"] * input_price * CACHE_WRITE_1H
        + counts["output"] * output_price
    ) / MILLION
    return dollars * FAST_FACTOR if usage.get("speed") == "fast" else dollars
