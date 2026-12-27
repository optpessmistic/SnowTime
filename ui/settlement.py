"""A client-local replay of a completed, public round. Never delays the room engine."""

import asyncio

from nicegui import ui

from engine import (
    BattleScored,
    BonusAdvanced,
    CardsRevealed,
    EnergyScored,
    Event,
    FruitScored,
    FruitSpawned,
    GameEnded,
    PeekReplaced,
    PlayerKnocked,
    RecoverTaken,
    WipeScored,
)
from server import PlayerView
from ui.components import COLORS, board_svg
from ui.i18n import card_name, describe_event, t
from ui.playback import RoundFrame, group_playback_events, playback_delay
from ui.widgets import score_row

_STAGES = {
    CardsRevealed: ("style", "同时亮牌", "Reveal"),
    PeekReplaced: ("visibility", "观察者换牌", "Observer"),
    RecoverTaken: ("healing", "治疗师取牌", "Healer"),
    PlayerKnocked: ("south", "坠落", "Knockdown"),
    WipeScored: ("ac_unit", "暴风雪得分", "Blizzard points"),
    BattleScored: ("bolt", "战斗得分", "Battle points"),
    FruitScored: ("spa", "采摘果实", "Harvest"),
    EnergyScored: ("bolt", "能量得分", "Energy"),
    BonusAdvanced: ("stars", "奖励格", "Bonus"),
    FruitSpawned: ("eco", "新果实", "New fruit"),
    GameEnded: ("emoji_events", "比赛结束", "Game over"),
}


async def play_round(
    parent: ui.column,
    before: PlayerView,
    events: tuple[Event, ...],
    names: dict[int, str],
    lang: str,
) -> None:
    """Mount in a temporary slot, updating just the board, scores and cue for each beat."""
    steps = group_playback_events(events)
    frame = RoundFrame.before(before)
    skip = asyncio.Event()
    zh = lang == "zh"
    labels = {pid: f"P{pid + 1} {name}" for pid, name in names.items()}
    with parent, ui.element("section").classes("snow-game-grid snow-replay"):
        with ui.column().classes("snow-board-panel"):
            ui.label(t(lang, "round", n=before.round_no)).classes("snow-heading font-bold text-lg")
            board = ui.html().classes("snow-board-wrap")
        with ui.card().classes("snow-panel snow-side-panel w-full gap-2 p-4"):
            ui.label(t(lang, "score_panel", track=before.track_length)).classes("font-bold")
            scores = ui.column().classes("w-full gap-1")
        with ui.column().classes("snow-action-tray items-center gap-2"):
            with ui.row().classes("w-full justify-between items-center flex-nowrap"):
                progress = ui.label().classes("snow-step-count")
                ui.button(
                    "跳过动画" if zh else "Skip replay",
                    icon="skip_next",
                    on_click=skip.set,
                ).props("flat dense no-caps color=secondary")
            meter = ui.linear_progress(value=0, show_value=False, size="4px").props("rounded")
            cue = ui.column().classes("w-full").props("role=status aria-live=polite")

    for index, step in enumerate(steps, 1):
        if parent.is_deleted or skip.is_set():
            return
        frame.advance(step)
        board.content = board_svg(
            frame.fruits,
            frame.positions,
            viewer_pid=before.viewer_pid,
            lang=lang,
            player_labels=names,
            frame=frame,
        )
        scores.clear()
        with scores:
            for pid, score in sorted(frame.scores.items()):
                score_row(
                    pid,
                    names[pid],
                    score,
                    before.track_length,
                    shown=frame.cards.get(pid),
                    lang=lang,
                    gain=frame.gains.get(pid, 0),
                )
        progress.text = f"{'回合结算' if zh else 'Round recap'}   {index} / {len(steps)}"
        meter.value = index / len(steps)
        first = step[0]
        icon, title, english = _STAGES.get(type(first), ("stars", "计分", "Score"))
        if isinstance(first, PlayerKnocked) and first.cause == "wipe":
            icon, title, english = "ac_unit", "暴风雪扫落", "Blizzard"
        cue.clear()
        with cue, ui.element("div").classes("snow-cue"):
            with ui.row().classes("snow-cue__title"):
                ui.icon(icon)
                ui.label(title if zh else english)
            if isinstance(first, CardsRevealed):
                with ui.element("div").classes("snow-reveal"):
                    for play in first.plays:
                        with ui.column().classes("snow-mini"):
                            ui.badge(f"P{play.pid + 1}", color=COLORS[play.pid])
                            ui.label(str(play.card.value or card_name(play.card, lang)))
            else:
                for event in step:
                    if line := describe_event(event, lang, labels):
                        ui.label(line).classes("snow-cue__line")
        try:
            await asyncio.wait_for(skip.wait(), timeout=playback_delay(step))
        except TimeoutError:
            pass
