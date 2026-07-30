"""GameConfig 与 GameState 入口校验的回归测试。"""

from __future__ import annotations

import pytest

from engine import (
    BonusSpace,
    Branch,
    Card,
    CardKind,
    GameConfig,
    GameState,
    PointKind,
    legal_actions,
    new_game,
)
from tests.helpers import RECOVER, commit_all, num


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("track_length", 0),
        ("recover_max_cards", 0),
        ("recover_max_cards", -1),
        ("fruit_supply", 0),
        ("fruit_dice", 0),
        ("fruit_die_faces", 0),
    ],
)
def test_config_rejects_non_positive_limits(field: str, value: int):
    with pytest.raises(ValueError):
        GameConfig(num_players=3, **{field: value})


@pytest.mark.parametrize(
    "overrides",
    [
        {"number_card_values": ()},
        {"branch_heights": ()},
        {"number_card_values": (1, 1, 2, 3, 4, 5, 6, 7)},
        {"branch_heights": (1, 1, 2, 3, 4, 5, 6, 7)},
        {"number_card_values": (0, 1, 2, 3, 4, 5, 6)},
        {"branch_heights": (0, 1, 2, 3, 4, 5, 6)},
        {"number_card_values": (1, 2, 3, 4, 5, 6)},
    ],
)
def test_config_rejects_empty_duplicate_non_positive_or_mismatched_layout(overrides):
    with pytest.raises(ValueError):
        GameConfig(num_players=3, **overrides)


def test_config_rejects_dice_positions_without_branches():
    with pytest.raises(ValueError, match="不存在的树层"):
        GameConfig(
            num_players=3,
            number_card_values=(1, 2, 4),
            branch_heights=(1, 2, 4),
            fruit_die_faces=3,
            recover_max_cards=2,
        )


def test_config_rejects_recover_limit_larger_than_number_deck():
    with pytest.raises(ValueError, match="不得超过数字牌数量"):
        GameConfig(num_players=3, recover_max_cards=8)


def test_new_game_revalidates_config_copied_without_validation():
    config = GameConfig(num_players=3).model_copy(update={"recover_max_cards": 0})
    with pytest.raises(ValueError):
        new_game(config)


def test_config_rejects_invalid_bonus_spaces():
    with pytest.raises(ValueError, match="pos 不得重复"):
        GameConfig(
            num_players=3,
            bonus_spaces=(
                BonusSpace(pos=3, kind=PointKind.FRUIT, amount=1),
                BonusSpace(pos=3, kind=PointKind.BATTLE, amount=2),
            ),
        )
    with pytest.raises(ValueError, match="必须位于终点之前"):
        GameConfig(
            num_players=3,
            track_length=5,
            bonus_spaces=(BonusSpace(pos=5, kind=PointKind.FRUIT, amount=1),),
        )
    with pytest.raises(ValueError):
        BonusSpace(pos=0, kind=PointKind.FRUIT, amount=1)
    with pytest.raises(ValueError):
        BonusSpace(pos=1, kind=PointKind.FRUIT, amount=0)


def test_default_and_valid_custom_configs_still_build_games():
    default_state = new_game(GameConfig(num_players=3))
    assert len(default_state.players) == 3
    assert tuple(branch.height for branch in default_state.branches) == tuple(range(1, 8))

    custom = GameConfig(
        num_players=3,
        number_card_values=(3, 2, 1),
        branch_heights=(3, 2, 1),
        fruit_die_faces=3,
        recover_max_cards=1,
        track_length=5,
        bonus_spaces=(BonusSpace(pos=2, kind=PointKind.ENERGY, amount=1),),
    )
    custom_state = new_game(custom)
    assert tuple(branch.height for branch in custom_state.branches) == (3, 2, 1)


def test_minimum_valid_recover_limit_cannot_deadlock_recover_pick():
    state = new_game(GameConfig(num_players=3, recover_max_cards=1))
    state, _ = commit_all(state, {0: num(1), 1: num(1), 2: num(7)})
    state, _ = commit_all(state, {0: RECOVER, 1: num(2), 2: num(4)})

    actions = legal_actions(state, 0)
    assert {action.cards for action in actions} == {(), (num(1),)}
    assert all(not legal_actions(state, pid) for pid in (1, 2))


def _rebuild_state(state: GameState, **updates) -> GameState:
    values = {
        "config": state.config,
        "round_no": state.round_no,
        "phase": state.phase,
        "players": state.players,
        "branches": state.branches,
        "winner_pids": state.winner_pids,
        "peek_done_pids": state.peek_done_pids,
    }
    values.update(updates)
    return GameState(**values)


def test_state_rejects_invalid_pid_branch_and_score_shape():
    state = new_game(GameConfig(num_players=3))

    duplicate_pid = state.players[1].model_copy(update={"pid": 0})
    with pytest.raises(ValueError, match="座位序"):
        _rebuild_state(state, players=(state.players[0], duplicate_pid, state.players[2]))

    with pytest.raises(ValueError, match="branch_heights"):
        _rebuild_state(state, branches=tuple(reversed(state.branches)))

    over_track = state.players[0].model_copy(update={"score": state.config.track_length + 1})
    with pytest.raises(ValueError, match="track_length"):
        _rebuild_state(state, players=(over_track, *state.players[1:]))


def test_state_and_leaf_models_reject_invalid_counts():
    state = new_game(GameConfig(num_players=3))
    too_much_fruit = (
        Branch(height=1, fruit=state.config.fruit_supply + 1),
        *state.branches[1:],
    )
    with pytest.raises(ValueError, match="果实总数"):
        _rebuild_state(state, branches=too_much_fruit)

    with pytest.raises(ValueError):
        Branch(height=0)
    with pytest.raises(ValueError):
        Branch(height=1, fruit=-1)
    with pytest.raises(ValueError):
        Card(kind=CardKind.NUMBER, value=0)
