import pytest

from hub_for_claude.workflows.prices import model_key, reply_cost, usage_counts


def test_model_key_drops_prefix_date_and_context_mark():
    assert model_key("claude-opus-5-5[1m]") == "opus-5-5"
    assert model_key("claude-haiku-4-5-20251001") == "haiku-4-5"
    assert model_key(None) == ""


def test_usage_counts_split_the_cache_write_by_lifetime():
    usage = {"cache_creation_input_tokens": 300, "cache_creation": {"ephemeral_1h_input_tokens": 100}}
    counts = usage_counts(usage)
    assert counts["cacheWrite5m"] == 200
    assert counts["cacheWrite1h"] == 100


def test_reply_cost_uses_input_output_cache_read_and_cache_write_prices():
    usage = {
        "input_tokens": 1_000_000,
        "output_tokens": 1_000_000,
        "cache_read_input_tokens": 1_000_000,
        "cache_creation_input_tokens": 1_000_000,
    }
    assert reply_cost("claude-opus-5-5", usage) == pytest.approx(4 + 20 + 0.20 + 4 * 1.25)


def test_a_one_hour_cache_write_costs_two_times_input():
    usage = {"cache_creation_input_tokens": 1_000_000, "cache_creation": {"ephemeral_1h_input_tokens": 1_000_000}}
    assert reply_cost("claude-sonnet-5-5", usage) == pytest.approx(4.0)


def test_fast_mode_doubles_the_price():
    assert reply_cost("claude-opus-5-5", {"output_tokens": 1_000_000, "speed": "fast"}) == pytest.approx(40.0)


def test_haiku_5_5_costs_more_above_100k_prompt_tokens():
    assert reply_cost("claude-haiku-5-5", {"input_tokens": 100_000}) == pytest.approx(0.01)
    assert reply_cost("claude-haiku-5-5", {"input_tokens": 200_000}) == pytest.approx(0.10)


def test_an_unknown_model_has_no_price():
    assert reply_cost("claude-unknown-9", {"output_tokens": 10}) is None
