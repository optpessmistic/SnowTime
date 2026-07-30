"""NiceGUI 前端（Phase 3 单机版）：主菜单 + 人机对局页。

Run:  uv run python -m ui.app
Open: http://localhost:8080
"""

from __future__ import annotations

import asyncio
import random as _random

from nicegui import app, ui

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
    GameEnded,
    IllegalAction,
    PeekReplace,
    PeekReplaced,
    Phase,
    PlayerKnocked,
    RecoverPick,
    ScoreAdvanced,
    WipeScored,
)
from ui.config import load_server_settings
from ui.i18n import card_name, describe_event
from ui.i18n import t as _t
from ui.session import GameSession

COLORS = ("#e74c3c", "#3498db", "#2ecc71", "#f39c12", "#9b59b6")
SPECIAL_STYLE = {
    CardKind.WIPE: ("bg-purple-100 border-purple-400 text-purple-700", "❄"),
    CardKind.PEEK: ("bg-cyan-100 border-cyan-400 text-cyan-700", "👁"),
    CardKind.RECOVER: ("bg-green-100 border-green-400 text-green-700", "✚"),
}
# 事件回放节奏（秒）
DELAYS = {
    CardsRevealed: 1.0,
    PeekReplaced: 0.8,
    PlayerKnocked: 0.7,
    FruitSpawned: 0.8,
    ScoreAdvanced: 0.05,
    GameEnded: 0.3,
}
GAIN_EVENTS = (BattleScored, FruitScored, EnergyScored, WipeScored, BonusAdvanced)


def cur_lang() -> str:
    return app.storage.user.get("lang", "zh")


def _sorted_hand(cards) -> list[Card]:
    return sorted(cards, key=lambda c: (c.kind is not CardKind.NUMBER, c.value or 0, c.kind))


def board_svg(
    fruits: dict[int, int],
    positions: dict[int, int],
    *,
    viewer_pid: int = 0,
) -> str:
    w, h = 380, 560
    cx = w // 2
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" '
        'style="width:100%;max-width:430px">',
        f'<ellipse cx="{cx}" cy="{h - 18}" rx="172" ry="16" fill="#e3f2fd"/>',
        f'<rect x="{cx - 12}" y="58" width="24" height="{h - 88}" rx="10" fill="#8d6e63"/>',
        f'<circle cx="{cx}" cy="50" r="32" fill="#a5d6a7"/>',
    ]
    for level in range(1, 8):
        y = h - 30 - level * 66
        side = -1 if level % 2 else 1
        tip = cx + side * 150
        parts.append(
            f'<line x1="{cx}" y1="{y}" x2="{tip}" y2="{y}" stroke="#6d4c41" '
            'stroke-width="9" stroke-linecap="round"/>'
        )
        parts.append(f'<circle cx="{tip}" cy="{y}" r="17" fill="#81c784"/>')
        parts.append(
            f'<text x="{tip}" y="{y + 5}" text-anchor="middle" font-size="13" '
            f'fill="white" font-weight="bold">{level}</text>'
        )
        for i in range(fruits.get(level, 0)):
            fx = cx + side * (46 + i * 24)
            parts.append(f'<circle cx="{fx}" cy="{y - 11}" r="7" fill="#ef5350"/>')
            parts.append(
                f'<line x1="{fx}" y1="{y - 17}" x2="{fx + 4}" y2="{y - 22}" '
                'stroke="#4caf50" stroke-width="2"/>'
            )
        here = [pid for pid, lv in positions.items() if lv == level]
        for j, pid in enumerate(here):
            tx = cx + side * (100 - j * 30)
            label = "★" if pid == viewer_pid else str(pid)
            parts.append(
                f'<circle cx="{tx}" cy="{y - 16}" r="13" fill="{COLORS[pid]}" '
                'stroke="white" stroke-width="2"/>'
            )
            parts.append(
                f'<text x="{tx}" y="{y - 11}" text-anchor="middle" font-size="12" '
                f'fill="white" font-weight="bold">{label}</text>'
            )
    parts.append("</svg>")
    return "".join(parts)


