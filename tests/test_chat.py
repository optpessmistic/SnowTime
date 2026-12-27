"""Room chat uses seat identities and stays separate from gameplay broadcasts."""

import asyncio
from concurrent.futures import ThreadPoolExecutor

import pytest

from server import RoomError, RoomRegistry
from server.chat import CHAT_COOLDOWN, CHAT_HISTORY, MAX_CHAT_LENGTH, ChatMessage
from server.rooms import ChatCooldown


def test_chat_is_private_to_human_seats_and_does_not_redraw_game():
    registry = RoomRegistry()
    room, host = registry.create("A", connected=True)
    guest = room.join("A", connected=True)
    bot = room.add_bot(host.token)
    other, outsider = registry.create("B", connected=True)
    room.start(host.token, seed=10)
    initial = room.view_for(guest.token)
    redraws, host_feed, guest_feed, other_feed = [], [], [], []
    room.subscribe(lambda: redraws.append(True))
    room.subscribe_chat(host.token, host_feed.append)
    room.subscribe_chat(guest.token, guest_feed.append)
    other.subscribe_chat(outsider.token, other_feed.append)
    for token in ("", bot.token, outsider.token):
        with pytest.raises(RoomError):
            room.subscribe_chat(token, other_feed.append)
        with pytest.raises(RoomError):
            room.send_chat(token, "no")
    room.send_chat(host.token, "  你好！\n  <b>🙂</b>  ")
    assert host_feed == [ChatMessage(0, "A", "你好！ <b>🙂</b>", True)]
    assert guest_feed == [ChatMessage(0, "A", "你好！ <b>🙂</b>", False)]
    assert not other_feed and not redraws
    assert room.view_for(guest.token) == initial
    assert not room.recent_events(1)


def test_chat_limits_length_rate_and_history_by_seat():
    now = [0.0]
    room, host = RoomRegistry(clock=lambda: now[0]).create("host", connected=True)
    guest = room.join("guest", connected=True)
    for invalid in [" ", "\x00", "\u202e", "字" * (MAX_CHAT_LENGTH + 1), None]:
        with pytest.raises(RoomError):
            room.send_chat(host.token, invalid)
    room.send_chat(host.token, "字" * MAX_CHAT_LENGTH)
    with pytest.raises(ChatCooldown):
        room.send_chat(host.token, "too fast")
    room.send_chat(guest.token, "ok")
    for i in range(CHAT_HISTORY + 1):
        now[0] += CHAT_COOLDOWN
        room.send_chat(host.token, str(i))
    history, _ = room.subscribe_chat(guest.token, lambda _: None)
    assert [m.text for m in history] == [str(i + 1) for i in range(CHAT_HISTORY)]
    assert room.last_activity_at == now[0]


def test_subscription_survives_game_reset_and_is_revoked_on_removal_and_room_close():
    registry = RoomRegistry()
    room, host = registry.create("A", connected=True)
    guest = room.join("B", connected=True)
    room.add_bot(host.token)
    first, second = [], []
    room.subscribe_chat(host.token, first.append)
    room.subscribe_chat(guest.token, second.append)
    room.send_chat(guest.token, "hello")
    room.start(host.token, seed=3)
    room.abort(host.token)
    room.remove_seat(host.token, guest.pid)
    assert second == [ChatMessage(1, "B", "hello", True), None]
    with pytest.raises(RoomError):
        room.send_chat(guest.token, "no")
    with pytest.raises(RoomError):
        room.subscribe_chat(guest.token, second.append)
    replacement = room.join("B", connected=True)
    history, _ = room.subscribe_chat(replacement.token, lambda _: None)
    assert history == ()
    room.send_chat(host.token, "welcome")
    assert len(second) == 2
    registry.remove(room.code)
    assert first[-1] is None
    assert not host._chat.history and not host._chat.listeners
    with pytest.raises(RoomError):
        room.send_chat(replacement.token, "no")


def test_bounded_subscribers_unsubscribe_refresh_and_listener_failure():
    room, host = RoomRegistry(max_listeners=2).create("host", connected=True)
    guest = room.join("guest", connected=True)
    received = []

    def broken(_):
        raise RuntimeError("closed client")

    room.subscribe_chat(host.token, broken)
    _, unsubscribe = room.subscribe_chat(guest.token, received.append)
    with pytest.raises(RoomError):
        room.subscribe_chat(guest.token, received.append)
    room.send_chat(host.token, "one")
    assert received == [ChatMessage(0, "host", "one", False)]
    history, _ = room.subscribe_chat(guest.token, received.append)
    assert history == tuple(received)
    unsubscribe()
    unsubscribe()
    room.mark_connected(guest.token, False)
    with pytest.raises(RoomError):
        room.send_chat(guest.token, "offline")
    room.mark_connected(guest.token, True)
    room.send_chat(guest.token, "two")
    assert len(received) == 2


def test_parallel_messages_have_the_same_order_for_all_players():
    room, host = RoomRegistry().create("A", connected=True)
    guest = room.join("B", connected=True)
    first, second = [], []
    room.subscribe_chat(host.token, first.append)
    room.subscribe_chat(guest.token, second.append)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(room.send_chat, seat.token, seat.name) for seat in (host, guest)]
        for future in futures:
            future.result(timeout=2)
    assert len(first) == 2
    assert [m.text for m in first] == [m.text for m in second]


def test_chat_widget_plain_text_unread_badge_and_removal():
    from nicegui import Client, ui

    from ui.chat import mount_room_chat

    async def check():
        room, host = RoomRegistry().create("host", connected=True)
        guest = room.join("guest", connected=True)
        client = Client(ui.page("/test-chat"))
        try:
            with client:
                mount_room_chat(room, None, "zh")
                assert not any(isinstance(e, ui.button) for e in client.elements.values())
                mount_room_chat(room, guest.token, "zh")
            body = "<b>你好</b>"
            await asyncio.to_thread(room.send_chat, host.token, body)
            await asyncio.sleep(0)
            assert any(isinstance(e, ui.label) and e.text == body for e in client.elements.values())
            badge = next(e for e in client.elements.values() if isinstance(e, ui.badge))
            assert badge.visible and badge.text == "1"
            room.remove_seat(host.token, guest.pid)
            await asyncio.sleep(0)
            assert not any(isinstance(e, ui.button | ui.dialog) for e in client.elements.values())
        finally:
            client.delete()

    asyncio.run(check())
