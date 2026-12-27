"""SnowTime 联机页面：大厅、房间与服务端权威对局。

传输：复用 NiceGUI 自带的 per-client WebSocket。房间变更时 Room.notify()
触发订阅回调，各客户端各自重绘自己的视角（server.views.project 过滤后的
PlayerView）——服务端权威，客户端拿不到任何隐藏信息。

身份：昵称存 app.storage.user，座位 token 存 app.storage.tab；刷新或掉线后
凭 token 重连回原座位。
"""

from __future__ import annotations

import asyncio

from nicegui import app, background_tasks, ui

from engine import Card, CardKind, Event, IllegalAction, Phase
from server import (
    MAX_NICKNAME_LENGTH,
    ROOM_CODE_LENGTH,
    PlayerView,
    RoomError,
    RoomPhase,
    registry,
)
from ui.chat import mount_room_chat
from ui.components import COLORS, board_svg
from ui.i18n import describe_event
from ui.i18n import t as _t
from ui.online_lifecycle import RoomConnection, same_pending_choice
from ui.settlement import play_round
from ui.theme import apply_theme, current_language
from ui.widgets import hand_controls, observer_notice, score_row


def my_token(code: str) -> str | None:
    """座位令牌存 storage.tab（每标签页独立，刷新保留）。

    用 tab 而非 user：同一浏览器开两个标签页 = 两名玩家，方便本地对练；
    刷新/断线重连仍能凭令牌回到原座位。
    """
    return app.storage.tab.get("tokens", {}).get(code.upper())


def remember_token(code: str, token: str) -> None:
    tokens = dict(app.storage.tab.get("tokens", {}))
    tokens[code.upper()] = token
    app.storage.tab["tokens"] = tokens


@ui.page("/online")
def lobby_page() -> None:
    # Render before the socket opens. Only click handlers access the tab's seat tokens.
    lang = current_language()
    apply_theme(lang)
    nickname = app.storage.user.get("nickname", "")

    def T(key: str, **kw) -> str:
        return _t(lang, key, **kw)

    def create() -> None:
        name = (name_input.value or "").strip() or _t(lang, "default_player")
        app.storage.user["nickname"] = name
        try:
            room, seat = registry.create(name)
        except RoomError as e:
            ui.notify(str(e), type="negative")
            return
        remember_token(room.code, seat.token)
        ui.navigate.to(f"/room/{room.code}")

    def join() -> None:
        name = (name_input.value or "").strip() or _t(lang, "default_player")
        app.storage.user["nickname"] = name
        code = (code_input.value or "").strip().upper()
        try:
            room = registry.get(code)
            existing = my_token(code)
            if existing is None or not any(s.token == existing for s in room.seats):
                _, seat = registry.join(code, name)
                remember_token(code, seat.token)
        except RoomError as e:
            ui.notify(str(e), type="negative")
            return
        ui.navigate.to(f"/room/{code}")

    with ui.column().classes("snow-page items-center gap-5"):
        with ui.column().classes("snow-menu-shell items-center gap-3 pt-8"):
            ui.icon("groups", size="3rem").classes("text-cyan-200")
            ui.label(T("lobby_title")).classes("snow-heading text-4xl font-black")
            ui.label(T("subtitle")).classes("snow-subtitle text-sm")
            with ui.card().classes("snow-panel snow-panel--strong w-full gap-4 p-6 mt-2"):
                name_input = (
                    ui.input(T("nickname"), value=nickname)
                    .classes("w-full")
                    .props(f"maxlength={MAX_NICKNAME_LENGTH} clearable")
                )
                ui.button(
                    T("create_room"),
                    icon="add_circle",
                    on_click=create,
                ).props("size=lg color=primary unelevated").classes("w-full")
                with ui.row().classes("w-full items-center gap-3"):
                    ui.separator().classes("flex-1")
                    ui.label("OR" if lang == "en" else "或").classes("snow-muted text-xs")
                    ui.separator().classes("flex-1")
                code_input = (
                    ui.input(T("room_code"))
                    .classes("w-full font-mono uppercase tracking-[0.25em]")
                    .props(f"maxlength={ROOM_CODE_LENGTH} spellcheck=false autocomplete=off")
                )
                code_input.on("keydown.enter", join)
                ui.button(
                    T("join_room"),
                    icon="login",
                    on_click=join,
                ).props("size=lg color=secondary outline").classes("w-full")
            ui.button(
                T("back_menu"),
                icon="arrow_back",
                on_click=lambda: ui.navigate.to("/"),
            ).props("flat color=white")