@ui.page("/")
def menu_page() -> None:
    lang = cur_lang()

    def T(key: str, **kw) -> str:
        return _t(lang, key, **kw)

    def switch_lang() -> None:
        app.storage.user["lang"] = "en" if lang == "zh" else "zh"
        ui.navigate.reload()

    with ui.column().classes("w-full items-center mt-12 gap-3"):
        ui.label(T("title")).classes("text-3xl font-bold")
        ui.label(T("subtitle")).classes("text-sm text-gray-500")
        with ui.row().classes("items-center gap-6 mt-4"):
            ui.label(T("players"))
            players = ui.toggle([3, 4, 5], value=3)
        with ui.row().classes("items-center gap-6"):
            ui.label(T("difficulty"))
            difficulty = ui.toggle(
                {"easy": T("easy"), "normal": T("normal"), "hard": T("hard")}, value="normal"
            )
        with ui.row().classes("gap-4 mt-2"):
            ui.button(
                T("start"),
                on_click=lambda: ui.navigate.to(
                    f"/game?players={players.value}&difficulty={difficulty.value}"
                    f"&seed={_random.randrange(1_000_000)}"
                ),
            ).props("size=lg color=primary")
            ui.button(
                "联机对战" if lang == "zh" else "Online play",
                on_click=lambda: ui.navigate.to("/online"),
            ).props("size=lg color=secondary")
            ui.button(T("language"), on_click=switch_lang).props("flat")
        with ui.expansion(T("rules"), icon="menu_book").classes("w-[26rem] mt-4"):
            ui.markdown(T("rules_md"))


