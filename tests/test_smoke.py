"""Sanity tests for the project skeleton."""

import importlib


def test_packages_importable():
    """All top-level packages can be imported (verifies layout + pythonpath)."""
    for name in ("engine", "ai", "server", "ui", "ui.app", "ui.online"):
        importlib.import_module(name)
