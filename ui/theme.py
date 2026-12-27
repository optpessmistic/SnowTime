"""Shared SnowTime visual theme for NiceGUI pages.

The module intentionally contains no page state.  Calling :func:`apply_theme`
from a page applies the same palette, responsive utility classes, accessibility
focus treatment, and reduced-motion behaviour to local and online play.
"""

from __future__ import annotations

import json
from pathlib import Path

from nicegui import app, ui

THEME_COLORS = {
    "primary": "#18625F",
    "secondary": "#22546A",
    "accent": "#7C3AED",
    "dark": "#0B2238",
    "positive": "#0F9F77",
    "negative": "#BE3455",
    "info": "#0284C7",
    "warning": "#B45309",
}

_LANG_TAGS = {
    "zh": "zh-CN",
    "zh-cn": "zh-CN",
    "en": "en",
    "en-us": "en",
    "en-gb": "en",
}

_UI_DIR = Path(__file__).resolve().parent
app.add_static_files("/artwork", _UI_DIR / "artwork")


def _html_lang(lang: str) -> str:
    """Return a safe BCP 47 language tag supported by the interface."""

    return _LANG_TAGS.get(lang.strip().lower(), "zh-CN")


def current_language() -> str:
    """Return the current user's supported interface language."""

    lang = app.storage.user.get("lang", "zh")
    return "en" if str(lang).lower().startswith("en") else "zh"


def apply_theme(lang: str = "zh") -> str:
    """Apply the shared visual theme and return the active HTML language tag.

    ``ui.add_css`` and ``ui.add_head_html`` are page-scoped in NiceGUI, so this
    function is safe to call once near the beginning of every page builder.
    """

    html_lang = _html_lang(lang)
    ui.colors(**THEME_COLORS)
    ui.add_css(_UI_DIR / "theme.css")
    encoded_lang = json.dumps(html_lang)
    ui.add_head_html(
        '<meta name="theme-color" content="#0B2238">'
        '<meta name="color-scheme" content="dark light">'
        f"<script>document.documentElement.lang = {encoded_lang};</script>"
    )
    return html_lang


__all__ = ["THEME_COLORS", "apply_theme", "current_language"]
