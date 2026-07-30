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

from ai.base import Bot, _card_sort_key, committed_is_hidden, hidden_pool
from engine import (
    Action,
    GameState,
    Phase,
    apply_action,
    legal_actions,
)


def determinize(
    state: GameState,
    viewer: int,
    rng: random.Random,
    *,
    chance_seed: int | None = None,
    canonicalize_opponent_hands: bool = False,
) -> GameState:
    """把 viewer 视角下的隐藏信息采样成具体值，返回完全信息局面。

    隐藏信息共两种，都要处理：
    - 对手"已暗出未亮"的牌：从其并集池均匀抽一张作为暗出牌，其余归手牌；
    - 对手"已选定未结算"的 recover_pick（RECOVER_PICK 阶段）：抹成 None，
      playout 中由随机策略重选——否则模拟会用上尚未亮出的真实选择。
    ``canonicalize_opponent_hands`` 供 Bot 模拟使用：把所有对手手牌规范为稳定
    顺序，避免无规则意义的 tuple 顺序成为隐藏信道。默认关闭以保持独立调用
    determinize 时“未涉及的玩家不变”的既有语义。viewer 自己的信息原样保留。
    产物满足 10 张守恒。

    ``chance_seed`` 仅供模拟使用：传入时替换权威对局 seed，使 rollout 不会预测
    尚未公开的真实水果骰。省略时保持旧 API 语义，便于独立调用 determinize。
    """
    players = []
    for p in state.players:
        updates: dict = {}
        if p.pid != viewer:
            # 手牌集合可由公开 discard/removed/committed 推导，tuple 顺序却不是
            # 规则信息。所有对手手牌先规范化，随机策略才只依赖其公开集合。
            if canonicalize_opponent_hands:
                updates["hand"] = tuple(sorted(p.hand, key=_card_sort_key))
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
    state_updates: dict = {"players": tuple(players)}
    if chance_seed is not None:
        state_updates["config"] = state.config.model_copy(update={"seed": chance_seed})
    return state.model_copy(update=state_updates)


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
        deadline = time.perf_counter() + self.time_budget_ms / 1000 if self.time_budget_ms else None
        totals = [0.0] * len(actions)
        counts = [0] * len(actions)
        budget = self.playout_budget
        scenarios: list[tuple[int, int, int]] = []

        def scenario(sample_no: int) -> tuple[int, int, int]:
            """同一 sample_no 的所有候选共用隐藏态、机会事件和 playout 随机流。"""
            while len(scenarios) <= sample_no:
                splitter = random.Random(self.rng.getrandbits(128))
                scenarios.append(
                    (
                        splitter.getrandbits(128),  # hidden determinization
                        splitter.getrandbits(128),  # simulated future fruit chance
                        splitter.getrandbits(128),  # random playout policy
                    )
                )
            return scenarios[sample_no]

        def evaluate(action: Action, sample_no: int) -> float:
            hidden_seed, chance_seed, playout_seed = scenario(sample_no)
            full = determinize(
                state,
                self.pid,
                random.Random(hidden_seed),
                chance_seed=chance_seed,
                canonicalize_opponent_hands=True,
            )
            nxt = apply_action(full, action).state
            return playout(
                nxt,
                self.pid,
                random.Random(playout_seed),
                self.playout_rounds,
            )

        # 只提交完整批次：一个 scenario 必须供所有候选各评估一次。预算余数
        # 直接舍去；若 deadline 在批次中途到达，该批结果整体丢弃，避免前序
        # 候选凭未配对样本获得偏置。
        batch_count = max(1, budget // len(actions))
        for sample_no in range(batch_count):
            batch: list[float] = []
            for action in actions:
                if deadline is not None and time.perf_counter() >= deadline:
                    batch.clear()
                    break
                batch.append(evaluate(action, sample_no))
            if not batch:
                break
            for i, value in enumerate(batch):
                totals[i] += value
                counts[i] += 1

        # 极端时间截断下仍保证一个完整的配对批次。
        if counts[0] == 0:
            for i, action in enumerate(actions):
                totals[i] += evaluate(action, 0)
                counts[i] = 1
        best = max(range(len(actions)), key=lambda i: totals[i] / counts[i])
        return actions[best]
