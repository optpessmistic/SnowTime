"""SnowTime NiceGUI 前端：主菜单、人机对局与联机页面入口。

Run:  uv run python -m ui.app
Open: http://localhost:8080
"""

from __future__ import annotations

import asyncio
import logging
import random as _random

from nicegui import app, ui

from ai import DIFFICULTIES
from engine import (
    BattleScored,
    BonusAdvanced,
    Card,
    CardKind,
    CardsRevealed,
    CommitCard,
    EnergyScored,
    FruitScored,
    FruitSpawned,
    IllegalAction,
    PeekReplace,
    PeekReplaced,
    Phase,
    PlayerKnocked,
    RecoverPick,
    RecoverTaken,
    ScoreAdvanced,
    WipeScored,
)
from ui.components import _sorted_hand, board_svg
from ui.config import load_server_settings
from ui.i18n import card_name, describe_event
from ui.i18n import t as _t
from ui.playback import group_playback_events, playback_delay
from ui.session import GameSession
from ui.theme import apply_theme, current_language
from ui.widgets import hand_controls, rules_button, score_row

GAIN_EVENTS = (BattleScored, FruitScored, EnergyScored, WipeScored, BonusAdvanced)
LOGGER = logging.getLogger(__name__)


def cur_lang() -> str:
    """Backward-compatible alias used by external imports."""

    return current_language()


@app.get("/healthz", include_in_schema=False)
def health_check() -> dict[str, str]:
    """Keep platform probes independent of player sessions and WebSockets."""
    return {"status": "ok"}


@ui.page("/")
def menu_page() -> None:
    lang = cur_lang()
    apply_theme(lang)

    def T(key: str, **kw) -> str:
        return _t(lang, key, **kw)

    def switch_lang() -> None:
        app.storage.user["lang"] = "en" if lang == "zh" else "zh"
        ui.navigate.reload()

    with ui.element("section").classes("snow-home"):
        with ui.row().classes("snow-nav"):
            rules_button(lang)
            ui.button(T("language"), icon="language", on_click=switch_lang).props(
                "flat no-caps color=white"
            ).classes("snow-glass")
        with ui.column().classes("snow-menu items-center"):
            with ui.column().classes("snow-brand items-center"):
                with ui.row().classes("snow-kicker"):
                    ui.icon("ac_unit")
                    ui.label("SNOWTIME" if lang == "zh" else "雪 之 时")
                    ui.icon("ac_unit")
                ui.label(T("title")).classes("snow-title").props("role=heading aria-level=1")
                ui.label(T("eyebrow")).classes("snow-tagline")
            with ui.column().classes("snow-settings"):
                with ui.row().classes("snow-setting"):
                    ui.label(T("players"))
                    players = (
                        ui.toggle([3, 4, 5], value=3)
                        .props("spread unelevated toggle-color=transparent")
                        .classes("snow-toggle")
                    )

                def update_difficulty_hint(event) -> None:
                    difficulty_hint.text = T(f"{event.value}_hint")

                with ui.row().classes("snow-setting"):
                    ui.label(T("difficulty"))
                    difficulty = (
                        ui.toggle(
                            {level: T(level) for level in DIFFICULTIES},
                            value="normal",
                            on_change=update_difficulty_hint,
                        )
                        .props("spread unelevated toggle-color=transparent no-caps")
                        .classes("snow-toggle")
                    )
                difficulty_hint = ui.label(T("normal_hint")).classes("snow-difficulty-hint")
                ui.button(
                    T("start"),
                    icon="play_arrow",
                    color=None,
                    on_click=lambda: ui.navigate.to(
                        f"/game?players={players.value}&difficulty={difficulty.value}"
                        f"&seed={_random.randrange(1_000_000)}"
                    ),
                ).props("unelevated no-caps").classes("snow-start")
                ui.button(
                    T("online_play"),
                    icon="groups",
                    on_click=lambda: ui.navigate.to("/online"),
                ).props("outline no-caps color=white").classes("snow-online")


