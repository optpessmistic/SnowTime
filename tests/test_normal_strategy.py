"""普通 AI 的公开信息、关键换牌、治疗师和多人局回归。"""

import ai.heuristic as heuristic
from ai import NormalBot
from engine import (
    BonusSpace,
    GameConfig,
    PeekReplace,
    PointKind,
    RecoverPick,
    apply_action,
    new_game,
)
from tests.helpers import PEEK, RECOVER, WIPE, commit_all, custom_state, full_hand, num


def _hand_without(*cards):
    return tuple(c for c in full_hand() if c not in cards)


def test_hotspots_only_raise_risk_from_opponents_with_that_number():
    player = {"hand": _hand_without(num(3)), "discard": (num(3),)}
    state = custom_state([{}, player, {}], {3: 4})
    probs = NormalBot(0)._level_probs(state)
    assert probs[3][0] == 0.0
    assert probs[3][1] > probs[4][1]
    assert all(0 < sum(column) < 1 for column in zip(*probs.values(), strict=True))


def test_observer_takes_a_guaranteed_win_through_a_custom_bonus():
    config = GameConfig(
        num_players=3,
        track_length=5,
        bonus_spaces=(BonusSpace(pos=3, kind=PointKind.FRUIT, amount=2),),
    )
    state = custom_state([{}, {}, {}], {6: 3}, config)
    state, _ = commit_all(state, {0: PEEK, 1: num(1), 2: num(2)})
    for seed in range(10):
        action = NormalBot(0, seed).choose(state)
        assert action.card == num(6)
        assert apply_action(state, action).state.winner_pids == (0,)


def test_observer_simulates_without_using_authoritative_future_dice(monkeypatch):
    config = GameConfig(num_players=3, seed=831)
    state = custom_state([{}, {}, {}], {1: 2, 3: 1}, config)
    state, _ = commit_all(state, {0: PEEK, 1: num(3), 2: RECOVER})
    simulation_seeds = set()

    def record_seed(simulation, action):
        simulation_seeds.add(simulation.config.seed)
        return apply_action(simulation, action)

    monkeypatch.setattr(heuristic, "apply_action", record_seed)
    action = NormalBot(0).choose(state)
    other = state.model_copy(update={"config": config.model_copy(update={"seed": 832})})
    assert action == NormalBot(0).choose(other)
    assert simulation_seeds and not simulation_seeds.intersection({831, 832})


def test_observer_cuts_off_the_leader_before_harvest():
    me = {"hand": _hand_without(WIPE), "removed": (WIPE,)}
    state = custom_state([me, {"score": 19}, {}], {2: 5, 4: 1})
    state, _ = commit_all(state, {0: PEEK, 1: num(4), 2: num(1)})
    # 虽然第 2 层有 5 个果实，但只有从第 5 层埋伏才可阻止第 4 层先采果获胜。
    assert NormalBot(0).choose(state).card == num(5)


def test_observer_avoids_feeding_a_revealed_blizzard():
    state = custom_state([{}, {}, {}], {3: 5})
    state, _ = commit_all(state, {0: PEEK, 1: WIPE, 2: RECOVER})
    assert NormalBot(0).choose(state).card == RECOVER


def test_other_observers_unrevealed_replacements_do_not_affect_choice():
    state = custom_state([{}, {}, {}], {1: 2, 6: 1})
    state, _ = commit_all(state, {0: PEEK, 1: PEEK, 2: num(3)})
    hidden = [
        apply_action(state, PeekReplace(pid=1, card=card)).state
        for card in (num(1), num(4), WIPE, RECOVER)
    ]
    for seed in range(12):
        assert len({NormalBot(0, seed).choose(s) for s in [state, *hidden]}) == 1


def test_healer_ignores_harvested_fruit_and_unrevealed_recoveries():
    discarded = (num(1), num(2), num(5), num(7))
    player = {"hand": _hand_without(*discarded), "discard": discarded}
    state = custom_state([player, player, {}], {1: 3, 5: 6})
    state, _ = commit_all(state, {0: RECOVER, 1: RECOVER, 2: num(5)})
    # 第 5 层即将被采空。取回第 1 层可采果，第 2 层可埋伏采果者。
    for cards in [(), (num(1),), (num(2), num(5))]:
        hidden = apply_action(state, RecoverPick(pid=1, cards=cards)).state
        assert NormalBot(0).choose(hidden).cards == (num(1), num(2))


def test_healer_saves_observer_when_only_healer_can_replace_it():
    state = custom_state(
        [
            {
                "hand": (PEEK, RECOVER),
                "discard": tuple(num(v) for v in range(1, 8)),
                "removed": (WIPE,),
            },
            {"score": 19},
            {},
        ]
    )
    assert NormalBot(0).choose(state).card == RECOVER


def test_five_player_openings_do_not_all_spend_blizzard():
    all_blizzards = 0
    for seed in range(60):
        state = new_game(GameConfig(num_players=5, seed=seed))
        plays = [NormalBot(pid, seed * 100 + pid).choose(state).card for pid in range(5)]
        all_blizzards += all(c == WIPE for c in plays)
    # 原先多数五人开局会全员打空暴风雪。
    assert all_blizzards < 10
