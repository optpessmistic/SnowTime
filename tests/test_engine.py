"""引擎骨架测试（Phase 0 Day 6）：数据结构、合法性校验、纯函数性。"""

import pytest

from engine import (
    Card,
    CardKind,
    CardsRevealed,
    CommitCard,
    GameConfig,
    GameState,
    IllegalAction,
    Phase,
    apply_action,
    legal_actions,
    new_game,
)


def make_state(num_players: int = 3) -> GameState:
    return new_game(GameConfig(num_players=num_players))


def test_new_game_shape():
    state = make_state(3)
    assert state.phase is Phase.COMMIT
    assert len(state.players) == 3
    assert len(state.branches) == 7
    for p in state.players:
        # 默认配置：数字牌 1-7 各一张 + 三张特殊牌
        assert len(p.hand) == 10
        assert p.score == 0
        assert p.committed is None


def test_new_game_deterministic():
    cfg = GameConfig(num_players=4, seed=42)
    assert new_game(cfg) == new_game(cfg)


def test_config_rejects_bad_player_count():
    with pytest.raises(ValueError):
        GameConfig(num_players=2)
    with pytest.raises(ValueError):
        GameConfig(num_players=6)


def test_card_value_only_on_number():
    with pytest.raises(ValueError):
        Card(kind=CardKind.WIPE, value=3)
    with pytest.raises(ValueError):
        Card(kind=CardKind.NUMBER)


def test_legal_actions_one_per_distinct_card():
    state = make_state()
    actions = legal_actions(state, pid=0)
    assert len(actions) == 10
    assert all(isinstance(a, CommitCard) and a.pid == 0 for a in actions)


def test_apply_rejects_card_not_in_hand():
    state = make_state()
    bad = CommitCard(pid=0, card=Card(kind=CardKind.NUMBER, value=99))
    with pytest.raises(IllegalAction):
        apply_action(state, bad)


def test_apply_rejects_double_commit():
    state = make_state()
    action = legal_actions(state, 0)[0]
    state = apply_action(state, action).state
    with pytest.raises(IllegalAction):
        apply_action(state, legal_actions(make_state(), 0)[0])


def test_apply_is_pure():
    state = make_state()
    action = legal_actions(state, 0)[0]
    result = apply_action(state, action)
    # 原状态未被触碰
    assert state.players[0].committed is None
    assert len(state.players[0].hand) == 10
    # 新状态已记录出牌
    assert result.state.players[0].committed == action.card
    assert len(result.state.players[0].hand) == 9


def test_all_committed_reveals_and_auto_resolves():
    """RESOLVE 是瞬时状态：最后一张牌落下即完成整回合结算（无 PEEK/RECOVER 时）。"""
    from engine import FruitSpawned

    state = make_state(3)
    events = ()
    for pid in range(3):
        # 每人出第一个合法动作 = 数字 1 → 三人同层混战
        result = apply_action(state, legal_actions(state, pid)[0])
        state, events = result.state, result.events
    assert state.phase is Phase.COMMIT
    assert state.round_no == 2
    assert isinstance(events[0], CardsRevealed)
    assert sorted(p.pid for p in events[0].plays) == [0, 1, 2]
    assert isinstance(events[-1], FruitSpawned)  # 收尾为下一回合生果


def test_noncommit_action_illegal_in_commit_phase():
    """state-machine.md 第 2 节：不在 legal_actions 内的动作一律 IllegalAction。"""
    from engine import PeekReplace

    state = make_state()
    with pytest.raises(IllegalAction):
        apply_action(state, PeekReplace(pid=0, card=Card(kind=CardKind.NUMBER, value=1)))
