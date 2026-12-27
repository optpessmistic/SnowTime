"""Pure, reusable visual helpers shared by local and online NiceGUI pages."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from hashlib import sha1
from html import escape
from typing import TYPE_CHECKING

from engine import Card, CardKind

if TYPE_CHECKING:
    from ui.playback import RoundFrame

# Dark enough for small white marker text, and distinguishable beyond hue by
# the permanent P1..P5 labels rendered on every pawn.
COLORS = ("#BE3455", "#2563EB", "#0F766E", "#B45309", "#7C3AED")

# Keep the tuple shape used by the existing pages: (CSS classes, face glyph).
SPECIAL_STYLE: dict[CardKind, tuple[str, str]] = {
    CardKind.WIPE: (
        "snow-card--wipe",
        "❄",
    ),
    CardKind.PEEK: (
        "snow-card--peek",
        "◉",
    ),
    CardKind.RECOVER: (
        "snow-card--recover",
        "✚",
    ),
}

# Branch surfaces in pine.webp's native 1122 × 1402 coordinate system, low to high.
_BRANCH_Y = (1140, 945, 796, 642, 490, 325, 169)


def _sorted_hand(cards: Iterable[Card]) -> list[Card]:
    """Return cards in the established UI order without mutating the input."""

    return sorted(
        cards,
        key=lambda card: (
            card.kind is not CardKind.NUMBER,
            card.value or 0,
            card.kind.value,
        ),
    )


def card_face(card: Card) -> tuple[str, str]:
    """Return the compatible ``(CSS classes, face text)`` representation."""

    if card.kind is CardKind.NUMBER:
        return (
            "snow-card--number",
            str(card.value),
        )
    return SPECIAL_STYLE[card.kind]


def _player_color(pid: int) -> str:
    return COLORS[pid % len(COLORS)]


def _player_name(pid: int, labels: Mapping[int, str] | None) -> str:
    if labels is not None and pid in labels:
        return labels[pid]
    return f"P{pid + 1}"


def _board_description(
    fruits: Mapping[int, int],
    positions: Mapping[int, int],
    *,
    lang: str,
    player_labels: Mapping[int, str] | None,
) -> str:
    fruit_rows = [(level, max(0, int(count))) for level, count in sorted(fruits.items())]
    fruit_rows = [(level, count) for level, count in fruit_rows if count]
    player_rows = sorted(positions.items())
    if lang == "en":
        fruit_text = (
            ", ".join(f"level {level}: {count} fruit" for level, count in fruit_rows)
            if fruit_rows
            else "no fruit on the tree"
        )
        player_text = (
            ", ".join(
                f"{_player_name(pid, player_labels)} on level {level}" for pid, level in player_rows
            )
            if player_rows
            else "no revealed players on the tree"
        )
        return f"Board state: {fruit_text}; {player_text}."

    fruit_text = (
        "，".join(f"{level} 层 {count} 个果实" for level, count in fruit_rows)
        if fruit_rows
        else "树上没有果实"
    )
    player_text = (
        "，".join(
            f"{_player_name(pid, player_labels)} 位于 {level} 层" for pid, level in player_rows
        )
        if player_rows
        else "树上没有已亮牌玩家"
    )
    return f"棋盘状态：{fruit_text}；{player_text}。"


def board_svg(
    fruits: dict[int, int],
    positions: dict[int, int],
    *,
    viewer_pid: int = 0,
    lang: str = "zh",
    title: str | None = None,
    desc: str | None = None,
    player_labels: Mapping[int, str] | None = None,
    frame: RoundFrame | None = None,
) -> str:
    """Overlay live, accessible game pieces on the illustrated seven-branch tree."""
    language = "en" if lang.lower().startswith("en") else "zh"
    title_text = title or ("SnowTime game board" if language == "en" else "雪之时棋盘")
    desc_text = desc or _board_description(
        fruits,
        positions,
        lang=language,
        player_labels=player_labels,
    )
    key = sha1(f"{title_text}:{desc_text}".encode()).hexdigest()[:10]
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1122 1402" '
        f'class="snow-board-svg" role="img" aria-labelledby="t{key} d{key}" '
        'text-anchor="middle" font-family="Verdana, sans-serif" font-weight="bold">',
        f'<title id="t{key}">{escape(title_text)}</title>',
        f'<desc id="d{key}">{escape(desc_text)}</desc>',
    ]
    if frame:
        # Keep departing pieces for just their exit animation. The accessible
        # board description above already reflects the new logical position.
        positions = positions | frame.falling
        fruits = fruits | frame.harvesting
    for level, y in enumerate(_BRANCH_Y, 1):
        x = 88 if level % 2 else 1034
        center = 335 if level % 2 else 787
        parts.extend(
            (
                f'<g class="snow-level-{level}" transform="translate(0 {y})">',
                f'<g transform="translate({x} 20)" class="snow-medallion">',
                '<circle r="62" fill="#102e47" stroke="#ffebbb" stroke-width="6"/>',
                '<circle r="51" fill="none" stroke="#c0aa7f" stroke-width="2"/>',
                f'<text y="26" fill="#fff3d7" font-family="Georgia, serif" '
                f'font-size="80">{level}</text></g>',
            )
        )
        occupants = sorted(pid for pid, height in positions.items() if height == level)
        count = max(0, int(fruits.get(level, 0)))
        if count:
            effect = ""
            if frame and level in frame.harvesting:
                effect = "snow-harvest"
            elif frame and level in frame.spawning:
                effect = "snow-sprout"
            if effect:
                parts.append(f'<g class="{effect}">')
            # Keep fruit below occupied branches; high counts use a compact counter.
            fy = 64 if occupants else -29
            shown = count if count <= 3 else 1
            for index in range(shown):
                fx = center + (index - (shown - 1) / 2) * 90 - (56 if count > 3 else 0)
                parts.append(
                    f'<g class="snow-berry" transform="translate({fx} {fy})">'
                    '<path d="M0 -26 Q-8 -64 36 -60 Q31 -30 0 -26" '
                    'fill="#488250" stroke="#f6f8ce" stroke-width="5"/>'
                    '<circle r="39" fill="#b82132" stroke="#fff4d5" stroke-width="6"/>'
                    '<circle cx="-4" cy="-6" r="30" fill="#ef443c"/>'
                    '<ellipse cx="-14" cy="-14" rx="10" ry="7" fill="#fff4cf"/></g>'
                )
            if count > 3:
                parts.append(
                    f'<text x="{center + 65}" y="{fy + 24}" font-size="65" fill="#fff8e2" '
                    f'stroke="#122f44" stroke-width="20" paint-order="stroke">×{count}</text>'
                )
            if effect:
                parts.append("</g>")
        for index, pid in enumerate(occupants):
            px = center + (index - (len(occupants) - 1) / 2) * 84
            label = escape(_player_name(pid, player_labels))
            rim = "#ffd079" if pid == viewer_pid else "#f2fbff"
            motion = ""
            if frame and pid in frame.falling:
                motion = "snow-fall"
            elif frame and pid in frame.arriving:
                motion = "snow-land"
            if motion:
                parts.append(f'<g class="{motion}">')
            parts.append(
                f'<g role="group" aria-label="{label}" transform="translate({px} -54)" '
                f'class="snow-pawn"><title>{label}</title>'
                f'<circle r="39" stroke="{rim}" stroke-width="6" fill="{_player_color(pid)}"/>'
                f'<text y="14" fill="white" font-size="40">P{pid + 1}</text></g>'
            )
            if motion:
                parts.append("</g>")
            if frame and frame.gains.get(pid):
                parts.append(
                    f'<g class="snow-rise"><text x="{px}" y="-119" font-size="64" '
                    f'fill="#fff2a3" stroke="#152e47" stroke-width="14" paint-order="stroke">'
                    f"+{frame.gains[pid]}</text></g>"
                )
        parts.append("</g>")
    return "".join(parts) + "</svg>"
