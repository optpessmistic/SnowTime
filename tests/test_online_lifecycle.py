"""Regression tests for transient NiceGUI reconnect handling."""

import pytest

from ui.online_lifecycle import RoomConnection


class FakeRoom:
    def __init__(self):
        self.calls = []

    def mark_connected(self, token, connected, connection_id=None):
        self.calls.append((token, connected, connection_id))


def test_disconnect_keeps_subscription_for_reconnect():
    room = FakeRoom()
    unsubscribe_calls = []
    lifecycle = RoomConnection(
        room=room,
        token="seat-token",
        connection_id="client-1",
        unsubscribe=lambda: unsubscribe_calls.append(True),
    )

    lifecycle.on_connect()
    lifecycle.on_disconnect()
    assert unsubscribe_calls == []

    lifecycle.on_connect()
    assert room.calls == [
        ("seat-token", True, "client-1"),
        ("seat-token", True, "client-1"),
    ]


def test_delete_marks_offline_and_unsubscribes_once():
    room = FakeRoom()
    unsubscribe_calls = []
    lifecycle = RoomConnection(
        room=room,
        token="seat-token",
        connection_id="client-1",
        unsubscribe=lambda: unsubscribe_calls.append(True),
    )

    lifecycle.on_delete()
    lifecycle.on_delete()

    assert room.calls == [("seat-token", False, "client-1")]
    assert unsubscribe_calls == [True]


def test_spectator_lifecycle_does_not_create_presence():
    room = FakeRoom()
    lifecycle = RoomConnection(room, None, "client-1", lambda: None)

    lifecycle.on_connect()
    lifecycle.on_disconnect()

    assert room.calls == []


def test_stale_disconnect_cannot_revoke_reconnected_page_lease():
    room = FakeRoom()
    lifecycle = RoomConnection(room, "seat-token", "client-1", lambda: None)

    lifecycle.on_connect()  # old socket
    lifecycle.on_connect()  # replacement socket
    lifecycle.on_disconnect()  # late event from old socket

    assert room.calls == [
        ("seat-token", True, "client-1"),
        ("seat-token", True, "client-1"),
    ]


def test_delete_still_unsubscribes_if_room_already_rejects_presence():
    class ExpiredRoom(FakeRoom):
        def mark_connected(self, token, connected, connection_id=None):
            raise RuntimeError("room expired")

    unsubscribe_calls = []
    lifecycle = RoomConnection(
        ExpiredRoom(),
        "stale-token",
        "client-1",
        lambda: unsubscribe_calls.append(True),
    )

    with pytest.raises(RuntimeError, match="expired"):
        lifecycle.on_delete()

    assert unsubscribe_calls == [True]
