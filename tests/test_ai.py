"""Phase 2 AI 测试：合法性、信息卫生（determinize）、确定性、强度排序。"""

import random

import pytest

from ai import EasyBot, HardBot, NormalBot, determinize, make_bot
from ai.arena import run_arena
from engine import (
    CardKind,
    CommitCard,
    GameConfig,
    Phase,
    apply_action,
    legal_actions,
    new_game,
)
from tests.helpers import assert_conserved


def drive_full_game(difficulty: str, seed: int = 0, **kwargs):
    bots = {pid: make_bot(difficulty, pid, seed=seed * 10 + pid, **kwargs) for pid in range(3)}
    state = new_game(GameConfig(num_players=3, seed=seed))
    for _ in range(5000):
        if state.phase is Phase.GAME_OVER:
            return state
        pid = next(p.pid for p in state.players if legal_actions(state, p.pid))
        state = apply_action(state, bots[pid].choose(state)).state
        assert_conserved(state)
    raise AssertionError(f"{difficulty} 对局未终局")


def test_easy_bot_completes_games():
    for seed in range(3):
        assert drive_full_game("easy", seed).winner_pids


def test_normal_bot_completes_games():
    for seed in range(3):
        assert drive_full_game("normal", seed).winner_pids


def test_hard_bot_completes_game():
    state = drive_full_game("hard", 0, playout_budget=12, time_budget_ms=None)
    assert state.winner_pids


def test_determinize_samples_hidden_and_conserves():
    state = new_game(GameConfig(num_players=3, seed=1))
    # p1 暗出一张（对 p0 隐藏）；p2 未出
    state = apply_action(state, legal_actions(state, 1)[3]).state
    true_committed = state.players[1].committed
    rng = random.Random(7)
    seen = set()
    for _ in range(30):
        d = determinize(state, viewer=0, rng=rng)
        assert_conserved(d)
        assert d.players[0] == state.players[0]  # viewer 自身不动
        assert d.players[2] == state.players[2]  # 未出牌的对手不动
        g = d.players[1].committed
        assert g is not None and g not in d.players[1].hand
        seen.add((g.kind, g.value))
    # 采样应覆盖多种猜测，而非总是猜中真牌（那等于作弊）
    assert len(seen) > 3
    assert (true_committed.kind, true_committed.value) in {
        (c.kind, c.value) for c in [*state.players[1].hand, true_committed]
    }


def test_determinize_leaves_public_committed_alone():
    """PEEK_PICK 阶段首轮亮牌是公开的，不得被重采样。"""
    state = new_game(GameConfig(num_players=3, seed=2))
    peek = CommitCard(pid=0, card=next(c for c in state.players[0].hand if c.kind is CardKind.PEEK))
    state = apply_action(state, peek).state
    for pid in (1, 2):
        num_act = next(a for a in legal_actions(state, pid) if a.card.kind is CardKind.NUMBER)
        state = apply_action(state, num_act).state
    assert state.phase is Phase.PEEK_PICK
    d = determinize(state, viewer=0, rng=random.Random(3))
    assert d.players[1].committed == state.players[1].committed  # 已亮 → 原样
    assert d.players[2].committed == state.players[2].committed


def test_determinize_redacts_pending_recover_pick():
    """对手已选未亮的治疗师取牌选择是隐藏信息，必须抹掉重采样。"""
    from engine import RecoverPick
    from tests.helpers import RECOVER, commit_all, custom_state, num

    state = custom_state([{}, {}, {}])
    state, _ = commit_all(state, {0: num(5), 1: num(5), 2: num(1)})  # p0/p1 弃 N5
    state, _ = commit_all(state, {0: RECOVER, 1: RECOVER, 2: num(4)})
    state = apply_action(state, RecoverPick(pid=1, cards=(num(5),))).state
    assert state.players[1].recover_pick is not None
    d = determinize(state, viewer=0, rng=random.Random(1))
    assert d.players[1].recover_pick is None  # p0 不可知 p1 的选择
    assert d.players[0].recover_pick == state.players[0].recover_pick  # 自己的保留


def test_hard_bot_deterministic_given_seed():
    state = new_game(GameConfig(num_players=3, seed=5))
    a1 = HardBot(0, seed=9, playout_budget=24, time_budget_ms=None).choose(state)
    a2 = HardBot(0, seed=9, playout_budget=24, time_budget_ms=None).choose(state)
    assert a1 == a2


def test_bots_only_return_legal_actions():
    state = new_game(GameConfig(num_players=3, seed=8))
    hard = HardBot(0, 1, playout_budget=6, time_budget_ms=None)
    for bot in (EasyBot(0, 1), NormalBot(0, 1), hard):
        assert bot.choose(state) in legal_actions(state, 0)


@pytest.mark.parametrize("players", [3, 4, 5])
def test_normal_mixed_strategy_breaks_symmetric_opening_lockstep(players):
    """分别检测全桌同步与局部撞层，特殊牌不能稀释数字牌的碰撞比例。"""

    all_same_level = 0
    pairs = collisions = 0
    samples = 150
    for seed in range(samples):
        state = new_game(GameConfig(num_players=players, seed=seed))
        levels: list[int] = []
        for pid in range(players):
            action = NormalBot(pid, seed=seed * 100 + pid).choose(state)
            level = action.card.value
            if level is not None:
                pairs += len(levels)
                collisions += levels.count(level)
                levels.append(level)
            state = apply_action(state, action).state
        all_same_level += len(levels) == players and len(set(levels)) == 1

    # 同一果实热点仍然可以吸引多人，禁止碰撞会破坏混战规则。
    assert all_same_level < samples * 0.16
    assert pairs >= samples and 0 < collisions < pairs * 0.45


@pytest.mark.parametrize(
    "kwargs",
    [
        {"playout_budget": 0},
        {"time_budget_ms": 0},
        {"playout_rounds": 0},
    ],
)
def test_hard_bot_rejects_non_positive_budgets(kwargs):
    with pytest.raises(ValueError):
        HardBot(0, **kwargs)


def test_hard_beats_easy_small_arena():
    """固定 seed 的小型对战：hard 每席胜率应显著高于随机基线 1/3。"""
    r = run_arena(["hard", "easy", "easy"], games=9, playouts=40, time_budget_ms=None)
    assert r["win_share"]["hard"] >= 0.5  # hard 1 席 vs easy 2 席


def test_normal_beats_easy_small_arena():
    r = run_arena(["normal", "easy", "easy"], games=30)
    assert r["win_share"]["normal"] >= 0.45  # 启发式 1 席应稳压随机基线 1/3
