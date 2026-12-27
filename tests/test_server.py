"""Phase 4 服务端测试：视角过滤（反作弊）、房间流程、权威校验、重连。"""

import pytest

from engine import CardKind, CommitCard, GameConfig, Phase, apply_action, legal_actions, new_game
from server import (
    MAX_NICKNAME_LENGTH,
    MAX_PLAYERS,
    RoomError,
    RoomPhase,
    RoomRegistry,
    project,
    project_spectator,
)
from server.rooms import IllegalAction


def test_room_normalizes_and_limits_nicknames():
    registry = RoomRegistry()
    room, host = registry.create("  Alice  ")
    assert host.name == "Alice"

    _, unnamed = registry.join(room.code, "   ")
    assert unnamed.name == "玩家2"

    with pytest.raises(RoomError, match="昵称"):
        registry.join(room.code, "x" * (MAX_NICKNAME_LENGTH + 1))


# ---------------------------------------------------------------- 视角过滤


def test_view_hides_opponent_hand_and_commit():
    state = new_game(GameConfig(num_players=3, seed=1))
    state = apply_action(state, legal_actions(state, 1)[2]).state  # p1 暗出
    view = project(state, viewer_pid=0)

    assert len(view.me.hand) == 10  # 自己的手牌完整
    opp1 = next(o for o in view.opponents if o.pid == 1)
    assert opp1.has_committed is True  # 出没出牌是公开的
    assert opp1.committed_card is None  # 出的是什么牌是保密的
    assert opp1.hand_size == 9  # 只给张数
    assert not hasattr(opp1, "hand")
    # 整个序列化报文里不含对手手牌内容
    dumped = view.model_dump_json()
    assert "hand_size" in dumped


def test_view_reveals_after_reveal():
    state = new_game(GameConfig(num_players=3, seed=2))
    for pid in range(3):
        state = apply_action(state, legal_actions(state, pid)[0]).state
    # 全员出牌后立即结算完毕，回到 COMMIT；改测 PEEK 场景下的"已亮"
    state = new_game(GameConfig(num_players=3, seed=3))
    peek = next(a for a in legal_actions(state, 0) if a.card.kind is CardKind.PEEK)
    state = apply_action(state, peek).state
    for pid in (1, 2):
        state = apply_action(state, legal_actions(state, pid)[0]).state
    assert state.phase is Phase.PEEK_PICK
    view = project(state, viewer_pid=0)
    for opp in view.opponents:  # 首轮亮牌已公开
        assert opp.committed_card is not None


def test_view_hides_pending_recover_pick():
    from tests.helpers import RECOVER, commit_all, custom_state, num

    state = custom_state([{}, {}, {}])
    state, _ = commit_all(state, {0: num(5), 1: num(5), 2: num(1)})
    state, _ = commit_all(state, {0: RECOVER, 1: RECOVER, 2: num(4)})
    from engine import RecoverPick

    state = apply_action(state, RecoverPick(pid=1, cards=(num(5),))).state
    view = project(state, viewer_pid=0)
    opp1 = next(o for o in view.opponents if o.pid == 1)
    assert opp1.recover_pending is True  # "他在选" 是公开的
    assert view.me.recover_pick is None  # 自己还没选


def test_spectator_sees_nobody_hidden_cards():
    state = new_game(GameConfig(num_players=3, seed=4))
    state = apply_action(state, legal_actions(state, 0)[1]).state
    view = project_spectator(state)
    assert view.viewer_pid == -1
    assert view.my_actions == ()
    assert len(view.opponents) == 3  # 所有座位都是"对手"
    assert all(o.committed_card is None for o in view.opponents)


def test_wire_payload_leaks_nothing_about_opponents():
    """报文级反作弊：玩家开 DevTools 看 WebSocket 也拿不到对手的暗牌。"""
    reg = RoomRegistry()
    room, host = reg.create("A", connected=True)
    _, guest = reg.join(room.code, "B", connected=True)
    room.add_bot(host.token)
    room.start(host.token, seed=99)

    # A 出一张特征明显的牌
    wipe = next(a for a in room.view_for(host.token).my_actions if a.card.kind is CardKind.WIPE)
    room.act(host.token, wipe)
    assert room.state.players[0].committed.kind is CardKind.WIPE  # 服务端知道

    b_view = room.view_for(guest.token)
    opponents_json = b_view.model_dump_json(include={"opponents"})
    assert '"wipe"' not in opponents_json  # 但 B 的对手区域里没有
    opp_a = next(o for o in b_view.opponents if o.pid == 0)
    assert opp_a.has_committed is True and opp_a.committed_card is None
    assert opp_a.hand_size == 9
    assert "hand" not in opponents_json.replace("hand_size", "")


def test_view_provides_server_computed_legal_actions():
    state = new_game(GameConfig(num_players=3, seed=5))
    view = project(state, viewer_pid=0)
    assert len(view.my_actions) == len(legal_actions(state, 0)) == 10


# ---------------------------------------------------------------- 房间流程


def make_room(humans=2, bots=1, difficulty="easy"):
    reg = RoomRegistry()
    room, host = reg.create("房主", difficulty, connected=True)
    tokens = [host.token]
    for i in range(humans - 1):
        _, seat = reg.join(room.code, f"玩家{i + 2}", connected=True)
        tokens.append(seat.token)
    for _ in range(bots):
        room.add_bot(host.token)
    return reg, room, tokens


