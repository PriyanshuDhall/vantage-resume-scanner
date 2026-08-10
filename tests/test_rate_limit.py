from vantage.rate_limit import RateLimiter


def test_allows_up_to_limit():
    rl = RateLimiter(max_requests=3, window_seconds=60)
    assert rl.allow("a") is True
    assert rl.allow("a") is True
    assert rl.allow("a") is True
    assert rl.allow("a") is False


def test_keys_are_independent():
    rl = RateLimiter(max_requests=1, window_seconds=60)
    assert rl.allow("a") is True
    assert rl.allow("b") is True
    assert rl.allow("a") is False


def test_reset_clears_bucket():
    rl = RateLimiter(max_requests=1, window_seconds=60)
    assert rl.allow("a") is True
    assert rl.allow("a") is False
    rl.reset("a")
    assert rl.allow("a") is True


def test_remaining():
    rl = RateLimiter(max_requests=2, window_seconds=60)
    assert rl.remaining("a") == 2
    rl.allow("a")
    assert rl.remaining("a") == 1


def test_invalid_config_raises():
    import pytest
    with pytest.raises(ValueError):
        RateLimiter(max_requests=0, window_seconds=60)
