"""Regression tests for transient NiceGUI reconnect handling."""

import pytest

from engine import CommitCard, PeekReplace, RecoverPick, apply_action
from server import project, project_spectator
from tests.helpers import PEEK, RECOVER, commit_all, custom_state, num
from ui.online_lifecycle import RoomConnection, same_pending_choice


def test_other_commits_preserve_my_controls_until_i_play():
    state = custom_state([{}, {}, {}])
    first = project(state, 0)
    assert not same_pending_choice(None, first)
    assert same_pending_choice(first, project(state, 0))
    state = apply_action(state, CommitCard(pid=1, card=num(4))).state
    second = project(state, 0)
    assert second.opponents[0].has_committed
    assert same_pending_choice(first, second)
    assert not same_pending_choice(second, project(state, 2))
    assert not same_pending_choice(second, project_spectator(state))
    assert not same_pending_choice(second, second.model_copy(update={"round_no": 2}))
    state = apply_action(state, CommitCard(pid=0, card=num(1))).state
    assert not same_pending_choice(second, project(state, 0))


@pytest.mark.parametrize(
    ("special", "response"),
    [(PEEK, PeekReplace(pid=1, card=num(3))), (RECOVER, RecoverPick(pid=1, cards=()))],
)
def test_parallel_special_choices_are_preserved_only_in_their_own_phase(special, response):
    state = custom_state([{}, {}, {}])
    before = project(state, 0)
    state, _ = commit_all(state, {0: special, 1: special, 2: num(2)})
    picking = project(state, 0)
    assert not same_pending_choice(before, picking)
    state = apply_action(state, response).state
    assert same_pending_choice(picking, project(state, 0))
    state = apply_action(state, project(state, 0).my_actions[0]).state
    assert not same_pending_choice(picking, project(state, 0))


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