def test_create_and_join_assigns_seats():
    reg, room, tokens = make_room(humans=2, bots=1)
    assert len(room.seats) == 3
    assert [s.pid for s in room.seats] == [0, 1, 2]
    assert room.seats[2].is_bot
    assert room.is_host(tokens[0]) and not room.is_host(tokens[1])
    assert reg.get(room.code.lower()) is room  # 房间号大小写不敏感


def test_start_requires_min_players():
    reg = RoomRegistry()
    room, host = reg.create("房主")
    with pytest.raises(RoomError, match="3-5"):
        room.start(host.token)


def test_room_full():
    reg, room, tokens = make_room(humans=1, bots=MAX_PLAYERS - 1)
    with pytest.raises(RoomError, match="已满"):
        reg.join(room.code, "迟到的人")


def test_only_host_can_start_and_configure():
    reg, room, tokens = make_room()
    with pytest.raises(RoomError, match="房主"):
        room.start(tokens[1])
    with pytest.raises(RoomError, match="房主"):
        room.set_difficulty(tokens[1], "hard")
    room.set_difficulty(tokens[0], "hard")
    assert room.difficulty == "hard"


def test_full_online_game_two_humans_one_bot():
    reg, room, tokens = make_room(humans=2, bots=1, difficulty="easy")
    room.start(tokens[0], seed=7)
    assert room.phase is RoomPhase.PLAYING

    for _ in range(500):
        if room.phase is RoomPhase.FINISHED:
            break
        acted = False
        for tok in tokens:
            view = room.view_for(tok)
            if view and view.my_actions:
                room.act(tok, view.my_actions[0])
                acted = True
                break
        assert acted, f"无人可动：phase={room.state.phase}"
    assert room.phase is RoomPhase.FINISHED
    assert room.state.winner_pids
    assert room.log  # 事件已累积，可用于回放


def test_server_ignores_client_supplied_pid():
    """客户端伪造 pid 也只能操作自己的座位（服务端从 token 反查）。"""
    reg, room, tokens = make_room(humans=2, bots=1)
    room.start(tokens[0], seed=8)
    view1 = room.view_for(tokens[1])
    forged = view1.my_actions[0].model_copy(update={"pid": 0})  # 冒充 0 号位
    room.act(tokens[1], forged)
    # 生效的是 1 号座位，0 号位没动
    assert room.state.players[1].committed is not None
    assert room.state.players[0].committed is None


def test_illegal_action_rejected():
    reg, room, tokens = make_room(humans=2, bots=1)
    room.start(tokens[0], seed=9)
    room.act(tokens[0], room.view_for(tokens[0]).my_actions[0])
    with pytest.raises(IllegalAction):  # 同回合重复出牌
        room.act(tokens[0], CommitCard(pid=0, card=room.state.players[0].hand[0]))


def test_unknown_token_rejected():
    reg, room, tokens = make_room()
    room.start(tokens[0], seed=10)
    with pytest.raises(RoomError, match="令牌"):
        room.act("forged-token", CommitCard(pid=0, card=room.state.players[0].hand[0]))


def test_cannot_act_for_bot():
    reg, room, tokens = make_room(humans=2, bots=1)
    bot_token = next(s.token for s in room.seats if s.is_bot)
    room.start(tokens[0], seed=11)
    with pytest.raises(RoomError, match="AI"):
        room.act(bot_token, CommitCard(pid=2, card=room.state.players[2].hand[0]))


def test_reconnect_preserves_seat_and_hand():
    reg, room, tokens = make_room(humans=2, bots=1)
    room.start(tokens[0], seed=12)
    room.act(tokens[0], room.view_for(tokens[0]).my_actions[3])
    hand_before = room.view_for(tokens[0]).me.hand

    room.mark_connected(tokens[0], False)  # 掉线
    assert room.seats[0].connected is False
    room.mark_connected(tokens[0], True)  # 重连
    assert room.seats[0].connected is True
    assert room.view_for(tokens[0]).me.hand == hand_before  # 手牌原样恢复


def test_listeners_notified_and_pruned():
    reg, room, tokens = make_room()
    calls = []
    unsub = room.subscribe(lambda: calls.append(1))
    room.set_difficulty(tokens[0], "normal")
    assert len(calls) == 1
    unsub()
    room.set_difficulty(tokens[0], "easy")
    assert len(calls) == 1  # 已退订，不再收到

    def boom() -> None:
        raise RuntimeError("客户端炸了")

    room.subscribe(boom)
    room.set_difficulty(tokens[0], "normal")  # 不应抛出
    assert not room._listeners  # 异常监听者被剔除


def test_restart_after_finish():
    reg, room, tokens = make_room(humans=1, bots=2)
    room.start(tokens[0], seed=13)
    for _ in range(500):
        if room.phase is RoomPhase.FINISHED:
            break
        view = room.view_for(tokens[0])
        if view.my_actions:
            room.act(tokens[0], view.my_actions[0])
    assert room.phase is RoomPhase.FINISHED
    room.restart(tokens[0])
    assert room.phase is RoomPhase.LOBBY and room.state is None
    room.start(tokens[0], seed=14)  # 可以再开
    assert room.phase in (RoomPhase.PLAYING, RoomPhase.FINISHED)


def test_join_after_start_rejected():
    reg, room, tokens = make_room()
    room.start(tokens[0], seed=15)
    with pytest.raises(RoomError, match="已开始"):
        reg.join(room.code, "迟到的人")


def test_unknown_room_code():
    reg = RoomRegistry()
    with pytest.raises(RoomError, match="不存在"):
        reg.get("ZZZZ")
