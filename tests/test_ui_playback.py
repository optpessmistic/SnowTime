"""结算事件分组与动画节奏回归。"""

from engine import (
    BattleScored,
    Card,
    CardKind,
    CardsRevealed,
    EnergyScored,
    FruitScored,
    FruitSpawned,
    PlayerKnocked,
    RevealedPlay,
    ScoreAdvanced,
)
from ui.playback import group_playback_events, playback_delay


def number(value: int) -> Card:
    return Card(kind=CardKind.NUMBER, value=value)


def test_melee_is_one_atomic_knock_step_and_one_atomic_score_step():
    events = [
        CardsRevealed(plays=tuple(RevealedPlay(pid=pid, card=number(4)) for pid in range(3))),
        *(PlayerKnocked(pid=pid, by_pid=None, height=4, cause="melee") for pid in range(3)),
        *(
            event
            for pid in range(3)
            for event in (BattleScored(pid=pid, points=2), ScoreAdvanced(pid=pid, to=2))
        ),
        FruitSpawned(rolls=(3,), placed=(3,)),
    ]

    steps = group_playback_events(events)

    assert [type(step[0]) for step in steps] == [
        CardsRevealed,
        PlayerKnocked,
        BattleScored,
        FruitSpawned,
    ]
    assert len(steps[1]) == 3
    assert len(steps[2]) == 6
    assert playback_delay(steps[0]) >= 1.0
    assert playback_delay(steps[1]) >= 0.8


def test_each_survivor_gain_moves_the_score_in_the_same_frame():
    events = [
        FruitScored(pid=0, height=5, points=2),
        ScoreAdvanced(pid=0, to=2),
        FruitScored(pid=1, height=3, points=1),
        ScoreAdvanced(pid=1, to=1),
        EnergyScored(pid=1),
        ScoreAdvanced(pid=1, to=2),
    ]

    steps = group_playback_events(events)

    assert len(steps) == 3
    assert all(len(step) == 2 for step in steps)
    assert all(isinstance(step[-1], ScoreAdvanced) for step in steps)


def test_unrelated_knockdowns_are_not_merged():
    steps = group_playback_events(
        [
            PlayerKnocked(pid=1, by_pid=0, height=4, cause="ambush"),
            PlayerKnocked(pid=2, by_pid=0, height=4, cause="ambush"),
            PlayerKnocked(pid=3, by_pid=None, height=2, cause="melee"),
        ]
    )

    assert tuple(len(step) for step in steps) == (2, 1)