@ui.page("/game")
def game_page(players: int = 3, difficulty: str = "normal", seed: int = 0) -> None:
    lang = cur_lang()

    def T(key: str, **kw) -> str:
        return _t(lang, key, **kw)

    session = GameSession(players, difficulty, seed=seed)
    cfg = session.state.config
    names = {pid: (T("you") if pid == 0 else f"AI{pid}") for pid in range(players)}
    # 弹窗回调在对话框的 slot 上下文里执行；对话框关闭后 ui.notify 等 API 会
    # 找不到 client。回放统一在页面 client 上下文里跑，避免"parent deleted"。
    client = ui.context.client

    # 视图模型：事件回放期间的棋盘快照（与已跑完的引擎状态解耦）
    fruits = {b.height: b.fruit for b in session.state.branches}
    positions: dict[int, int] = {}
    scores = {pid: 0 for pid in range(players)}
    view = {"round": 1, "busy": False}

    def apply_event(e) -> None:
        match e:
            case FruitSpawned():
                positions.clear()
                view["round"] += 1
                for lv in e.placed:
                    fruits[lv] += 1
            case CardsRevealed():
                positions.clear()
                positions.update(
                    {p.pid: p.card.value for p in e.plays if p.card.kind is CardKind.NUMBER}
                )
            case PeekReplaced():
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
    with ui.row().classes("w-full justify-center gap-8 mt-4 flex-wrap"):
        with ui.column().classes("items-center"):
            round_label = ui.label(T("round", n=1)).classes("text-xl font-semibold")
            board = ui.html(board_svg(fruits, positions))
        with ui.column().classes("w-80 gap-2"):
            ui.label(T("score_panel", track=cfg.track_length)).classes("font-semibold")

            @ui.refreshable
            def score_rows() -> None:
                for pid in range(players):
                    with ui.row().classes("items-center w-full gap-2"):
                        ui.element("div").style(
                            f"width:14px;height:14px;border-radius:7px;background:{COLORS[pid]}"
                        )
                        ui.label(names[pid]).classes("w-16")
                        ui.linear_progress(
                            value=scores[pid] / cfg.track_length, show_value=False
                        ).classes("flex-1")
                        ui.label(str(scores[pid])).classes("w-6 text-right font-mono")

            score_rows()
            ui.label(T("log")).classes("font-semibold mt-2")
            log_box = ui.log(max_lines=300).classes("w-full h-72 text-xs")

    ui.separator().classes("mt-4")
    with ui.column().classes("w-full items-center gap-1"):
        ui.label(T("your_hand")).classes("text-sm text-gray-500")
        hand_row = ui.row().classes("gap-2 justify-center flex-wrap")
        discard_label = ui.label().classes("text-xs text-gray-400")

    def card_face(card: Card) -> tuple[str, str]:
        if card.kind is CardKind.NUMBER:
            return "bg-blue-50 border-blue-400 text-blue-700", str(card.value)
        style, icon = SPECIAL_STYLE[card.kind]
        return style, icon

    def render_hand() -> None:
        hand_row.clear()
        me = next(p for p in session.state.players if p.pid == 0)
        clickable = (
            not view["busy"] and not session.game_over and session.state.phase is Phase.COMMIT
        )
        with hand_row:
            for card in _sorted_hand(me.hand):
                style, text = card_face(card)
                mode = (
                    "cursor-pointer hover:-translate-y-1 transition" if clickable else "opacity-60"
                )
                classes = (
                    f"w-14 h-20 border-2 rounded-lg {style} flex items-center justify-center "
                    f"text-2xl font-bold select-none {mode}"
                )
                el = ui.element("div").classes(classes)
                with el:
                    ui.label(text)
                    if card.kind is not CardKind.NUMBER:
                        ui.label(card_name(card, lang)).classes("text-[10px] -mt-1")
                if clickable:
                    # NiceGUI 会把事件对象传给首个形参，卡牌必须绑在默认参数上
                    el.on("click", lambda e, c=card: do_submit(CommitCard(pid=0, card=c)))
        discard = _sorted_hand(me.discard)
        discard_label.text = (
            f"{T('your_discard')}: " + " ".join(str(c.value) for c in discard) if discard else ""
        )

    def refresh_all() -> None:
        board.content = board_svg(fruits, positions)
        round_label.text = T("round", n=view["round"])
        score_rows.refresh()

    async def playback(events) -> None:
        for e in events:
            apply_event(e)
            line = describe_event(e, lang, names)
            if line:
                log_box.push(line)
            if isinstance(e, GAIN_EVENTS) and e.pid == 0:
                ui.notify(line, type="positive", position="top")
            refresh_all()
            await asyncio.sleep(DELAYS.get(type(e), 0.45))

    async def do_submit(action) -> None:
        with client:  # 页面上下文，见上方 client 注释
            if view["busy"] or session.game_over:
                return
            view["busy"] = True
            render_hand()
            try:
                # Hard AI 的推演会占用数百毫秒；移出 NiceGUI 事件循环，避免
                # 单机对局冻结同一进程中的所有联机页面。
                events = await asyncio.to_thread(session.submit, action)
            except IllegalAction:
                ui.notify(T("illegal"), type="warning")
                view["busy"] = False
                render_hand()
                return
            await playback(events)
            view["busy"] = False
            render_hand()
            await maybe_prompt()

    async def maybe_prompt() -> None:
        if session.game_over:
            show_game_over()
            return
        if not session.human_actions():
            return
        if session.state.phase is Phase.PEEK_PICK:
            open_peek_dialog()
        elif session.state.phase is Phase.RECOVER_PICK:
            open_recover_dialog()

    def open_peek_dialog() -> None:
        me = next(p for p in session.state.players if p.pid == 0)
        with ui.dialog().props("persistent") as dialog, ui.card().classes("items-center"):
            ui.label(T("peek_title")).classes("font-semibold")
            with ui.row().classes("gap-2 justify-center flex-wrap"):
                for card in _sorted_hand(me.hand):
                    style, text = card_face(card)
                    el = ui.element("div").classes(
                        f"w-14 h-20 border-2 rounded-lg {style} flex items-center "
                        "justify-center text-2xl font-bold cursor-pointer select-none"
                    )
                    with el:
                        ui.label(text)

                    async def pick(e=None, c=card) -> None:
                        dialog.close()
                        await do_submit(PeekReplace(pid=0, card=c))
                        dialog.delete()  # 每回合一个弹窗，用完即弃

                    el.on("click", pick)
        dialog.open()

    def open_recover_dialog() -> None:
        me = next(p for p in session.state.players if p.pid == 0)
        limit = cfg.recover_max_cards
        must_all = len(me.discard) == len(cfg.number_card_values)
        chips: list = []
        with ui.dialog().props("persistent") as dialog, ui.card().classes("items-center"):
            ui.label(T("recover_title", limit=limit)).classes("font-semibold")
            if must_all:
                ui.label(T("recover_all_hint")).classes("text-xs text-orange-600")
            elif not me.discard:
                ui.label(T("recover_empty")).classes("text-xs text-gray-500")
            with ui.row().classes("gap-1 justify-center"):
                for card in _sorted_hand(me.discard):
                    chip = ui.chip(
                        str(card.value), selectable=True, selected=must_all, color="green"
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
        with ui.dialog().props("persistent") as dialog, ui.card().classes("items-center gap-3"):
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
    initial = "  ".join(f"{h}:{'🍎' * n}" for h, n in sorted(fruits.items()) if n)
    if initial:
        log_box.push(("初始果实  " if lang == "zh" else "Initial fruit  ") + initial)


# 放在文件末尾：ui.online 反过来要用本模块的 board_svg / COLORS。
# 必须用 `from ... import ... as`，`import ui.online` 会把 nicegui 的 ui 覆盖掉。
from ui import online as _online_pages  # noqa: E402,F401

if __name__ in {"__main__", "__mp_main__"}:
    settings = load_server_settings()
    ui.run(
        title="Snow Tree",
        host=settings.host,
        port=settings.port,
        reload=False,
        show=False,
        reconnect_timeout=settings.reconnect_timeout,
        storage_secret=settings.storage_secret,
        session_middleware_kwargs={
            "https_only": settings.secure_cookies,
            "same_site": "lax",
        },
    )
