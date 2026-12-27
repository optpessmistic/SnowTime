"""困难 AI 的公开信息约束、决策与模拟边界。"""

from ai import HardBot, mcts
from engine import GameConfig, PeekReplace, Phase, apply_action, new_game
from tests.helpers import PEEK, RECOVER, WIPE, commit_all, custom_state, full_hand, num


def hard(seed=0):
    return HardBot(0, seed=seed, playout_budget=40, time_budget_ms=None)


def test_hard_is_independent_of_commit_order_and_hidden_cards():
    opening = new_game(GameConfig(num_players=3, seed=9))
    late, _ = commit_all(opening, {1: WIPE, 2: num(2)})
    for seed in range(4):
        assert hard(seed).choose(opening) == hard(seed).choose(late)


def test_hard_cannot_see_another_observers_replacement():
    before, _ = commit_all(custom_state([{}, {}, {}], {3: 3}), {0: PEEK, 1: PEEK, 2: num(2)})
    assert before.phase is Phase.PEEK_PICK
    expected = hard().choose(before)
    for hidden in (num(3), WIPE, RECOVER):
        after = apply_action(before, PeekReplace(pid=1, card=hidden)).state
        assert hard().choose(after) == expected


def test_hard_compares_all_candidates_at_same_round_boundary(monkeypatch):
    """直接计分、还需补牌和等待治疗师的动作都只结算当前回合。"""
    state = new_game(GameConfig(num_players=3, seed=2))
    boundaries = []
    evaluate = mcts._position_value

    def record(after, viewer):
        boundaries.append((after.phase, after.round_no))
        return evaluate(after, viewer)

    monkeypatch.setattr(mcts, "_position_value", record)
    hard().choose(state)
    assert boundaries == [(Phase.COMMIT, 2)] * 40


def test_hard_scores_a_win_with_known_fruit_and_exhausted_opponents():
    empty = {
        "hand": (RECOVER,),
        "discard": tuple(num(i) for i in range(1, 8)),
        "removed": (WIPE, PEEK),
    }
    state = custom_state(
        [
            {"score": 16, "hand": tuple(c for c in full_hand() if c != PEEK), "removed": (PEEK,)},
            empty,
            empty,
        ],
        {5: 3, 1: 2},
    )
    assert hard().choose(state).card == num(5)


def test_hard_never_skips_opening_with_an_empty_discard():
    for players in (3, 4, 5):
        state = new_game(GameConfig(num_players=players, seed=1))
        assert hard().choose(state).card != RECOVER


def test_hard_uses_fallback_if_budget_cannot_cover_one_batch(monkeypatch):
    state = new_game(GameConfig(num_players=3))

    def unexpected(*_args, **_kwargs):
        raise AssertionError("预算不够完整批次时不应启动推演")

    monkeypatch.setattr(mcts, "playout", unexpected)
    assert HardBot(0, playout_budget=2).choose(state).card in state.players[0].hand
