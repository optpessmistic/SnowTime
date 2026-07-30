"""NormalBot 数字牌期望值的闭式回归测试。"""

import pytest

import ai.heuristic as heuristic
from ai import NormalBot
from engine import GameConfig, new_game
from tests.helpers import num


@pytest.mark.parametrize(
    "p_at",
    [
        [0.5],
        [0.25, 0.5, 0.8],
    ],
)
def test_melee_expected_score_counts_each_opponent_probability_once(monkeypatch, p_at):
    """E[同层对手数]=Σp_i；碰撞概率只用于计算丢牌损失。"""
    monkeypatch.setattr(heuristic, "W_ENERGY", 0.0)
    level = 4
    zeroes = [0.0] * len(p_at)
    probs = {
        level - 1: zeroes,
        level: p_at,
        level + 1: zeroes,
    }

    collision_probability = 1.0 - heuristic._prod(1.0 - p for p in p_at)
    expected = sum(p_at) * heuristic.W_BATTLE - collision_probability * heuristic._loss(level)

    assert NormalBot(0)._number_value(level, probs, fruit={}) == pytest.approx(expected)


def test_ambush_reward_requires_surviving_the_level_above(monkeypatch):
    """上层确定存在攻击者时，本层玩家先被击落，不能再获取下层埋伏分。"""
    monkeypatch.setattr(heuristic, "W_ENERGY", 0.0)
    level = 4
    probs = {
        level - 1: [0.0, 1.0],  # 一名确定的下层猎物
        level: [0.0, 0.0],
        level + 1: [1.0, 0.0],  # 另一名确定在上层，会先击落我方
    }

    expected = -heuristic._loss(level)
    assert NormalBot(0)._number_value(level, probs, fruit={}) == pytest.approx(expected)


def test_ambush_preempts_melee_score(monkeypatch):
    """上层孤身攻击者会先击落本层双方，因此我方没有混战得分。"""
    monkeypatch.setattr(heuristic, "W_ENERGY", 0.0)
    level = 4
    probs = {
        level - 1: [0.0, 0.0],
        level: [0.0, 1.0],
        level + 1: [1.0, 0.0],
    }

    assert NormalBot(0)._number_value(level, probs, fruit={}) == pytest.approx(
        -heuristic._loss(level)
    )


def test_multiple_players_above_melee_before_they_can_ambush(monkeypatch):
    """紧邻上层有两人时他们先混战，我方仍可按本层结果结算。"""
    monkeypatch.setattr(heuristic, "W_ENERGY", 0.0)
    level = 4
    probs = {
        level - 1: [0.0, 0.0],
        level: [0.0, 0.0],
        level + 1: [1.0, 1.0],
    }

    assert NormalBot(0)._number_value(level, probs, fruit={}) == pytest.approx(0.0)


def test_recover_value_and_energy_rank_follow_custom_config(monkeypatch):
    config = GameConfig(
        num_players=3,
        number_card_values=(1, 2, 3),
        branch_heights=(1, 2, 3),
        fruit_die_faces=3,
        recover_max_cards=1,
        bonus_spaces=(),
    )
    state = new_game(config)
    player = state.players[0].model_copy(
        update={
            "hand": tuple(c for c in state.players[0].hand if c not in (num(2), num(3))),
            "discard": (num(2), num(3)),
        }
    )
    state = state.model_copy(update={"players": (player, *state.players[1:])})
    bot = NormalBot(0)

    # 非全弃堆时遵守自定义 recover_max_cards=1，而不是硬编码 2。
    deck_size = len(config.number_card_values) + 3
    expected_recover = 0.35 + 0.4 * (deck_size - len(player.hand)) / deck_size - 0.15
    assert bot._recover_value(state) == pytest.approx(expected_recover)

    monkeypatch.setattr(heuristic, "W_FRUIT", 0.0)
    probs = {1: [], 2: [], 3: []}
    # 最高层的粗略能量概率应为 1/3，而非依赖固定 7 层公式。
    assert bot._number_value(3, probs, fruit={}) == pytest.approx(heuristic.W_ENERGY / 3)
