"""RESOLVE 结算的场景测试。每条对应 docs/rules.md 的一处裁定（标注 Q 编号）。"""

from engine import (
    BattleScored,
    BonusAdvanced,
    EnergyScored,
    FruitScored,
    GameEnded,
    PeekReplace,
    PeekReplaced,
    Phase,
    PlayerKnocked,
    RecoverPick,
    RecoverTaken,
    WipeScored,
    apply_action,
    legal_actions,
)
from tests.helpers import (
    PEEK,
    RECOVER,
    WIPE,
    assert_conserved,
    commit_all,
    custom_state,
    events_of,
    num,
)


def scores(state):
    return {p.pid: p.score for p in state.players}


# ---------------------------------------------------------------- 战斗（Q1-Q4）

def test_melee_two_players_both_fall_and_score():
    state = custom_state([{}, {}, {}])
    state, events = commit_all(state, {0: num(5), 1: num(5), 2: num(2)})

    knocked = events_of(events, PlayerKnocked)
    assert [(e.pid, e.cause, e.height) for e in knocked] == [(0, "melee", 5), (1, "melee", 5)]
    assert [(e.pid, e.points) for e in events_of(events, BattleScored)] == [(0, 1), (1, 1)]
    # p2 独自存活于最低处 → 能量分（Q16）
    assert [e.pid for e in events_of(events, EnergyScored)] == [2]
    assert scores(state) == {0: 1, 1: 1, 2: 1}
    # 混战的牌进弃堆，存活的牌回手
    assert state.players[0].discard == (num(5),)
    assert state.players[2].discard == ()
    assert state.phase is Phase.COMMIT and state.round_no == 2
    assert_conserved(state)


def test_three_way_melee_scores_n_minus_1():  # Q1
    state = custom_state([{}, {}, {}])
    state, events = commit_all(state, {0: num(4), 1: num(4), 2: num(4)})
    assert [(e.pid, e.points) for e in events_of(events, BattleScored)] == [(0, 2), (1, 2), (2, 2)]
    assert not events_of(events, EnergyScored)  # 无人存活 → 无能量分（Q16）


def test_ambush_adjacent_level_only():  # Q2
    state = custom_state([{}, {}, {}])
    state, events = commit_all(state, {0: num(5), 1: num(4), 2: num(1)})
    knocked = events_of(events, PlayerKnocked)
    assert [(e.pid, e.by_pid, e.cause) for e in knocked] == [(1, 0, "ambush")]
    # p0 与 p2 隔了多层，互不影响；p2 最低 → 能量分
    assert scores(state) == {0: 1, 1: 0, 2: 1}
    assert state.players[0].hand.count(num(5)) == 1  # 埋伏者的牌回手


def test_top_kills_middle_middle_cannot_kill_bottom():  # Q3
    state = custom_state([{}, {}, {}])
    state, events = commit_all(state, {0: num(7), 1: num(6), 2: num(5)})
    knocked = events_of(events, PlayerKnocked)
    assert [(e.pid, e.by_pid) for e in knocked] == [(1, 0)]
    assert scores(state) == {0: 1, 1: 0, 2: 1}  # p2 幸存且最低 → 能量分


def test_ambush_preempts_melee_below():  # Q4
    state = custom_state([{}, {}, {}])
    state, events = commit_all(state, {0: num(5), 1: num(4), 2: num(4)})
    knocked = events_of(events, PlayerKnocked)
    assert [(e.pid, e.by_pid, e.cause) for e in knocked] == [(1, 0, "ambush"), (2, 0, "ambush")]
    battle = events_of(events, BattleScored)
    assert [(e.pid, e.points) for e in battle] == [(0, 2)]  # 下层互相不得分
    assert scores(state) == {0: 3, 1: 0, 2: 0}  # +2 埋伏 +1 能量（唯一存活）


# ---------------------------------------------------------------- 果实与能量

def test_fruit_collect_and_energy():  # Q15/Q16
    state = custom_state([{}, {}, {}], fruit={3: 2})
    state, events = commit_all(state, {0: num(3), 1: num(7), 2: num(1)})
    assert [(e.pid, e.height, e.points) for e in events_of(events, FruitScored)] == [(0, 3, 2)]
    assert [e.pid for e in events_of(events, EnergyScored)] == [2]
    assert scores(state) == {0: 2, 1: 0, 2: 1}
    # 采走的果实清零；结算后第 3 层只剩"下一回合生果"新放的
    from engine import FruitSpawned

    spawned = events_of(events, FruitSpawned)[-1]
    assert next(b.fruit for b in state.branches if b.height == 3) == spawned.placed.count(3)


def test_uncollected_fruit_stays():  # Q15
    state = custom_state([{}, {}, {}], fruit={6: 1})
    state, _ = commit_all(state, {0: num(1), 1: num(2), 2: num(3)})
    # 6 层没人 → 果实留存（叠加上下一回合生果）
    assert next(b.fruit for b in state.branches if b.height == 6) >= 1


