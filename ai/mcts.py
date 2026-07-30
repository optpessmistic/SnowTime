"""Hard：确定化蒙特卡洛（Phase 2）。

信息不完全博弈的处理（SnowTime-Plan.md Phase 2）：
1. determinize —— 把对手"已暗出未亮"的牌按其可出并集池均匀采样成具体牌，
   得到一个与观测一致的完全信息局面；
2. 对每个候选动作跑若干次「determinize → apply → 随机 playout 到终局」，
   取平均胜率，选最高者。每次 playout 独立重新采样隐藏信息。

预算：默认 160 次 playout / 200ms 时间上限（先到为准），候选间轮转分配，
保证时间截断时各候选样本量均衡。相当于深度 1 的 MCTS；引擎纯函数 +
种子化随机使其天然可复现（固定 seed 与 playout 预算时无时间截断）。
"""

from __future__ import annotations

import random
import time

from ai.base import Bot, committed_is_hidden, hidden_pool
from engine import (
    Action,
    GameState,
    Phase,
    apply_action,
    legal_actions,
)


def determinize(state: GameState, viewer: int, rng: random.Random) -> GameState:
    """把 viewer 视角下的隐藏信息采样成具体值，返回完全信息局面。

    隐藏信息共两种，都要处理：
    - 对手"已暗出未亮"的牌：从其并集池均匀抽一张作为暗出牌，其余归手牌；
    - 对手"已选定未结算"的 recover_pick（RECOVER_PICK 阶段）：抹成 None，
      playout 中由随机策略重选——否则模拟会用上尚未亮出的真实选择。
    viewer 自己的信息原样保留。产物满足 10 张守恒。
    """
    players = []
    for p in state.players:
        updates: dict = {}
        if p.pid != viewer:
            if committed_is_hidden(state, p):
                pool = hidden_pool(p)
                guess = rng.choice(pool)
                rest = list(pool)
                rest.remove(guess)
                updates["hand"] = tuple(rest)
                updates["committed"] = guess
            if p.recover_pick is not None:
                updates["recover_pick"] = None
        players.append(p.model_copy(update=updates) if updates else p)
    return state.model_copy(update={"players": tuple(players)})


def playout(
    state: GameState,
    viewer: int,
    rng: random.Random,
    max_rounds: int | None = None,
    max_steps: int = 2000,
) -> float:
    """全员均匀随机推进，返回 viewer 的结果估计 ∈ [0,1]（并列均分）。

    max_rounds：走满这么多回合后截断，用分差估值收尾。截断让单次 playout
    便宜数倍 → 同预算下更多采样、更低方差（近期结算才是最强信号）。
    """
    stop_round = None if max_rounds is None else state.round_no + max_rounds
    for _ in range(max_steps):
        if state.phase is Phase.GAME_OVER:
            if viewer in state.winner_pids:
                return 1.0 / len(state.winner_pids)
            return 0.0
        if stop_round is not None and state.round_no >= stop_round:
            break  # 回合整数边界截断（新回合的 COMMIT 一开始就停）
        pending = [p.pid for p in state.players if legal_actions(state, p.pid)]
        pid = rng.choice(pending)
        state = apply_action(state, rng.choice(legal_actions(state, pid))).state
    # 截断（或超长未终局）：按与最强对手的分差估值
    me = next(p.score for p in state.players if p.pid == viewer)
    best_other = max(p.score for p in state.players if p.pid != viewer)
    return 0.5 + (me - best_other) / (2 * state.config.track_length)


class HardBot(Bot):
    difficulty = "hard"

    def __init__(
        self,
        pid: int,
        seed: int = 0,
        playout_budget: int = 200,
        time_budget_ms: int | None = 200,
        playout_rounds: int | None = 4,
    ) -> None:
        super().__init__(pid, seed)
        self.playout_budget = playout_budget
        self.time_budget_ms = time_budget_ms
        self.playout_rounds = playout_rounds

    def choose(self, state: GameState) -> Action:
        actions = legal_actions(state, self.pid)
        if len(actions) == 1:
            return actions[0]
        deadline = (
            time.perf_counter() + self.time_budget_ms / 1000 if self.time_budget_ms else None
        )
        totals = [0.0] * len(actions)
        counts = [0] * len(actions)
        budget = self.playout_budget
        # 轮转分配：时间截断时各候选样本量仍均衡
        while budget > 0:
            for i, action in enumerate(actions):
                if budget <= 0 or (deadline is not None and time.perf_counter() >= deadline):
                    budget = 0
                    break
                full = determinize(state, self.pid, self.rng)
                nxt = apply_action(full, action).state
                totals[i] += playout(nxt, self.pid, self.rng, self.playout_rounds)
                counts[i] += 1
                budget -= 1
        # 至少保证每个候选一次采样（极端时间截断下）
        for i, action in enumerate(actions):
            if counts[i] == 0:
                full = determinize(state, self.pid, self.rng)
                nxt = apply_action(full, action).state
                totals[i] += playout(nxt, self.pid, self.rng, self.playout_rounds)
                counts[i] = 1
        best = max(range(len(actions)), key=lambda i: totals[i] / counts[i])
        return actions[best]
