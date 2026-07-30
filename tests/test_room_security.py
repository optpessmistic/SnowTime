"""房间服务层的安全、并发与生命周期回归测试。"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

import server.rooms as rooms_module
from engine import CardKind
from server import (
    ONLINE_SEED_BITS,
    ROOM_CODE_LENGTH,
    RoomError,
    RoomPhase,
    RoomRegistry,
)


def make_human_room(
    registry: RoomRegistry | None = None,
) -> tuple[RoomRegistry, object, list]:
    registry = registry or RoomRegistry()
    room, host = registry.create("A", difficulty="easy", connected=True)
    _, guest_1 = registry.join(room.code, "B", connected=True)
    _, guest_2 = registry.join(room.code, "C", connected=True)
    return registry, room, [host, guest_1, guest_2]


def play_empty_recover_round(room, seats) -> list:
    events = []
    for seat in seats:
        action = next(
            action
            for action in room.view_for(seat.token).my_actions
            if getattr(action, "card", None) is not None and action.card.kind is CardKind.RECOVER
        )
        events.extend(room.act(seat.token, action))
    for seat in seats:
        events.extend(room.act(seat.token, room.view_for(seat.token).my_actions[0]))
    return events


def test_online_seed_uses_independent_128_bit_domains(monkeypatch):
    game_seed = (1 << 127) + 123
    bot_master_seed = (1 << 127) + 456
    generated = iter((game_seed, bot_master_seed))
    requested_bits = []

    def fake_randbits(bits: int) -> int:
        requested_bits.append(bits)
        return next(generated)

    real_make_bot = rooms_module.make_bot
    bot_seeds = []

    def capture_make_bot(difficulty: str, pid: int, seed: int = 0, **kwargs):
        bot_seeds.append(seed)
        return real_make_bot(difficulty, pid, seed=seed, **kwargs)

    monkeypatch.setattr(rooms_module.secrets, "randbits", fake_randbits)
    monkeypatch.setattr(rooms_module, "make_bot", capture_make_bot)

    registry = RoomRegistry()
    room, host = registry.create("host", difficulty="easy", connected=True)
    registry.join(room.code, "guest", connected=True)
    room.add_bot(host.token)
    room.start(host.token)

    assert requested_bits == [ONLINE_SEED_BITS, ONLINE_SEED_BITS]
    assert room.state.config.seed == game_seed
    assert room._bot_master_seed == bot_master_seed
    assert len(bot_seeds) == 1
    assert bot_seeds[0] not in {game_seed, bot_master_seed}


def test_room_code_is_long_and_collision_is_retried(monkeypatch):
    # 第一间 AAAAAAAA；第二间先碰撞 AAAAAAAA，再成功 BBBBBBBB。
    characters = iter("A" * ROOM_CODE_LENGTH * 2 + "B" * ROOM_CODE_LENGTH)
    monkeypatch.setattr(rooms_module.secrets, "choice", lambda _: next(characters))

    registry = RoomRegistry(max_rooms=2, room_ttl_seconds=None)
    first, _ = registry.create("first")
    second, _ = registry.create("second")

    assert first.code == "A" * ROOM_CODE_LENGTH
    assert second.code == "B" * ROOM_CODE_LENGTH
    assert len(first.code) == len(second.code) == ROOM_CODE_LENGTH


def test_registry_capacity_ttl_cleanup_and_explicit_remove():
    now = [100.0]
    registry = RoomRegistry(
        max_rooms=1,
        room_ttl_seconds=10,
        clock=lambda: now[0],
    )
    expired, _ = registry.create("old")

    with pytest.raises(RoomError, match="房间已满"):
        registry.create("overflow")

    now[0] = 111.0
    assert registry.cleanup_expired() == [expired.code]
    assert expired.closed is True
    assert expired.state is None
    assert expired.log == []

    current, _ = registry.create("new")
    assert registry.remove(current.code.lower()) is current
    assert current.closed is True
    assert registry.remove(current.code) is None
    with pytest.raises(RoomError, match="不存在"):
        registry.get(current.code)


def test_room_close_notifies_then_releases_bounded_listeners():
    registry = RoomRegistry(max_listeners=2, room_ttl_seconds=None)
    room, _ = registry.create("host")
    calls = []

    room.subscribe(lambda: calls.append("first"))
    unsubscribe = room.subscribe(lambda: calls.append("second"))
    with pytest.raises(RoomError, match="连接数已达上限"):
        room.subscribe(lambda: None)

    unsubscribe()
    room.subscribe(lambda: calls.append("replacement"))
    registry.remove(room.code)

    assert calls == ["first", "replacement"]
    assert room.closed is True
    assert room._listeners == []


def test_log_is_bounded_but_action_returns_full_events():
    registry = RoomRegistry(
        max_log_events=7,
        max_no_progress_rounds=None,
    )
    _, room, seats = make_human_room(registry)
    room.start(seats[0].token, seed=7)
    all_events = []

    for _ in range(4):
        all_events.extend(play_empty_recover_round(room, seats))

    assert len(all_events) == 20
    assert len(room.log) == 7
    assert room.log == all_events[-7:]
    assert room.recent_events(3) == tuple(all_events[-3:])
    with pytest.raises(ValueError, match="limit"):
        room.recent_events(0)


def test_repeated_empty_recover_rounds_are_stopped_until_progress():
    registry = RoomRegistry(max_no_progress_rounds=3)
    _, room, seats = make_human_room(registry)
    room.start(seats[0].token, seed=8)

    for expected in range(1, 4):
        play_empty_recover_round(room, seats)
        assert room.consecutive_no_progress_rounds == expected

    recover = next(
        action
        for action in room.view_for(seats[0].token).my_actions
        if action.card.kind is CardKind.RECOVER
    )
    with pytest.raises(RoomError, match="连续 3 回合无人得分"):
        room.act(seats[0].token, recover)

    # 每人改出数字牌即可继续；完整回合产生分数后防挂机计数清零。
    for seat in seats:
        number = next(
            action
            for action in room.view_for(seat.token).my_actions
            if action.card.kind is CardKind.NUMBER
        )
        room.act(seat.token, number)
    assert room.consecutive_no_progress_rounds == 0
    assert sum(player.score for player in room.state.players) > 0


def test_connection_ids_prevent_old_socket_from_marking_new_socket_offline():
    _, room, seats = make_human_room()
    guest = seats[1]

    room.mark_connected(guest.token, True, "old-socket")
    room.mark_connected(guest.token, True, "new-socket")
    room.mark_connected(guest.token, False, "old-socket")
    assert room.seat_of(guest.token).connected is True

    room.mark_connected(guest.token, False, "new-socket")
    assert room.seat_of(guest.token).connected is False

    # 旧两参数 API 仍保持直接布尔语义。
    room.mark_connected(guest.token, True)
    assert room.seat_of(guest.token).connected is True


def test_connected_human_can_claim_host_after_disconnect_grace():
    now = [200.0]
    registry = RoomRegistry(
        clock=lambda: now[0],
        host_claim_grace_seconds=30,
    )
    _, room, seats = make_human_room(registry)
    host, guest = seats[:2]
    room.mark_connected(host.token, False)

    with pytest.raises(RoomError, match="宽限期"):
        room.claim_host(guest.token)

    now[0] = 231.0
    room.claim_host(guest.token)
    assert room.host_token == guest.token
    assert room.is_host(guest.token)
    assert not room.is_host(host.token)


def test_offline_human_blocks_start_and_host_can_abort_to_recover():
    _, room, seats = make_human_room()
    host, guest = seats[:2]
    room.mark_connected(guest.token, False)

    with pytest.raises(RoomError, match="玩家掉线"):
        room.start(host.token, seed=9)

    room.mark_connected(guest.token, True)
    room.start(host.token, seed=9)
    assert room.phase is RoomPhase.PLAYING

    room.abort(host.token)
    assert room.phase is RoomPhase.LOBBY
    assert room.state is None
    room.remove_seat(host.token, guest.pid)


def test_new_human_seat_is_pending_until_page_connection():
    registry = RoomRegistry()
    room, host = registry.create("host")
    _, guest = registry.join(room.code, "guest")
    room.add_bot(host.token)

    assert host.connected is guest.connected is False
    with pytest.raises(RoomError, match="玩家掉线"):
        room.start(host.token, seed=11)

    room.mark_connected(host.token, True, "host-page")
    room.mark_connected(guest.token, True, "guest-page")
    room.start(host.token, seed=11)
    assert room.phase is RoomPhase.PLAYING


def test_room_actions_are_serialized_across_threads(monkeypatch):
    _, room, seats = make_human_room()
    room.start(seats[0].token, seed=10)
    actions = [room.view_for(seat.token).my_actions[0] for seat in seats[:2]]

    real_apply_action = rooms_module.apply_action
    counter_lock = threading.Lock()
    active_calls = 0
    max_active_calls = 0

    def slow_apply_action(state, action):
        nonlocal active_calls, max_active_calls
        with counter_lock:
            active_calls += 1
            max_active_calls = max(max_active_calls, active_calls)
        try:
            time.sleep(0.02)
            return real_apply_action(state, action)
        finally:
            with counter_lock:
                active_calls -= 1

    monkeypatch.setattr(rooms_module, "apply_action", slow_apply_action)
    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [
            executor.submit(room.act, seat.token, action)
            for seat, action in zip(seats[:2], actions, strict=True)
        ]
        for future in futures:
            future.result(timeout=2)

    assert max_active_calls == 1
    assert room.state.players[0].committed is not None
    assert room.state.players[1].committed is not None
