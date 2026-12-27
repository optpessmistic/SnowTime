"""Shared NiceGUI controls for local and multiplayer tables."""

from collections.abc import Callable, Iterable, Mapping

from nicegui import ui

from engine import Card, CardKind, CommitCard, PeekReplace
from ui.components import COLORS, _sorted_hand, card_face
from ui.i18n import card_name, t

Play = CommitCard | PeekReplace
_SPECIAL = {
    CardKind.WIPE: ("ac_unit", "wipe_help"),
    CardKind.PEEK: ("visibility", "peek_help"),
    CardKind.RECOVER: ("healing", "recover_help"),
}


def score_row(
    pid: int,
    name: str,
    score: int,
    target: int,
    *,
    shown: Card | None,
    lang: str,
) -> None:
    color = COLORS[pid % len(COLORS)]
    with ui.element("div").classes("snow-score-row"):
        ui.badge(f"P{pid + 1}", color=color).classes("snow-player")
        ui.label(name).classes("truncate text-sm font-semibold")
        play = card_name(shown, lang) if shown else ""
        ui.label(play).classes("snow-play")
        ui.linear_progress(
            value=min(1, score / target),
            color=color,
            size="8px",
            show_value=False,
        ).props("rounded")
        ui.label(str(score)).classes("snow-points")


def rules_button(lang: str) -> None:
    with ui.dialog() as dialog, ui.card().classes("snow-panel snow-rules"):
        with ui.row().classes("w-full items-center justify-between"):
            ui.label(t(lang, "rules")).classes("text-xl font-bold")
            ui.button(icon="close", on_click=dialog.close).props(
                f'flat round dense aria-label="{t(lang, "cancel")}"'
            )
        ui.markdown(t(lang, "rules_md"))
    ui.button(t(lang, "rules"), icon="menu_book", on_click=dialog.open).props(
        "flat no-caps color=white"
    ).classes("snow-glass")


def hand_controls(
    lang: str,
    hand: Iterable[Card],
    actions: Iterable[Play],
    fruits: Mapping[int, int],
    submit: Callable,
    *,
    busy: bool = False,
) -> None:
    """Keep native button focus when previewing a move. Only confirmation submits."""
    by_card = {action.card: action for action in actions}
    buttons = {}
    selected = None

    def select(card: Card) -> None:
        nonlocal selected
        selected = None if card == selected else card
        for choice, button in buttons.items():
            pressed = choice == selected
            key = "card_selected_aria" if pressed else "card_aria"
            label = t(lang, key, card=card_name(choice, lang))
            button.props(f'aria-pressed="{str(pressed).lower()}" aria-label="{label}"')
        if selected is None:
            hint.text = t(lang, "choose_card")
            confirm.disable()
            return
        if card.kind is CardKind.NUMBER:
            hint.text = t(lang, "preview_level", level=card.value, count=fruits.get(card.value, 0))
        else:
            hint.text = t(lang, _SPECIAL[card.kind][1])
        confirm.enable()

    async def play() -> None:
        if selected is not None and confirm.enabled:
            confirm.disable()
            try:
                await submit(by_card[selected])
            finally:
                if not confirm.is_deleted:
                    confirm.enable()

    with ui.row().classes("snow-card-row"):
        for card in _sorted_hand(hand):
            style, face = card_face(card)
            name = card_name(card, lang)
            label = t(lang, "card_aria", card=name)
            special = _SPECIAL.get(card.kind)
            help_text = t(lang, special[1]) if special else name
            button = (
                ui.element("button")
                .classes(f"snow-card {style}")
                .props(f'type=button aria-pressed="false" aria-label="{label}" title="{help_text}"')
            )
            buttons[card] = button
            with button:
                if special:
                    ui.icon(special[0]).classes("snow-card__icon")
                    ui.label(name).classes("snow-card__name")
                else:
                    button.props(f'data-level="{card.value}"')
                    ui.label(face).classes("snow-card__value")
                    ui.icon("forest").classes("snow-card__forest")
            if busy or card not in by_card:
                button.props("disabled aria-disabled=true")
            else:
                button.on("click", lambda _, c=card: select(c))
    hint = (
        ui.label(t(lang, "waiting" if busy else "choose_card"))
        .classes("snow-hint")
        .props("aria-live=polite")
    )
    replacing = any(isinstance(action, PeekReplace) for action in by_card.values())
    confirm = (
        ui.button(
            t(lang, "confirm_replace" if replacing else "confirm_play"),
            icon="swap_horiz" if replacing else "lock",
            on_click=play,
            color=None,
        )
        .props("unelevated no-caps")
        .classes("snow-confirm")
    )
    confirm.disable()
