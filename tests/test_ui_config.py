"""Security-sensitive runtime configuration tests."""

import pytest

from ui.config import load_server_settings


def test_development_uses_random_secret_instead_of_known_default():
    first = load_server_settings({})
    second = load_server_settings({})

    assert len(first.storage_secret) >= 32
    assert first.storage_secret != second.storage_secret
    assert first.port == 8080
    assert first.secure_cookies is False


def test_explicit_server_settings_are_parsed():
    settings = load_server_settings(
        {
            "HOST": "127.0.0.1",
            "PORT": "9000",
            "SNOWTIME_STORAGE_SECRET": "x" * 32,
            "SNOWTIME_SECURE_COOKIES": "yes",
            "SNOWTIME_RECONNECT_TIMEOUT": "30",
        }
    )

    assert settings.host == "127.0.0.1"
    assert settings.port == 9000
    assert settings.storage_secret == "x" * 32
    assert settings.secure_cookies is True
    assert settings.reconnect_timeout == 30


def test_production_requires_secret_and_secure_cookie():
    with pytest.raises(RuntimeError, match="SNOWTIME_STORAGE_SECRET"):
        load_server_settings({"SNOWTIME_ENV": "production"})

    with pytest.raises(RuntimeError, match="SNOWTIME_SECURE_COOKIES"):
        load_server_settings(
            {
                "SNOWTIME_ENV": "production",
                "SNOWTIME_STORAGE_SECRET": "x" * 32,
                "SNOWTIME_SECURE_COOKIES": "false",
            }
        )


@pytest.mark.parametrize(
    ("environ", "message"),
    [
        ({"PORT": "not-a-number"}, "PORT"),
        ({"PORT": "70000"}, "PORT"),
        ({"SNOWTIME_ENV": "prd"}, "SNOWTIME_ENV"),
        ({"SNOWTIME_STORAGE_SECRET": "too-short"}, "至少"),
        ({"SNOWTIME_STORAGE_SECRET": " " * 32}, "空白"),
        ({"SNOWTIME_SECURE_COOKIES": "sometimes"}, "SNOWTIME_SECURE_COOKIES"),
        ({"SNOWTIME_RECONNECT_TIMEOUT": "0"}, "SNOWTIME_RECONNECT_TIMEOUT"),
    ],
)
def test_invalid_server_settings_fail_fast(environ, message):
    with pytest.raises(RuntimeError, match=message):
        load_server_settings(environ)
