"""果实供应不足时的掷骰数量与确定性回归测试。"""

from __future__ import annotations

import random

import pytest

from engine import FruitSpawned, GameConfig, new_game
from tests.helpers import WIPE, commit_all, custom_state, events_of


def _finish_round_with_fruit(
    *, existing_fruit: int, fruit_supply: int, fruit_dice: int = 2, seed: int = 0
):
    config = GameConfig(
        num_players=3,
        fruit_supply=fruit_supply,
        fruit_dice=fruit_dice,
        seed=seed,
    )
    state = custom_state([{}, {}, {}], fruit={1: existing_fruit}, config=config)
    state, events = commit_all(state, {0: WIPE, 1: WIPE, 2: WIPE})
    spawned = events_of(events, FruitSpawned)
    assert len(spawned) == 1
    return state, spawned[0]


@pytest.mark.parametrize(
    ("existing_fruit", "fruit_supply", "fruit_dice", "expected_rolls"),
    [
        (15, 15, 2, 0),
        (14, 15, 2, 1),
        (13, 15, 4, 2),
        (10, 15, 3, 3),
    ],
)
def test_roll_count_is_limited_by_remaining_supply(
    existing_fruit: int,
    fruit_supply: int,
    fruit_dice: int,
    expected_rolls: int,
):
    state, spawned = _finish_round_with_fruit(
        existing_fruit=existing_fruit,
        fruit_supply=fruit_supply,
        fruit_dice=fruit_dice,
    )

    assert len(spawned.rolls) == expected_rolls
    assert len(spawned.placed) == expected_rolls
    assert sum(branch.fruit for branch in state.branches) == existing_fruit + expected_rolls


def test_one_remaining_token_uses_one_die_without_low_roll_bias():
    state, spawned = _finish_round_with_fruit(
        existing_fruit=14,
        fruit_supply=15,
        fruit_dice=2,
        seed=0,
    )

    # Random("0:2") 的前两次结果为 4、3。旧实现掷满两颗并排序后会错误地放到 3 层；
    # 正确实现只掷第一颗，因此事件和落点都必须是 4。
    assert spawned.rolls == (4,)
    assert spawned.placed == (4,)
    assert next(branch.fruit for branch in state.branches if branch.height == 4) == 1


def test_initial_spawn_also_limits_dice_and_remains_deterministic():
    config = GameConfig(num_players=3, fruit_supply=1, fruit_dice=2, seed=1)

    first = new_game(config)
    second = new_game(config)
    expected_height = random.Random("1:1").randint(1, config.fruit_die_faces)

    assert first == second
    assert sum(branch.fruit for branch in first.branches) == 1
    assert next(branch.height for branch in first.branches if branch.fruit == 1) == expected_height


def test_spawn_event_is_deterministic_for_supply_limited_round():
    first_state, first_event = _finish_round_with_fruit(
        existing_fruit=13,
        fruit_supply=15,
        fruit_dice=4,
        seed=23,
    )
    second_state, second_event = _finish_round_with_fruit(
        existing_fruit=13,
        fruit_supply=15,
        fruit_dice=4,
        seed=23,
    )

    assert first_event == second_event
    assert first_state == second_state