# ---------------------------------------------------------------- 特殊卡（Q5-Q13）

def test_wipe_discards_all_numbers_and_scores():  # Q20
    state = custom_state([{}, {}, {}])
    state, events = commit_all(state, {0: WIPE, 1: num(4), 2: num(6)})
    knocked = events_of(events, PlayerKnocked)
    assert [(e.pid, e.cause, e.height) for e in knocked] == [(1, "wipe", None), (2, "wipe", None)]
    assert [(e.pid, e.points) for e in events_of(events, WipeScored)] == [(0, 2)]
    assert not events_of(events, BattleScored)
    assert not events_of(events, EnergyScored)  # Q7：无人上树
    assert state.players[0].removed == (WIPE,)
    assert state.players[1].discard == (num(4),)
    assert_conserved(state)


def test_double_wipe_both_score_full():  # Q5
    state = custom_state([{}, {}, {}])
    state, events = commit_all(state, {0: WIPE, 1: WIPE, 2: num(4)})
    assert [(e.pid, e.points) for e in events_of(events, WipeScored)] == [(0, 1), (1, 1)]


def test_all_specials_wipe_scores_zero():  # Q7
    state = custom_state([{}, {}, {}])
    state, events = commit_all(state, {0: WIPE, 1: WIPE, 2: WIPE})
    assert [(e.pid, e.points) for e in events_of(events, WipeScored)] == [(0, 0), (1, 0), (2, 0)]
    assert scores(state) == {0: 0, 1: 0, 2: 0}


def test_peek_replace_flow():  # Q8/Q9
    state = custom_state([{}, {}, {}])
    state, events = commit_all(state, {0: PEEK, 1: num(4), 2: num(6)})
    assert state.phase is Phase.PEEK_PICK
    assert not events_of(events, PeekReplaced)  # 未补完不亮
    acts = legal_actions(state, 0)
    assert all(isinstance(a, PeekReplace) for a in acts) and len(acts) == 9
    result = apply_action(state, PeekReplace(pid=0, card=num(5)))
    state = result.state
    assert [(e.pid, e.card) for e in events_of(list(result.events), PeekReplaced)] == [(0, num(5))]
    # p2@6 埋伏 p0@5；p1@4 幸存最低 → 能量
    assert scores(state) == {0: 0, 1: 1, 2: 1}
    assert state.players[0].removed == (PEEK,)
    assert num(5) in state.players[0].discard
    assert_conserved(state)


def test_peek_replace_with_wipe():  # Q6/Q9
    state = custom_state([{}, {}, {}])
    state, _ = commit_all(state, {0: PEEK, 1: num(4), 2: num(6)})
    result = apply_action(state, PeekReplace(pid=0, card=WIPE))
    state = result.state
    assert [(e.pid, e.points) for e in events_of(list(result.events), WipeScored)] == [(0, 2)]
    assert state.players[0].removed == (PEEK, WIPE)
    assert_conserved(state)


def test_recover_two_round_flow():  # Q10
    state = custom_state([{}, {}, {}])
    state, _ = commit_all(state, {0: num(5), 1: num(5), 2: num(1)})  # p0/p1 混战弃 N5
    state, _ = commit_all(state, {0: RECOVER, 1: num(3), 2: num(4)})
    assert state.phase is Phase.RECOVER_PICK
    acts = legal_actions(state, 0)
    assert {a.cards for a in acts} == {(), (num(5),)}  # 0 或 1 张（Q11）
    result = apply_action(state, RecoverPick(pid=0, cards=(num(5),)))
    state = result.state
    assert [(e.pid, e.cards) for e in events_of(list(result.events), RecoverTaken)] == [
        (0, (num(5),))
    ]
    p0 = state.players[0]
    assert p0.discard == () and num(5) in p0.hand and RECOVER in p0.hand  # RECOVER 回手（Q12）
    assert_conserved(state)


def test_recover_full_take_is_only_action():  # Q10 防锁死
    all_numbers = tuple(num(v) for v in range(1, 8))
    state = custom_state(
        [{"hand": (WIPE, PEEK, RECOVER), "discard": all_numbers}, {}, {}]
    )
    state, _ = commit_all(state, {0: RECOVER, 1: num(3), 2: num(5)})
    acts = legal_actions(state, 0)
    assert len(acts) == 1 and acts[0].cards == all_numbers
    state = apply_action(state, acts[0]).state
    assert len(state.players[0].hand) == 10  # 7 张数字牌 + WIPE/PEEK + 回手的 RECOVER
    assert_conserved(state)


def test_recover_with_empty_discard_skips():  # Q11
    state = custom_state([{}, {}, {}])
    state, _ = commit_all(state, {0: RECOVER, 1: num(3), 2: num(5)})
    acts = legal_actions(state, 0)
    assert len(acts) == 1 and acts[0].cards == ()
    result = apply_action(state, acts[0])
    assert result.state.phase is Phase.COMMIT  # 顺利进入下一回合，无死锁
    assert_conserved(result.state)