@ui.page("/room/{code}")
async def room_page(code: str) -> None:
    lang = current_language()
    apply_theme(lang)
    client = ui.context.client

    def T(key: str, **kw) -> str:
        # A room change can be dispatched from a different player's request context.
        return _t(lang, key, **kw)

    with ui.column().classes("snow-page items-center justify-center") as loading:
        ui.spinner(size="2rem", color="white")
        ui.label(T("connecting_room")).classes("snow-heading text-lg")
    await client.connected()
    # Link previews and interrupted navigations can leave without opening a socket.
    if client.is_deleted or not client.has_socket_connection:
        return
    loading.delete()
    code = code.upper()
    try:
        room = registry.get(code)
    except RoomError as e:
        with ui.column().classes("snow-page items-center pt-16 gap-4"):
            ui.icon("cloud_off", size="3rem").classes("text-cyan-200")
            ui.label(str(e)).classes("snow-heading text-lg")
            ui.button(T("back_lobby"), on_click=lambda: ui.navigate.to("/online"))
        return

    token = my_token(code)
    if token is not None and not any(s.token == token for s in room.seats):
        token = None  # 被移除/过期的令牌不能靠刷新自动占回座位
    event_loop = asyncio.get_running_loop()
    busy = {"v": False}
    render_pending = {"v": False}
    last_game_view: PlayerView | None = None
    last_game_id: int | None = None
    animating = False
    game_grid = None

    with ui.column().classes("snow-page items-center gap-4") as page:
        header = ui.row().classes(
            "snow-shell snow-room-head w-full justify-center items-center gap-3"
        )
        body = ui.column().classes("snow-shell w-full items-center gap-3")
        mount_room_chat(room, token, lang)

    # ---------------------------------------------------------------- 大厅

    def take_seat() -> None:
        if not join_button.enabled or token is not None or room.phase is not RoomPhase.LOBBY:
            return
        join_button.disable()
        name = app.storage.user.get("nickname", _t(lang, "default_player"))
        try:
            seat = room.join(name)
        except RoomError as e:
            join_button.enable()
            ui.notify(str(e), type="negative")
            return
        remember_token(code, seat.token)
        ui.navigate.to(f"/room/{code}")

    # Seat updates redraw the roster. Keep this button's ID stable so simultaneous
    # invite clicks are not discarded while another player is connecting.
    with page:
        join_button = ui.button(T("take_seat"), on_click=take_seat).props(
            "color=secondary unelevated"
        )
        join_button.visible = False

    def host_is_offline() -> bool:
        host = next((seat for seat in room.seats if room.is_host(seat.token)), None)
        return host is not None and not host.connected

    async def copy_invite() -> None:
        try:
            copied = await ui.run_javascript(
                "return navigator.clipboard?.writeText(location.origin + location.pathname)"
                ".then(() => true, () => false) ?? false",
                timeout=8,
            )
        except TimeoutError:
            copied = False
        ui.notify(
            T("copied" if copied else "copy_manually"),
            type="positive" if copied else "info",
        )

    def render_lobby() -> None:
        nonlocal last_game_view, animating
        animating = False
        last_game_view = None
        body.clear()
        with body:
            with ui.card().classes("snow-panel snow-panel--strong w-full max-w-lg gap-3 p-5"):
                with ui.row().classes("w-full items-center justify-between gap-3"):
                    ui.label(T("seats")).classes("font-bold text-lg text-slate-800")
                    ui.badge(code, color="secondary").classes(
                        "font-mono tracking-[0.2em] px-3 py-2"
                    )
                for seat in room.seats:
                    with ui.row().classes("items-center w-full gap-2"):
                        ui.badge(f"P{seat.pid + 1}").style(
                            f"background:{COLORS[seat.pid]};color:white"
                        ).classes("font-mono")
                        tags = []
                        if room.is_host(seat.token):
                            tags.append(T("host"))
                        if seat.is_bot:
                            tags.append(T("bot"))
                        if not seat.connected and not seat.is_bot:
                            tags.append(T("offline"))
                        suffix = f"  ({'/'.join(tags)})" if tags else ""
                        me = " ←" if token and seat.token == token else ""
                        ui.label(f"{seat.name}{suffix}{me}").classes(
                            "flex-1 truncate text-slate-700"
                        )
                        if room.is_host(token or "") and seat.token != room.host_token:
                            ui.button(
                                icon="close",
                                on_click=lambda e, p=seat.pid: safe(room.remove_seat, token, p),
                            ).props(f'flat dense size=sm aria-label="{T("kick")}"')
                ui.label(T("invite")).classes("snow-muted text-xs mt-1")
                ui.button(
                    T("copy_link"),
                    icon="content_copy",
                    on_click=copy_invite,
                ).props("flat color=secondary").classes("self-start")
            if token is None:
                return
            if room.is_host(token):
                with ui.row().classes(
                    "snow-panel w-full max-w-lg gap-3 items-center justify-center p-3"
                ):
                    ui.label(_t(lang, "difficulty"))
                    ui.toggle(
                        {d: _t(lang, d) for d in ("easy", "normal", "hard")},
                        value=room.difficulty,
                        on_change=lambda e: safe(room.set_difficulty, token, e.value),
                    )
                with ui.row().classes("gap-2"):
                    add_bot_button = (
                        ui.button(
                            T("add_bot"),
                            icon="smart_toy",
                            on_click=lambda: safe(room.add_bot, token),
                        )
                        .props("outline color=white")
                        .classes("snow-glass")
                    )
                    start_button = ui.button(
                        T("start_game"),
                        icon="play_arrow",
                        on_click=start_game,
                    ).props("color=primary unelevated")
                    if len(room.seats) >= 5:
                        add_bot_button.disable()
                    if len(room.seats) < 3 or any(
                        not seat.connected and not seat.is_bot for seat in room.seats
                    ):
                        start_button.disable()
                if len(room.seats) < 3:
                    ui.label(T("need_players", n=3 - len(room.seats))).classes(
                        "text-xs text-amber-200"
                    )
            else:
                ui.label(T("waiting_host")).classes("text-cyan-100")
                if host_is_offline():
                    ui.button(
                        T("claim_host"),
                        on_click=lambda: safe(room.claim_host, token),
                    ).props("flat color=warning")

    def safe(fn, *args) -> None:
        try:
            fn(*args)
        except (RoomError, IllegalAction) as e:
            ui.notify(str(e), type="negative")

    async def safe_async(fn, *args) -> None:
        try:
            await asyncio.to_thread(fn, *args)
        except (RoomError, IllegalAction) as e:
            ui.notify(str(e), type="negative")

    async def start_game() -> None:
        if token is not None:
            await safe_async(room.start, token)

    def confirm_abort() -> None:
        with ui.dialog() as dialog, ui.card().classes("items-center gap-3"):
            ui.label(T("abort_confirm"))
            with ui.row().classes("gap-2"):
                ui.button(
                    T("confirm_abort"),
                    on_click=lambda: (dialog.close(), safe(room.abort, token)),
                ).props("color=negative")
                ui.button(T("cancel"), on_click=dialog.close).props("flat")
        dialog.open()

    # ---------------------------------------------------------------- 对局

    async def animate(
        slot: ui.column, before: PlayerView, events: tuple[Event, ...], names: dict[int, str]
    ) -> None:
        nonlocal animating
        try:
            with client:
                await play_round(slot, before, events, names, lang)
        finally:
            # A lobby reset, closed room or deleted page invalidates the old slot.
            if not slot.is_deleted and not client.is_deleted:
                animating = False
                render_from_event_loop()

    def render_game() -> None:
        nonlocal last_game_view, last_game_id, animating, game_grid
        game_id, view, completed = room.table_snapshot(token)
        if view is None:
            return
        if game_id != last_game_id:
            last_game_id = game_id
            last_game_view = None
            animating = False
        if animating:
            return
        before = last_game_view
        if (
            before is not None
            and completed
            and before.phase is not Phase.GAME_OVER
            and (
                view.round_no == before.round_no + 1
                or (view.round_no == before.round_no and view.phase is Phase.GAME_OVER)
            )
        ):
            last_game_view = view
            animating = True
            body.clear()
            with body:
                slot = ui.column().classes("w-full")
            background_tasks.create(animate(slot, before, completed, seat_names()))
            return
        # Recreating the hand would erase the preview and drop clicks already in
        # flight to the old button IDs. Until the choice changes, only the other
        # seats' status and the host controls can change.
        preserve_choice = (
            game_grid is not None
            and not game_grid.is_deleted
            and same_pending_choice(last_game_view, view)
        )
        last_game_view = view
        if preserve_choice:
            render_scores.refresh()
            render_host_controls.refresh()
            return
        body.clear()
        with body:
            with ui.element("section").classes("snow-game-grid") as game_grid:
                fruits = {b.height: b.fruit for b in view.branches}
                positions = board_positions(view)
                with ui.column().classes("snow-board-panel"):
                    ui.label(_t(lang, "round", n=view.round_no)).classes(
                        "snow-heading font-bold text-lg"
                    )
                    ui.html(
                        board_svg(
                            fruits,
                            positions,
                            viewer_pid=view.viewer_pid,
                            lang=lang,
                            player_labels=seat_names(),
                        )
                    ).classes("snow-board-wrap")
                with ui.card().classes("snow-panel snow-side-panel w-full gap-2 p-4"):
                    ui.label(_t(lang, "score_panel", track=view.track_length)).classes(
                        "font-bold text-slate-800"
                    )
                    render_scores()
                    ui.separator()
                    with ui.expansion(_t(lang, "log"), icon="history").classes(
                        "w-full text-slate-700"
                    ):
                        log_box = ui.log(max_lines=200).classes("snow-log w-full text-xs")
                        for event in room.recent_events(200):
                            line = describe_event(event, lang, seat_names())
                            if line:
                                log_box.push(line)
                with ui.column().classes("snow-action-tray items-center gap-2"):
                    render_host_controls()
                    render_actions(view)

    def seat_names() -> dict[int, str]:
        return {s.pid: s.name for s in room.seats}

    def board_positions(view: PlayerView) -> dict[int, int]:
        """已亮开的数字牌 → 树上位置（未亮开的一律不显示）。"""
        pos = {}
        for opp in view.opponents:
            if opp.committed_card and opp.committed_card.kind is CardKind.NUMBER:
                pos[opp.pid] = opp.committed_card.value
        if view.me.committed and view.me.committed.kind is CardKind.NUMBER:
            if view.phase is not Phase.COMMIT:  # 自己的牌亮开后才上树
                pos[view.me.pid] = view.me.committed.value
        return pos

    @ui.refreshable
    def render_scores() -> None:
        # Refresh callbacks can run after another room update; read the latest view.
        view = last_game_view
        if view is None:
            return
        names = seat_names()
        # (pid, 分数, 是否已出牌) —— "谁出过牌"是公开信息（看得见牌扣在桌上）
        rows = []
        shown = {opp.pid: opp.committed_card for opp in view.opponents}
        if view.phase is Phase.PEEK_PICK:
            for opp in view.opponents:
                if opp.has_committed and opp.committed_card is None:
                    shown[opp.pid] = Card(kind=CardKind.PEEK)
        if view.viewer_pid >= 0:
            if view.phase is not Phase.COMMIT:
                shown[view.viewer_pid] = view.me.committed
            rows.append((view.me.pid, view.me.score, view.me.committed is not None))
        rows += [(o.pid, o.score, o.has_committed) for o in view.opponents]
        for pid, score, committed in sorted(rows):
            seat = next((s for s in room.seats if s.pid == pid), None)
            is_away = seat is not None and not seat.connected and not seat.is_bot
            suffix = f" ({T('offline')})" if is_away else ""
            if committed and view.phase is Phase.COMMIT:
                suffix += " · ✓"
            score_row(
                pid,
                names.get(pid, f"P{pid + 1}") + suffix,
                score,
                view.track_length,
                shown=shown.get(pid),
                lang=lang,
            )

    @ui.refreshable
    def render_host_controls() -> None:
        if token is not None:
            with ui.row().classes("gap-2"):
                if room.is_host(token) and room.phase is RoomPhase.PLAYING:
                    ui.button(T("abort_game"), on_click=confirm_abort).props("flat color=negative")
                elif host_is_offline():
                    ui.button(
                        T("claim_host"),
                        on_click=lambda: safe(room.claim_host, token),
                    ).props("flat color=warning")

    def render_actions(view: PlayerView) -> None:
        if room.phase is RoomPhase.FINISHED:
            names = seat_names()
            sep = "、" if lang == "zh" else ", "
            winners = sep.join(names.get(p, f"P{p}") for p in view.winner_pids)
            with ui.column().classes("items-center gap-2"):
                ui.icon("emoji_events", size="2.5rem").classes("text-amber-500")
                ui.label(_t(lang, "game_over")).classes("text-xl font-bold text-slate-800")
                if view.viewer_pid in view.winner_pids:
                    ui.label(_t(lang, "you_win")).classes("text-lg")
                else:
                    ui.label(_t(lang, "you_lose", names=winners))
                with ui.row().classes("gap-2"):
                    if room.is_host(token or ""):
                        ui.button(T("new_round"), on_click=lambda: safe(room.restart, token)).props(
                            "color=primary"
                        )
                    ui.button(T("back_lobby"), on_click=lambda: ui.navigate.to("/online")).props(
                        "flat"
                    )
            return

        if token is None:
            with ui.row().classes("snow-status"):
                ui.icon("visibility")
                ui.label(T("spectating"))
            return
        if not view.my_actions:
            with ui.row().classes("snow-status"):
                ui.spinner("dots", size="1.2rem")
                ui.label(T("waiting_others"))
            return

        if view.phase is Phase.RECOVER_PICK:
            render_recover(view)
            return

        with ui.column().classes("snow-hand"):
            with ui.row().classes("snow-status"):
                ui.icon("touch_app")
                ui.label(T("your_turn") if view.phase is Phase.COMMIT else _t(lang, "peek_title"))
            observer_notice(view, seat_names(), lang)
            hand_controls(
                lang,
                view.me.hand,
                view.my_actions,
                {b.height: b.fruit for b in view.branches},
                do_act,
            )
            if view.me.discard:
                ui.label(
                    f"{_t(lang, 'your_discard')}: "
                    + " ".join(str(c.value) for c in sorted(view.me.discard, key=lambda c: c.value))
                ).classes("snow-muted text-xs text-center")

    def render_recover(view: PlayerView) -> None:
        options = view.my_actions
        limit = max(len(a.cards) for a in options)  # 服务端算好的实际上限
        must_all = len(options) == 1
        chips: list = []
        with ui.column().classes("items-center gap-2"):
            if not view.me.discard:
                ui.label(_t(lang, "recover_empty")).classes("snow-muted")
            elif must_all:  # 唯一选择 = 防锁死的"必须全取"
                ui.label(_t(lang, "recover_all_hint")).classes("text-orange-700")
            else:
                ui.label(_t(lang, "recover_title", limit=limit)).classes(
                    "font-semibold text-slate-700"
                )
            with ui.row().classes("gap-2 flex-wrap justify-center"):
                for card in sorted(view.me.discard, key=lambda item: item.value):
                    chip = ui.chip(
                        str(card.value),
                        selectable=True,
                        selected=must_all,
                        color="positive",
                    )
                    if must_all:
                        chip.disable()
                    chips.append((chip, card))

            async def confirm_recover() -> None:
                picked = tuple(card for chip, card in chips if chip.selected)
                action = next(
                    (
                        candidate
                        for candidate in options
                        if len(candidate.cards) == len(picked)
                        and set(candidate.cards) == set(picked)
                    ),
                    None,
                )
                if action is None:
                    ui.notify(_t(lang, "illegal"), type="warning")
                    return
                await do_act(action)

            ui.button(
                _t(lang, "confirm"),
                icon="check",
                on_click=confirm_recover,
            ).props("color=primary unelevated")

    async def do_act(action) -> None:
        if busy["v"]:
            return
        busy["v"] = True
        ui.notify(T("submitting"), type="info", timeout=1000)
        try:
            # Hard AI 的推演属于 CPU 密集工作，放在线程中避免冻结所有房间的
            # NiceGUI 事件循环；Room 自身的锁负责串行化并发动作。
            await asyncio.to_thread(room.act, token, action)
        except (RoomError, IllegalAction) as e:
            ui.notify(str(e), type="negative")
        finally:
            busy["v"] = False
            await asyncio.sleep(0)

    # ---------------------------------------------------------------- 渲染调度

    def refresh_identity() -> None:
        nonlocal token
        if token is not None and not any(seat.token == token for seat in room.seats):
            # 房主可能在当前页面存活期间移除了这个座位。立即降级为旁观者，
            # 并停止后续生命周期钩子继续使用已经失效的 token。
            token = None
            connection.token = None

    def render() -> None:
        if room.closed:
            join_button.visible = False
            header.clear()
            body.clear()
            with header:
                ui.label(T("room", code=code)).classes("snow-heading text-2xl font-bold")
            with body:
                ui.label(T("room_closed")).classes("text-lg text-cyan-100")
                ui.button(T("back_lobby"), on_click=lambda: ui.navigate.to("/online"))
            return
        refresh_identity()
        join_button.visible = token is None and room.phase is RoomPhase.LOBBY
        header.clear()
        with header:
            ui.label(T("room", code=code)).classes("snow-heading text-2xl font-bold")
            ui.badge(
                f"{len([s for s in room.seats if not s.is_bot])} 👤 / {len(room.seats)} 🎮",
                color="secondary",
            )
        if room.phase is RoomPhase.LOBBY:
            render_lobby()
        else:
            render_game()

    def render_from_event_loop() -> None:
        if render_pending["v"] or client.id not in client.instances:
            return
        render_pending["v"] = True
        try:
            with client:
                render()
        finally:
            render_pending["v"] = False

    def on_room_change() -> None:
        # Room.act 可能运行在 worker thread；所有 UI 变更必须调度回主事件循环。
        event_loop.call_soon_threadsafe(render_from_event_loop)

    try:
        unsubscribe = room.subscribe(on_room_change)
    except RoomError as e:
        header.clear()
        body.clear()
        with header:
            ui.label(T("room", code=code)).classes("snow-heading text-2xl font-bold")
        with body:
            ui.label(str(e)).classes("text-lg text-cyan-100")
            ui.button(T("back_lobby"), on_click=lambda: ui.navigate.to("/online"))
        return
    connection = RoomConnection(room, token, client.id, unsubscribe)

    def presence_event(handler) -> None:
        try:
            handler()
        except RoomError:
            # 座位可能刚被移除，或房间在页面生命周期内因 TTL 被解散。
            pass

    client.on_connect(lambda: presence_event(connection.on_connect))
    client.on_delete(lambda: presence_event(connection.on_delete))
    presence_event(connection.on_connect)
    render()
