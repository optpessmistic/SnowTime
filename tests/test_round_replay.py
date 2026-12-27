"""Completed rounds are replayed from public events, not a private next hand."""

from engine import (
    CardsRevealed,
    CommitCard,
    GameConfig,
    GameEnded,
    PeekReplace,
    Phase,
    RecoverPick,
    ScoreAdvanced,
)
from server import RoomRegistry, project
from tests.helpers import PEEK, RECOVER, WIPE, commit_all, custom_state, num
from ui.components import board_svg
from ui.playback import RoundFrame, group_playback_events


def test_room_keeps_one_complete_round_across_prompts_and_log_truncation():
    registry = RoomRegistry()
    room, host = registry.create("P1", connected=True)
    players = [host] + [room.join(str(i), connected=True) for i in (2, 3)]
    room.max_log_events = 1
    room.start(host.token, seed=1)
    game_id, before, batch = room.table_snapshot(host.token)
    assert not batch
    for player, card in zip(players, (PEEK, WIPE, num(2)), strict=True):
        room.act(player.token, CommitCard(pid=player.pid, card=card))
    assert room.table_snapshot(host.token)[2] == ()
    room.act(host.token, PeekReplace(pid=0, card=RECOVER))
    assert room.state.phase is Phase.RECOVER_PICK
    assert room.table_snapshot(host.token)[2] == ()
    room.act(host.token, RecoverPick(pid=0, cards=()))
    _, after, batch = room.table_snapshot(None)
    assert len(room.log) == 1
    assert isinstance(batch[0], CardsRevealed)
    assert before.round_no + 1 == after.round_no
    replay = RoundFrame.before(before)
    for step in group_playback_events(batch):
        replay.advance(step)
        if replay.falling:
            assert replay.falling == {2: 2}
            assert "snow-fall" in board_svg(replay.fruits, replay.positions, frame=replay)
    assert replay.scores == {p.pid: p.score for p in after.opponents}
    assert replay.fruits == {b.height: b.fruit for b in after.branches}
    assert not replay.positions
    room.abort(host.token)
    assert room.table_snapshot(host.token)[2] == ()
    room.start(host.token, seed=1)
    assert room.table_snapshot(host.token)[0] != game_id


def test_replay_groups_simultaneous_scores_even_at_finish():
    cfg = GameConfig(num_players=3, track_length=1, bonus_spaces=())
    initial = custom_state([{}, {}, {}], config=cfg)
    result, events = commit_all(initial, {0: num(3), 1: num(3), 2: num(2)})
    frame = RoundFrame.before(project(initial, 1))
    for step in group_playback_events(events):
        frame.advance(step)
        if any(isinstance(e, ScoreAdvanced) for e in step):
            assert frame.gains == {0: 1, 1: 1}
    assert isinstance(events[-1], GameEnded)
    assert frame.scores == {p.pid: p.score for p in result.players}


def test_harvest_is_shown_once_and_never_alters_engine_state():
    state = custom_state([{}, {}, {}], fruit={5: 2})
    result, events = commit_all(state, {0: num(5), 1: num(3), 2: num(1)})
    frame = RoundFrame.before(project(state, 0))
    harvest = []
    for step in group_playback_events(events):
        frame.advance(step)
        if frame.harvesting:
            harvest.append(frame.harvesting.copy())
            assert frame.gains == {0: 2}
            assert "snow-harvest" in board_svg(frame.fruits, frame.positions, frame=frame)
    assert harvest == [{5: 2}]
    assert frame.fruits == {b.height: b.fruit for b in result.branches}
    assert RoundFrame.before(project(state, 0)).fruits[5] == 2