# ---------------------------------------------------------------- 胜利（Q19/Q21）

def test_simultaneous_finish_is_shared_win():  # Q19
    state = custom_state([{"score": 19}, {"score": 19}, {}])
    state, events = commit_all(state, {0: num(5), 1: num(5), 2: num(2)})
    assert state.phase is Phase.GAME_OVER
    assert state.winner_pids == (0, 1)
    assert [e.winner_pids for e in events_of(events, GameEnded)] == [(0, 1)]
    # 终局也执行牌位收尾（Q21）
    assert all(p.committed is None for p in state.players)
    assert_conserved(state)


def test_instant_win_skips_later_steps():
    state = custom_state([{"score": 19}, {}, {}], fruit={4: 3})
    state, events = commit_all(state, {0: WIPE, 1: num(4), 2: num(6)})
    assert state.phase is Phase.GAME_OVER and state.winner_pids == (0,)
    assert state.players[0].score == 20  # 19+2 截断到轨长
    assert not events_of(events, FruitScored)  # 后续步骤全部跳过
    assert not events_of(events, EnergyScored)
    assert_conserved(state)


def test_earlier_step_wins_before_later_step():  # Q19：步骤有先后
    # p0 在混战中到 20；p2 本可采果到 20，但 B 步先于 C 步
    state = custom_state([{"score": 19}, {"score": 19}, {"score": 18}], fruit={1: 2})
    state, _ = commit_all(state, {0: num(5), 1: num(5), 2: num(1)})
    assert state.winner_pids == (0, 1)
    assert state.players[2].score == 18  # 没轮到采果


# ---------------------------------------------------------------- 奖励格

def test_bonus_space_triggers_on_matching_kind():
    state = custom_state([{"score": 2}, {}, {}], fruit={3: 1})
    state, events = commit_all(state, {0: num(3), 1: num(7), 2: num(1)})
    # p0 采果 +1 → 停在 3 号奖励格（果实+1）且本回合得过果实分 → +1
    assert [(e.pid, e.points) for e in events_of(events, BonusAdvanced)] == [(0, 1)]
    assert state.players[0].score == 4


def test_bonus_space_needs_matching_kind():
    state = custom_state([{"score": 2}, {}, {}])
    state, events = commit_all(state, {0: num(1), 1: num(7), 2: num(5)})
    # p0 能量 +1 → 停在 3 号奖励格，但该格要果实分 → 不触发
    assert not events_of(events, BonusAdvanced)
    assert state.players[0].score == 3


# ---------------------------------------------------------------- 非法动作拒绝
# _is_legal 与 legal_actions 的等价性回归：合法侧由随机对局（test_props）覆盖，
# 这里覆盖非法侧——每条对应 _is_legal 的一个拒绝分支。

def _recover_pick_state():
    state = custom_state([{}, {}, {}])
    state, _ = commit_all(state, {0: num(5), 1: num(5), 2: num(1)})  # p0/p1 弃 N5
    state, _ = commit_all(state, {0: RECOVER, 1: RECOVER, 2: num(4)})
    return state  # p0/p1 各自弃堆有一张 N5


def test_recover_pick_rejects_card_not_in_own_discard():
    import pytest

    from engine import IllegalAction

    state = _recover_pick_state()
    with pytest.raises(IllegalAction):
        apply_action(state, RecoverPick(pid=0, cards=(num(3),)))  # N3 不在弃堆


def test_recover_pick_rejects_duplicates_and_excess():
    import pytest

    from engine import IllegalAction

    state = _recover_pick_state()
    with pytest.raises(IllegalAction):
        apply_action(state, RecoverPick(pid=0, cards=(num(5), num(5))))
    all_numbers = tuple(num(v) for v in range(1, 8))
    full = custom_state([{"hand": (WIPE, PEEK, RECOVER), "discard": all_numbers}, {}, {}])
    full, _ = commit_all(full, {0: RECOVER, 1: num(3), 2: num(5)})
    with pytest.raises(IllegalAction):  # 防锁死局面下只取 2 张不合法，必须全取
        apply_action(full, RecoverPick(pid=0, cards=all_numbers[:2]))


def test_peek_replace_rejected_for_non_peek_player():
    import pytest

    from engine import IllegalAction

    state = custom_state([{}, {}, {}])
    state, _ = commit_all(state, {0: PEEK, 1: num(4), 2: num(6)})
    with pytest.raises(IllegalAction):  # p1 出的不是 PEEK
        apply_action(state, PeekReplace(pid=1, card=num(3)))


def test_unknown_pid_rejected_and_legal_actions_empty():
    import pytest

    from engine import CommitCard, IllegalAction

    state = custom_state([{}, {}, {}])
    assert legal_actions(state, pid=99) == []
    with pytest.raises(IllegalAction):
        apply_action(state, CommitCard(pid=99, card=num(1)))
