"""联机页面（Phase 4）：大厅 / 房间 / 联机对局。

传输：复用 NiceGUI 自带的 per-client WebSocket。房间变更时 Room.notify()
触发订阅回调，各客户端各自重绘自己的视角（server.views.project 过滤后的
PlayerView）——服务端权威，客户端拿不到任何隐藏信息。

身份：昵称存 app.storage.user，座位 token 存 app.storage.tab；刷新或掉线后
凭 token 重连回原座位。
"""

from __future__ import annotations

import asyncio

from nicegui import app, ui

from engine import CardKind, IllegalAction, Phase
from server import ROOM_CODE_LENGTH, PlayerView, RoomError, RoomPhase, registry
from ui.app import COLORS, SPECIAL_STYLE, board_svg, cur_lang
from ui.i18n import card_name, describe_event
from ui.i18n import t as _t
from ui.online_lifecycle import RoomConnection

ONLINE_TEXTS = {
    "zh": {
        "lobby_title": "联机对战",
        "nickname": "昵称",
        "create_room": "创建房间",
        "join_room": "加入房间",
        "take_seat": "加入这个房间",
        "room_code": "房间号",
        "room": "房间 {code}",
        "seats": "座位",
        "host": "房主",
        "bot": "AI",
        "offline": "掉线",
        "add_bot": "添加 AI",
        "kick": "移除",
        "start_game": "开始对局",
        "waiting_host": "等待房主开始…",
        "need_players": "还需要至少 {n} 名玩家（可添加 AI）",
        "invite": "把房间号或本页链接发给朋友即可加入",
        "copy_link": "复制邀请链接",
        "copied": "链接已复制",
        "waiting_others": "已出牌，等待其他玩家…",
        "your_turn": "轮到你出牌",
        "back_lobby": "返回大厅",
        "new_round": "再来一局",
        "spectating": "旁观中",
        "claim_host": "接管掉线房主",
        "abort_game": "中止本局",
        "abort_confirm": "确定中止当前对局并返回大厅吗？",
        "confirm_abort": "确定中止",
        "cancel": "取消",
        "room_closed": "房间已关闭或已过期",
    },
    "en": {
        "lobby_title": "Online play",
        "nickname": "Nickname",
        "create_room": "Create room",
        "join_room": "Join room",
        "take_seat": "Take a seat",
        "room_code": "Room code",
        "room": "Room {code}",
        "seats": "Seats",
        "host": "Host",
        "bot": "AI",
        "offline": "offline",
        "add_bot": "Add AI",
        "kick": "Remove",
        "start_game": "Start game",
        "waiting_host": "Waiting for the host…",
        "need_players": "Need at least {n} more player(s) — you can add AI",
        "invite": "Share the room code or this page's link to invite friends",
        "copy_link": "Copy invite link",
        "copied": "Link copied",
        "waiting_others": "Card played — waiting for others…",
        "your_turn": "Your turn",
        "back_lobby": "Back to lobby",
        "new_round": "Play again",
        "spectating": "Spectating",
        "claim_host": "Claim offline host",
        "abort_game": "Abort game",
        "abort_confirm": "Abort the current game and return to the lobby?",
        "confirm_abort": "Abort game",
        "cancel": "Cancel",
        "room_closed": "This room has closed or expired",
    },
}


def T(key: str, **kw) -> str:
    lang = cur_lang()
    text = ONLINE_TEXTS.get(lang, ONLINE_TEXTS["zh"]).get(key)
    if text is None:
        return _t(lang, key, **kw)
    return text.format(**kw) if kw else text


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
async def lobby_page() -> None:
    await ui.context.client.connected()  # storage.tab 需要连接建立后才可用
    nickname = app.storage.user.get("nickname", "")

    def create() -> None:
        name = name_input.value.strip() or "玩家"
        app.storage.user["nickname"] = name
        try:
            room, seat = registry.create(name)
        except RoomError as e:
            ui.notify(str(e), type="negative")
            return
        remember_token(room.code, seat.token)
        ui.navigate.to(f"/room/{room.code}")

    def join() -> None:
        name = name_input.value.strip() or "玩家"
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

    with ui.column().classes("w-full items-center mt-12 gap-4"):
        ui.label(T("lobby_title")).classes("text-3xl font-bold")
        name_input = ui.input(T("nickname"), value=nickname).classes("w-64")
        ui.button(T("create_room"), on_click=create).props("size=lg color=primary").classes("w-64")
        ui.separator().classes("w-64")
        code_input = ui.input(T("room_code")).classes("w-64").props(f"maxlength={ROOM_CODE_LENGTH}")
        ui.button(T("join_room"), on_click=join).props("color=secondary").classes("w-64")
        ui.button(T("back_menu"), on_click=lambda: ui.navigate.to("/")).props("flat")


