"""A single table-chat panel per connected room page, independent of the game grid."""

from __future__ import annotations

import asyncio
from collections import deque
from pathlib import Path

from nicegui import ui

from server import Room, RoomError
from server.chat import CHAT_HISTORY, MAX_CHAT_LENGTH, ChatMessage
from server.rooms import ChatCooldown

_TEXT = {
    "zh": {
        "title": "房间聊天",
        "close": "关闭聊天",
        "empty": "和同桌玩家打个招呼吧！",
        "hint": f"仅本房玩家可见 · 保留入座后的最近 {CHAT_HISTORY} 条",
        "message": "输入消息",
        "send": "发送",
        "cooldown": "发送太快，请稍等一秒。",
        "failed": "发送失败，请检查消息内容或房间连接。",
    },
    "en": {
        "title": "Room chat",
        "close": "Close chat",
        "empty": "Say hello to the table!",
        "hint": f"Players only · Last {CHAT_HISTORY} messages since you joined",
        "message": "Message",
        "send": "Send",
        "cooldown": "Please wait a second before sending again.",
        "failed": "Could not send. Check your message or connection.",
    },
}


def mount_room_chat(room: Room, token: str | None, lang: str) -> None:
    """Mount once outside the game redraw area. Spectators have no chat access."""
    if token is None:
        return
    client = ui.context.client
    loop = asyncio.get_running_loop()
    labels = _TEXT[lang]
    rows: deque = deque()
    unread = 0
    sending = False

    def append(message: ChatMessage) -> None:
        empty.visible = False
        if len(rows) >= CHAT_HISTORY:
            rows.popleft().delete()
        with messages:
            side = "snow-chat-self" if message.mine else "snow-chat-peer"
            with ui.column().classes(f"snow-chat-line {side}") as row:
                # Both user-controlled fields are plain text, never HTML or Markdown.
                ui.label(f"P{message.pid + 1} · {message.name}").classes("snow-chat-author")
                ui.label(message.text).classes("snow-chat-body")
            rows.append(row)

    def receive(message: ChatMessage | None) -> None:
        nonlocal unread
        if client.is_deleted or button.is_deleted:
            return
        with client:
            if message is None:  # Room closed or seat removed.
                dialog.close()
                dialog.delete()
                button.delete()
                rows.clear()
                return
            append(message)
            if not dialog.value and not message.mine:
                unread = min(CHAT_HISTORY, unread + 1)
                badge.text = str(unread)
                badge.visible = True

    try:
        history, unsubscribe = room.subscribe_chat(
            token, lambda message: loop.call_soon_threadsafe(receive, message)
        )
    except RoomError:
        return
    client.on_delete(unsubscribe)

    def open_chat() -> None:
        nonlocal unread
        unread = 0
        badge.visible = False
        dialog.open()

    async def send() -> None:
        nonlocal sending
        draft = entry.value
        if sending or not isinstance(draft, str) or not draft.strip():
            return
        sending = True
        try:
            await asyncio.to_thread(room.send_chat, token, draft)
            if not entry.is_deleted and entry.value == draft:
                entry.value = ""
        except RoomError as exc:
            if not entry.is_deleted:
                key = "cooldown" if isinstance(exc, ChatCooldown) else "failed"
                ui.notify(labels[key], type="warning")
        finally:
            sending = False

    ui.add_css(Path(__file__).with_suffix(".css"))
    with (
        ui.button(icon="forum", on_click=open_chat, color=None)
        .props(f'flat no-caps aria-label="{labels["title"]}"')
        .classes("snow-glass snow-chat-open") as button
    ):
        ui.label(labels["title"]).classes("snow-chat-caption")
        badge = ui.badge("", color="negative").props("floating rounded aria-live=polite")
        badge.visible = False
    with ui.dialog() as dialog, ui.card().classes("snow-panel snow-chat-panel"):
        with ui.row().classes("items-center w-full gap-2 flex-nowrap"):
            ui.icon("forum").classes("text-xl")
            ui.label(labels["title"]).classes("font-bold text-lg grow")
            ui.button(icon="close", on_click=dialog.close, color=None).props(
                f'flat round dense aria-label="{labels["close"]}"'
            )
        ui.label(labels["hint"]).classes("text-xs snow-muted")
        with ui.element("div").classes("snow-chat-scroll"):
            messages = ui.column().classes("snow-chat-list").props("role=log aria-live=polite")
            with messages:
                empty = ui.label(labels["empty"]).classes("snow-chat-empty")
        with ui.row().classes("w-full items-center gap-2 flex-nowrap"):
            entry = (
                ui.input(placeholder=labels["message"])
                .props(
                    f"outlined dense maxlength={MAX_CHAT_LENGTH} enterkeyhint=send "
                    f'aria-label="{labels["message"]}"'
                )
                .classes("grow min-w-0")
            )
            # Enter accepts a Chinese IME candidate before it means “send”.
            entry.on(
                "keydown.enter",
                send,
                js_handler="e => { if (!e.isComposing && e.keyCode !== 229 && !e.repeat) emit() }",
            )
            ui.button(labels["send"], on_click=send).props("unelevated no-caps")
    for message in history:
        append(message)
