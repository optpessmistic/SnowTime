"""hypothesis 属性测试（docs/state-machine.md 第 6 节第 5 条）。"""

import random

from hypothesis import given, settings
from hypothesis import strategies as st

from engine import (
    Event,
    GameConfig,
    GameState,
    Phase,
    apply_action,
    legal_actions,
    new_game,
)
from tests.helpers import assert_conserved

VALID_REST_PHASES = {Phase.COMMIT, Phase.PEEK_PICK, Phase.RECOVER_PICK, Phase.GAME_OVER}


def run_random_game(
    game_seed: int, bot_seed: int, num_players: int = 3, max_steps: int = 4000
) -> tuple[GameState, list[Event], bool]:
    """随机 bot 自对弈。每步动作后校验全部不变量。返回 (终态, 事件, 是否终局)。"""
    rng = random.Random(bot_seed)
    state = new_game(GameConfig(num_players=num_players, seed=game_seed))
    log: list[Event] = []
    prev_scores = {p.pid: p.score for p in state.players}
    for _ in range(max_steps):
        if state.phase is Phase.GAME_OVER:
            return state, log, True
        pending = [p.pid for p in state.players if legal_actions(state, p.pid)]
        assert pending, f"非终局状态却无人可动（死锁）：phase={state.phase}"
        pid = rng.choice(pending)
        action = rng.choice(legal_actions(state, pid))
        result = apply_action(state, action)
        state = result.state
        log.extend(result.events)
        # 不变量：10 张守恒；分数单调不减且不超轨长；状态只驻留在合法阶段
        assert_conserved(state)
        for p in state.players:
            assert prev_scores[p.pid] <= p.score <= state.config.track_length
            prev_scores[p.pid] = p.score
        assert state.phase in VALID_REST_PHASES
    return state, log, False


@settings(max_examples=25, deadline=None)
@given(game_seed=st.integers(0, 2**16), bot_seed=st.integers(0, 2**16))
def test_random_play_invariants(game_seed: int, bot_seed: int):
    run_random_game(game_seed, bot_seed)


@settings(max_examples=10, deadline=None)
@given(game_seed=st.integers(0, 2**16), bot_seed=st.integers(0, 2**16))
def test_same_seeds_same_game(game_seed: int, bot_seed: int):
    """同 seed + 同动作序列 → 逐事件、逐状态相同（回放契约）。"""
    s1, log1, _ = run_random_game(game_seed, bot_seed)
    s2, log2, _ = run_random_game(game_seed, bot_seed)
    assert s1 == s2
    assert log1 == log2


def test_random_games_terminate():
    """随机对局应在步数上限内自然结束（抽查 10 组 seed）。"""
    ended = sum(run_random_game(g, b)[2] for g, b in [(i, i * 7 + 1) for i in range(10)])
    assert ended == 10


def test_five_player_game_runs():
    state, _, ended = run_random_game(3, 42, num_players=5)
    assert ended and state.winner_pids
