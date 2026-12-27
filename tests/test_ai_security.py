"""AI 信息集安全回归：隐藏牌和未来机会事件都不得进入 Hard 决策。"""

import random

import ai.mcts as mcts
from ai import HardBot, NormalBot, determinize
from engine import GameConfig, apply_action, legal_actions, new_game
from server.views import project


def test_hard_is_invariant_to_opponent_hidden_committed():
    """同一公开观察下，真实暗牌及其在权威 hand tuple 中的位置均不可影响决策。"""
    base = new_game(GameConfig(num_players=3, seed=8))
    p1_actions = legal_actions(base, 1)
    hidden_n1 = apply_action(base, p1_actions[0]).state
    hidden_n2 = apply_action(base, p1_actions[1]).state

    assert project(hidden_n1, 0) == project(hidden_n2, 0)
    assert determinize(hidden_n1, 0, random.Random(7)) == determinize(
        hidden_n2, 0, random.Random(7)
    )

    action_n1 = HardBot(0, seed=0, playout_budget=10, time_budget_ms=None).choose(hidden_n1)
    action_n2 = HardBot(0, seed=0, playout_budget=10, time_budget_ms=None).choose(hidden_n2)
    assert action_n1 == action_n2


def test_normal_is_invariant_to_opponent_hidden_committed():
    """混合策略也只能依赖公开信息；同 seed 下隐藏真牌不改变抽样结果。"""

    base = new_game(GameConfig(num_players=3, seed=8))
    hidden_n1 = apply_action(base, legal_actions(base, 1)[0]).state
    hidden_n2 = apply_action(base, legal_actions(base, 1)[1]).state

    assert project(hidden_n1, 0) == project(hidden_n2, 0)
    action_n1 = NormalBot(0, seed=23).choose(hidden_n1)
    action_n2 = NormalBot(0, seed=23).choose(hidden_n2)
    assert action_n1 == action_n2


def test_hard_is_invariant_to_unrevealed_authority_seed():
    """当前观察相同但权威骰子 seed 不同时，Hard 仍须得到同一个策略动作。"""
    seed_0 = new_game(GameConfig(num_players=3, seed=0))
    seed_26 = new_game(GameConfig(num_players=3, seed=26))

    assert project(seed_0, 0) == project(seed_26, 0)
    action_0 = HardBot(0, seed=4242, playout_budget=20, time_budget_ms=None).choose(seed_0)
    action_26 = HardBot(0, seed=4242, playout_budget=20, time_budget_ms=None).choose(seed_26)
    assert action_0 == action_26


def test_hard_uses_common_simulated_chance_seed_per_sample(monkeypatch):
    """每个样本的候选动作共享模拟骰子 seed，且该序列不来自权威 seed。"""
    seed_0 = new_game(GameConfig(num_players=3, seed=0))
    seed_26 = new_game(GameConfig(num_players=3, seed=26))
    actions_per_sample = len(legal_actions(seed_0, 0))

    def collect_chance_seeds(state):
        seen: list[int] = []

        def fake_playout(simulated, *_args, **_kwargs):
            seen.append(simulated.config.seed)
            return 0.5

        monkeypatch.setattr(mcts, "playout", fake_playout)
        HardBot(
            0,
            seed=4242,
            playout_budget=2 * actions_per_sample,
            time_budget_ms=None,
        ).choose(state)
        return seen

    trace_0 = collect_chance_seeds(seed_0)
    trace_26 = collect_chance_seeds(seed_26)

    assert trace_0 == trace_26
    assert len(trace_0) == 2 * actions_per_sample
    first, second = (
        trace_0[:actions_per_sample],
        trace_0[actions_per_sample:],
    )
    assert len(set(first)) == len(set(second)) == 1
    assert first[0] != second[0]


def test_hard_discards_unpaired_playout_budget_remainder(monkeypatch):
    """N+1 的预算只能提交一个完整 N 候选批次，不能偏袒首个候选。"""
    state = new_game(GameConfig(num_players=3, seed=17))
    action_count = len(legal_actions(state, 0))
    chance_seeds = []

    def fake_playout(simulated, *_args, **_kwargs):
        chance_seeds.append(simulated.config.seed)
        return 0.5

    monkeypatch.setattr(mcts, "playout", fake_playout)
    HardBot(
        0,
        seed=99,
        playout_budget=action_count + 1,
        time_budget_ms=None,
    ).choose(state)

    assert len(chance_seeds) == action_count
    assert len(set(chance_seeds)) == 1


def test_hard_determinizes_once_per_paired_sample(monkeypatch):
    """同一样本的所有候选必须复用同一个确定化局面，避免重复构造。"""
    state = new_game(GameConfig(num_players=3, seed=19))
    action_count = len(legal_actions(state, 0))
    calls = 0
    real_determinize = mcts.determinize

    def counting_determinize(*args, **kwargs):
        nonlocal calls
        calls += 1
        return real_determinize(*args, **kwargs)

    monkeypatch.setattr(mcts, "determinize", counting_determinize)
    monkeypatch.setattr(mcts, "playout", lambda *_args, **_kwargs: 0.5)
    HardBot(
        0,
        seed=7,
        playout_budget=3 * action_count,
        time_budget_ms=None,
    ).choose(state)

    assert calls == 3