@ui.page("/game")
def game_page(players: int = 3, difficulty: str = "normal", seed: int = 0) -> None:
    lang = cur_lang()
    apply_theme(lang)

    def T(key: str, **kw) -> str:
        return _t(lang, key, **kw)

    if players not in (3, 4, 5):
        players = 3
    if difficulty not in DIFFICULTIES:
        difficulty = "normal"

    session = GameSession(players, difficulty, seed=seed)
    cfg = session.state.config
    names = {
        pid: (T("you") if pid == 0 else T("ai", pid=pid, diff=T(difficulty)))
        for pid in range(players)
    }
    # 弹窗回调在对话框的 slot 上下文里执行；对话框关闭后 ui.notify 等 API 会
    # 找不到 client。回放统一在页面 client 上下文里跑，避免"parent deleted"。
    client = ui.context.client

    # 视图模型：事件回放期间的棋盘快照（与已跑完的引擎状态解耦）
    fruits = {b.height: b.fruit for b in session.state.branches}
    positions: dict[int, int] = {}
    revealed: dict[int, Card] = {}
    scores = {pid: 0 for pid in range(players)}
    view = {"round": 1, "busy": False}

    def apply_event(e) -> None:
        match e:
            case FruitSpawned():
                revealed.clear()
                positions.clear()
                view["round"] += 1
                for lv in e.placed:
                    fruits[lv] += 1
            case CardsRevealed():
                revealed.update({p.pid: p.card for p in e.plays})
                positions.clear()
                positions.update(
                    {p.pid: p.card.value for p in e.plays if p.card.kind is CardKind.NUMBER}
                )
            case PeekReplaced():
                revealed[e.pid] = e.card
                if e.card.kind is CardKind.NUMBER:
                    positions[e.pid] = e.card.value
                else:
                    positions.pop(e.pid, None)
            case PlayerKnocked():
                positions.pop(e.pid, None)
            case FruitScored():
                fruits[e.height] = 0
            case ScoreAdvanced():
                scores[e.pid] = e.to

    # ---------------- 布局 ----------------
    with ui.column().classes("snow-page snow-table items-center"):
        with ui.row().classes("snow-shell snow-toolbar"):
            ui.button(
                icon="arrow_back",
                on_click=lambda: ui.navigate.to("/"),
            ).props(f'flat round color=white aria-label="{T("back_menu")}"').classes("snow-glass")
            round_label = ui.label(T("round", n=1)).classes("snow-heading text-2xl font-bold")
            rules_button(lang)

        with ui.element("section").classes("snow-shell snow-game-grid"):
            with ui.column().classes("snow-board-panel"):
                board = ui.html(
                    board_svg(
                        fruits,
                        positions,
                        viewer_pid=0,
                        lang=lang,
                        player_labels=names,
                    )
                ).classes("snow-board-wrap")

            with ui.card().classes("snow-panel snow-side-panel w-full gap-2 p-4"):
                ui.label(T("score_panel", track=cfg.track_length)).classes(
                    "font-bold text-slate-800"
                )

                @ui.refreshable
                def score_rows() -> None:
                    for pid in range(players):
                        score_row(
                            pid,
                            names[pid],
                            scores[pid],
                            cfg.track_length,
                            shown=revealed.get(pid),
                            lang=lang,
                        )

                score_rows()
                ui.separator()
                with ui.expansion(T("log"), icon="history").classes("w-full text-slate-700"):
                    log_box = ui.log(max_lines=300).classes("snow-log w-full text-xs")

            with ui.column().classes("snow-action-tray items-center gap-2"):
                status_row = (
                    ui.row()
                    .classes("snow-status w-full justify-center")
                    .props("role=status aria-live=polite")
                )
                with status_row:
                    status_spinner = ui.spinner("dots", size="1.25rem")
                    status_label = ui.label(T("status_your_turn")).classes("font-semibold")
                status_spinner.set_visibility(False)
                hand_area = ui.column().classes("snow-hand")
                discard_label = ui.label().classes("snow-muted text-xs text-center")

    def set_status_text(text: str, *, active: bool = False) -> None:
        status_label.text = text
        status_spinner.set_visibility(active)

    def set_status(key: str, *, active: bool = False) -> None:
        set_status_text(T(key), active=active)

    def restore_status() -> None:
        """回放结束后按真实阶段恢复提示，避免终局短暂显示“轮到你”。"""

        if session.game_over:
            set_status("game_over")
        elif session.state.phase is Phase.PEEK_PICK:
            set_status("peek_title")
        elif session.state.phase is Phase.RECOVER_PICK:
            set_status_text(T("recover_title", limit=cfg.recover_max_cards))
        else:
            set_status("status_your_turn")

    def render_hand() -> None:
        hand_area.clear()
        me = next(p for p in session.state.players if p.pid == 0)
        actions = [
            action
            for action in session.human_actions()
            if isinstance(action, (CommitCard, PeekReplace))
        ]
        with hand_area:
            hand_controls(lang, me.hand, actions, fruits, do_submit, busy=view["busy"])
        discard = _sorted_hand(me.discard)
        discard_label.text = (
            f"{T('your_discard')}: " + " ".join(str(card.value) for card in discard)
            if discard
            else ""
        )

    def refresh_all() -> None:
        board.content = board_svg(
            fruits,
            positions,
            viewer_pid=0,
            lang=lang,
            player_labels=names,
        )
        round_label.text = T("round", n=view["round"])
        score_rows.refresh()

    def playback_status(step, lines: list[str]) -> str:
        """为 aria-live 状态栏生成一条简短的阶段摘要。"""

        visible = [event for event in step if not isinstance(event, ScoreAdvanced)]
        if not visible:
            return T("status_resolving")
        first = visible[0]
        if isinstance(first, CardsRevealed):
            return " · ".join(
                f"P{p.pid + 1} {p.card.value or card_name(p.card, lang)}" for p in first.plays
            )
        if isinstance(first, PlayerKnocked) and len(visible) > 1:
            return T("status_multi_knock", n=len(visible))
        if isinstance(first, (BattleScored, WipeScored, BonusAdvanced)) and len(visible) > 1:
            return T("status_multi_score", n=len(visible))
        if isinstance(first, PeekReplaced) and len(visible) > 1:
            return T("status_multi_peek", n=len(visible))
        if isinstance(first, RecoverTaken) and len(visible) > 1:
            return T("status_multi_recover", n=len(visible))
        return lines[0] if lines else T("status_resolving")

    async def playback(events) -> None:
        for step in group_playback_events(events):
            lines: list[str] = []
            for event in step:
                apply_event(event)
                line = describe_event(event, lang, names)
                if line:
                    lines.append(line)
                    log_box.push(line)
                if line and isinstance(event, GAIN_EVENTS) and event.pid == 0:
                    ui.notify(line, type="positive", position="top")
            set_status_text(playback_status(step, lines), active=True)
            refresh_all()
            await asyncio.sleep(playback_delay(step))

    async def do_submit(action) -> None:
        with client:  # 页面上下文，见上方 client 注释
            if view["busy"] or session.game_over:
                return
            view["busy"] = True
            set_status("status_ai_thinking", active=True)
            render_hand()
            completed = False
            try:
                # Hard AI 的推演会占用数百毫秒；移出 NiceGUI 事件循环，避免
                # 单机对局冻结同一进程中的所有联机页面。
                events = await asyncio.to_thread(session.submit, action)
                set_status("status_resolving", active=True)
                await playback(events)
                completed = True
            except IllegalAction:
                ui.notify(T("illegal"), type="warning")
            except Exception:  # noqa: BLE001 — UI 必须从 AI/回放异常中恢复
                LOGGER.exception("单机对局提交或回放失败")
                ui.notify(T("unexpected"), type="negative")
            finally:
                view["busy"] = False
                render_hand()
                restore_status()
            if completed:
                await maybe_prompt()

    async def maybe_prompt() -> None:
        if session.game_over:
            show_game_over()
            return
        if not session.human_actions():
            return
        if session.state.phase is Phase.RECOVER_PICK:
            open_recover_dialog()

    def open_recover_dialog() -> None:
        me = next(p for p in session.state.players if p.pid == 0)
        limit = cfg.recover_max_cards
        must_all = len(me.discard) == len(cfg.number_card_values)
        chips: list = []
        with (
            ui.dialog().props("persistent") as dialog,
            ui.card().classes("snow-panel snow-panel--strong items-center gap-3 p-5"),
        ):
            ui.label(T("recover_title", limit=limit)).classes("font-bold text-slate-800")
            if must_all:
                ui.label(T("recover_all_hint")).classes("text-xs text-orange-700")
            elif not me.discard:
                ui.label(T("recover_empty")).classes("snow-muted text-xs")
            with ui.row().classes("gap-1 justify-center"):
                for card in _sorted_hand(me.discard):
                    chip = ui.chip(
                        str(card.value),
                        selectable=True,
                        selected=must_all,
                        color="positive",
                    )
                    if must_all:
                        chip.disable()
                    chips.append((chip, card))

            async def confirm() -> None:
                picked = tuple(c for chip, c in chips if chip.selected)
                if not must_all and len(picked) > limit:
                    ui.notify(T("illegal"), type="warning")
                    return
                dialog.close()
                await do_submit(RecoverPick(pid=0, cards=picked))
                dialog.delete()

            ui.button(T("confirm"), on_click=confirm).props("color=primary")
        dialog.open()

    def show_game_over() -> None:
        winners = session.state.winner_pids
        with (
            ui.dialog().props("persistent") as dialog,
            ui.card().classes("snow-panel snow-panel--strong items-center gap-3 p-6"),
        ):
            ui.icon("emoji_events", size="3rem").classes("text-amber-500")
            ui.label(T("game_over")).classes("text-xl font-bold")
            if 0 in winners:
                ui.label(T("you_win")).classes("text-lg")
            else:
                sep = "、" if lang == "zh" else ", "
                ui.label(T("you_lose", names=sep.join(names[p] for p in winners)))
            with ui.row():
                ui.button(
                    T("play_again"),
                    on_click=lambda: ui.navigate.to(
                        f"/game?players={players}&difficulty={difficulty}"
                        f"&seed={_random.randrange(1_000_000)}"
                    ),
                ).props("color=primary")
                ui.button(T("back_menu"), on_click=lambda: ui.navigate.to("/")).props("flat")
        dialog.open()

    render_hand()
    initial = " · ".join(
        T("preview_level", level=h, count=n) for h, n in sorted(fruits.items()) if n
    )
    if initial:
        log_box.push(f"{T('initial_fruit')}  {initial}")


# 放在文件末尾，确保主页面注册完成后再注册联机路由。
from ui import online as _online_pages  # noqa: E402,F401

if __name__ in {"__main__", "__mp_main__"}:
    settings = load_server_settings()
    ui.run(
        title="SnowTime · 雪之时",
        host=settings.host,
        port=settings.port,
        workers=1,  # 房间、座位令牌与在线状态都在单个进程中
        reload=False,
        show=False,
        reconnect_timeout=settings.reconnect_timeout,
        storage_secret=settings.storage_secret,
        session_middleware_kwargs={
            "https_only": settings.secure_cookies,
            "same_site": "lax",
        },
    )
