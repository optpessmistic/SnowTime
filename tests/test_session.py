"""GameSession（Phase 3 前端控制器）测试。"""

import pytest

from engine import (
    CardKind,
    CardsRevealed,
    CommitCard,
    GameEnded,
    IllegalAction,
    Phase,
)
from tests.helpers import assert_conserved
from ui.i18n import describe_event
from ui.session import GameSession


def play_full_game(session: GameSession, max_turns: int = 500):
    events = []
    for _ in range(max_turns):
        if session.game_over:
            return events
        acts = session.human_actions()
        assert acts, f"轮到人类却无动作可选：phase={session.state.phase}"
        events.extend(session.submit(acts[0]))
        assert_conserved(session.state)
    raise AssertionError("对局未终局")


def test_full_game_vs_easy_completes():
    session = GameSession(3, "easy", seed=1)
    events = play_full_game(session)
    assert session.game_over and session.state.winner_pids
    assert any(isinstance(e, GameEnded) for e in events)
    assert any(isinstance(e, CardsRevealed) for e in events)


def test_full_game_vs_normal_completes():
    session = GameSession(4, "normal", seed=2)
    play_full_game(session)
    assert session.game_over


def test_submit_returns_control_at_human_input_points():
    session = GameSession(3, "easy", seed=3)
    while not session.game_over:
        acts = session.human_actions()
        session.submit(acts[0])
        # submit 归还控制权时：要么终局，要么必然轮到人类
        assert session.game_over or session.human_actions()


def test_human_peek_flow():
    session = GameSession(3, "easy", seed=4)
    peek = next(
        a
        for a in session.human_actions()
        if isinstance(a, CommitCard) and a.card.kind is CardKind.PEEK
    )
    session.submit(peek)
    # 人类出了观察者：AI 出完牌后必然停在 PEEK_PICK 等人类补牌
    assert session.state.phase is Phase.PEEK_PICK
    acts = session.human_actions()
    assert acts and all(a.type == "peek_replace" for a in acts)
    session.submit(acts[0])  # 补牌后回合结算完成
    assert session.game_over or session.state.phase in (Phase.COMMIT, Phase.RECOVER_PICK)


def test_human_recover_flow():
    session = GameSession(3, "easy", seed=5)
    recover = next(
        a
        for a in session.human_actions()
        if isinstance(a, CommitCard) and a.card.kind is CardKind.RECOVER
    )
    session.submit(recover)
    assert session.state.phase is Phase.RECOVER_PICK
    acts = session.human_actions()
    assert acts and all(a.type == "recover_pick" for a in acts)
    session.submit(acts[0])
    assert session.game_over or session.state.phase is Phase.COMMIT


def test_illegal_action_raises_and_state_intact():
    session = GameSession(3, "easy", seed=6)
    bad = CommitCard(pid=1, card=session.state.players[1].hand[0])  # 替 AI 出牌
    before = session.state
    with pytest.raises(IllegalAction):
        session.submit(bad)
    assert session.state == before


def test_same_seed_same_events():
    e1 = play_full_game(GameSession(3, "easy", seed=7))
    e2 = play_full_game(GameSession(3, "easy", seed=7))
    assert e1 == e2


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"difficulty": "impossible"}, "未知难度"),
        ({"human_pid": -1}, "human_pid"),
        ({"human_pid": 3}, "human_pid"),
    ],
)
def test_invalid_session_configuration_fails_early(kwargs, message):
    with pytest.raises(ValueError, match=message):
        GameSession(3, **kwargs)


def test_describe_event_covers_both_langs():
    events = play_full_game(GameSession(3, "easy", seed=8))
    for e in events:
        for lang in ("zh", "en"):
            line = describe_event(e, lang)
            assert line is None or isinstance(line, str)