@ui.page("/room/{code}")
async def room_page(code: str) -> None:
    await ui.context.client.connected()
    code = code.upper()
    try:
        room = registry.get(code)
    except RoomError as e:
        with ui.column().classes("w-full items-center mt-16 gap-4"):
            ui.label(str(e)).classes("text-lg")
            ui.button(T("back_lobby"), on_click=lambda: ui.navigate.to("/online"))
        return

    token = my_token(code)
    if token is not None and not any(s.token == token for s in room.seats):
        token = None  # 被移除/过期的令牌不能靠刷新自动占回座位
    client = ui.context.client
    event_loop = asyncio.get_running_loop()
    lang = cur_lang()
    busy = {"v": False}
    render_pending = {"v": False}

    header = ui.row().classes("w-full justify-center items-center gap-3 mt-4")
    body = ui.column().classes("w-full items-center gap-3")

    # ---------------------------------------------------------------- 大厅

    def take_seat() -> None:
        name = app.storage.user.get("nickname", "玩家")
        try:
            _, seat = registry.join(code, name)
        except RoomError as e:
            ui.notify(str(e), type="negative")
            return
        remember_token(code, seat.token)
        ui.navigate.to(f"/room/{code}")

    def host_is_offline() -> bool:
        host = next((seat for seat in room.seats if room.is_host(seat.token)), None)
        return host is not None and not host.connected

    def render_lobby() -> None:
        body.clear()
        with body:
            with ui.card().classes("w-96 gap-2"):
                ui.label(T("seats")).classes("font-semibold")
                for seat in room.seats:
                    with ui.row().classes("items-center w-full gap-2"):
                        ui.element("div").style(
                            f"width:12px;height:12px;border-radius:6px;background:{COLORS[seat.pid]}"
                        )
                        tags = []
                        if room.is_host(seat.token):
                            tags.append(T("host"))
                        if seat.is_bot:
                            tags.append(T("bot"))
                        if not seat.connected and not seat.is_bot:
                            tags.append(T("offline"))
                        suffix = f"  ({'/'.join(tags)})" if tags else ""
                        me = " ←" if token and seat.token == token else ""
                        ui.label(f"{seat.name}{suffix}{me}").classes("flex-1")
                        if room.is_host(token or "") and seat.token != room.host_token:
                            ui.button(
                                icon="close",
                                on_click=lambda e, p=seat.pid: safe(room.remove_seat, token, p),
                            ).props("flat dense size=sm")
                ui.label(T("invite")).classes("text-xs text-gray-500 mt-1")
            if token is None:
                ui.button(T("take_seat"), on_click=take_seat).props("color=secondary")
            elif room.is_host(token):
                with ui.row().classes("gap-2 items-center"):
                    ui.label(_t(lang, "difficulty"))
                    ui.toggle(
                        {d: _t(lang, d) for d in ("easy", "normal", "hard")},
                        value=room.difficulty,
                        on_change=lambda e: safe(room.set_difficulty, token, e.value),
                    )
                with ui.row().classes("gap-2"):
                    ui.button(T("add_bot"), on_click=lambda: safe(room.add_bot, token)).props(
                        "flat"
                    )
                    ui.button(T("start_game"), on_click=start_game).props("color=primary")
                if len(room.seats) < 3:
                    ui.label(T("need_players", n=3 - len(room.seats))).classes(
                        "text-xs text-orange-600"
                    )
            else:
                ui.label(T("waiting_host")).classes("text-gray-500")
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

    def render_game() -> None:
        view = room.view_for(token)
        if view is None:
            return
        body.clear()
        with body:
            with ui.row().classes("w-full justify-center gap-8 flex-wrap"):
                fruits = {b.height: b.fruit for b in view.branches}
                positions = board_positions(view)
                with ui.column().classes("items-center"):
                    ui.label(_t(lang, "round", n=view.round_no)).classes("text-xl font-semibold")
                    ui.html(board_svg(fruits, positions, viewer_pid=view.viewer_pid))
                with ui.column().classes("w-80 gap-2"):
                    ui.label(_t(lang, "score_panel", track=view.track_length)).classes(
                        "font-semibold"
                    )
                    render_scores(view)
                    ui.label(_t(lang, "log")).classes("font-semibold mt-2")
                    log_box = ui.log(max_lines=200).classes("w-full h-64 text-xs")
                    for e in room.recent_events(200):
                        line = describe_event(e, lang, seat_names())
                        if line:
                            log_box.push(line)
            ui.separator()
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

    def render_scores(view: PlayerView) -> None:
        names = seat_names()
        # (pid, 分数, 是否已出牌) —— "谁出过牌"是公开信息（看得见牌扣在桌上）
        rows = []
        if view.viewer_pid >= 0:
            rows.append((view.me.pid, view.me.score, view.me.committed is not None))
        rows += [(o.pid, o.score, o.has_committed) for o in view.opponents]
        for pid, score, committed in sorted(rows):
            seat = next((s for s in room.seats if s.pid == pid), None)
            with ui.row().classes("items-center w-full gap-2"):
                ui.element("div").style(
                    f"width:14px;height:14px;border-radius:7px;background:{COLORS[pid]}"
                )
                is_away = seat is not None and not seat.connected and not seat.is_bot
                suffix = f" ({T('offline')})" if is_away else ""
                ui.label(names.get(pid, f"P{pid}") + suffix).classes("w-20 truncate")
                ready = "🂠" if committed and view.phase is Phase.COMMIT else ""
                ui.label(ready).classes("w-4 text-center")
                ui.linear_progress(value=score / view.track_length, show_value=False).classes(
                    "flex-1"
                )
                ui.label(str(score)).classes("w-6 text-right font-mono")

    def render_actions(view: PlayerView) -> None:
        if token is not None:
            with ui.row().classes("gap-2"):
                if room.is_host(token) and room.phase is RoomPhase.PLAYING:
                    ui.button(T("abort_game"), on_click=confirm_abort).props("flat color=negative")
                elif host_is_offline():
                    ui.button(
                        T("claim_host"),
                        on_click=lambda: safe(room.claim_host, token),
                    ).props("flat color=warning")

        if room.phase is RoomPhase.FINISHED:
            names = seat_names()
            sep = "、" if lang == "zh" else ", "
            winners = sep.join(names.get(p, f"P{p}") for p in view.winner_pids)
            with ui.column().classes("items-center gap-2"):
                ui.label(_t(lang, "game_over")).classes("text-xl font-bold")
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
            ui.label(T("spectating")).classes("text-gray-500")
            return
        if not view.my_actions:
            ui.label(T("waiting_others")).classes("text-gray-500")
            return

        if view.phase is Phase.RECOVER_PICK:
            render_recover(view)
            return

        prompt = _t(lang, "your_hand") if view.phase is Phase.COMMIT else _t(lang, "peek_title")
        with ui.column().classes("items-center gap-1"):
            ui.label(prompt).classes("text-sm text-gray-500")
            with ui.row().classes("gap-2 justify-center flex-wrap"):
                for action in view.my_actions:
                    card = action.card
                    if card.kind is CardKind.NUMBER:
                        style, text = "bg-blue-50 border-blue-400 text-blue-700", str(card.value)
                    else:
                        style, text = SPECIAL_STYLE[card.kind]
                    el = ui.element("div").classes(
                        f"w-14 h-20 border-2 rounded-lg {style} flex items-center justify-center "
                        "text-2xl font-bold select-none cursor-pointer "
                        "hover:-translate-y-1 transition"
                    )
                    with el:
                        ui.label(text)
                        if card.kind is not CardKind.NUMBER:
                            ui.label(card_name(card, lang)).classes("text-[10px] -mt-1")
                    el.on("click", lambda e, a=action: do_act(a))
            if view.me.discard:
                ui.label(
                    f"{_t(lang, 'your_discard')}: "
                    + " ".join(str(c.value) for c in sorted(view.me.discard, key=lambda c: c.value))
                ).classes("text-xs text-gray-400")

    def render_recover(view: PlayerView) -> None:
        options = view.my_actions
        limit = max(len(a.cards) for a in options)  # 服务端算好的实际上限
        with ui.column().classes("items-center gap-2"):
            if not view.me.discard:
                ui.label(_t(lang, "recover_empty")).classes("text-gray-500")
            elif len(options) == 1:  # 唯一选择 = 防锁死的"必须全取"
                ui.label(_t(lang, "recover_all_hint")).classes("text-orange-600")
            else:
                ui.label(_t(lang, "recover_title", limit=limit)).classes("font-semibold")
            with ui.row().classes("gap-2 flex-wrap justify-center"):
                for action in options:
                    label = (
                        "、".join(str(c.value) for c in action.cards)
                        if action.cards
                        else ("不取" if lang == "zh" else "none")
                    )
                    ui.button(label, on_click=lambda e, a=action: do_act(a)).props("outline")

    async def do_act(action) -> None:
        if busy["v"]:
            return
        busy["v"] = True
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
            header.clear()
            body.clear()
            with header:
                ui.label(T("room", code=code)).classes("text-2xl font-bold")
            with body:
                ui.label(T("room_closed")).classes("text-lg text-gray-500")
                ui.button(T("back_lobby"), on_click=lambda: ui.navigate.to("/online"))
            return
        refresh_identity()
        header.clear()
        with header:
            ui.label(T("room", code=code)).classes("text-2xl font-bold")
            ui.badge(f"{len([s for s in room.seats if not s.is_bot])} 👤 / {len(room.seats)} 🎮")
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
            ui.label(T("room", code=code)).classes("text-2xl font-bold")
        with body:
            ui.label(str(e)).classes("text-lg text-gray-500")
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
