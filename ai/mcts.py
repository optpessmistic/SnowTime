"""Hard：用公开信息预测对手，配对模拟候选动作。

每批独立抽取一次对手决策和未来骰子，所有候选共用。优先模拟当前回合，
以真实结算的分差和余牌评估局面。关闭时限后相同种子和预算可复现。
"""

from __future__ import annotations

import random
import time

from ai.base import Bot, _card_sort_key, committed_is_hidden, hidden_pool
from ai.heuristic import NormalBot
from engine import (
    Action,
    CardKind,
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
      playout 中重选——否则模拟会用上尚未亮出的真实选择。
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


def _before_choices(state: GameState) -> GameState:
    """重建同时选牌前的公开局面，让已提交和未提交的对手采用相同的采样策略。"""
    players = []
    for player in state.players:
        if committed_is_hidden(state, player):
            updates = {"hand": tuple(hidden_pool(player)), "committed": None}
            if state.phase is Phase.PEEK_PICK:
                # 已提交的补牌在公开视角仍为观察者，不能把首轮亮出的数字牌收回。
                updates["committed"] = next(c for c in player.removed if c.kind is CardKind.PEEK)
                updates["removed"] = tuple(c for c in player.removed if c.kind is not CardKind.PEEK)
            player = player.model_copy(update=updates)
        players.append(player)
    return state.model_copy(update={"players": tuple(players), "peek_done_pids": ()})


def _sample_opponents(state: GameState, viewer: int, rng: random.Random) -> GameState:
    """采样其他人的暗出，留下 viewer 的位置供整批候选复用。

    大多数情况下按对手能观察到的风险和收益来预测，保留一部分均匀样本，
    兼容冷门选层、特殊牌和不按常理出牌的玩家。
    """
    for player in state.players:
        if player.pid == viewer or (
            state.phase is Phase.PEEK_PICK
            and (player.committed is None or player.committed.kind is not CardKind.PEEK)
        ):
            continue
        if rng.random() < 0.35:
            action = rng.choice(legal_actions(state, player.pid))
        else:
            action = NormalBot(player.pid, seed=rng.getrandbits(64)).choose(state)
        state = apply_action(state, action).state
    return state


def _position_value(state: GameState, viewer: int) -> float:
    """用剩余手牌修正分差，越接近终点，保留手牌越不重要。"""
    if state.phase is Phase.GAME_OVER:
        return 1 / len(state.winner_pids) if viewer in state.winner_pids else 0.0

    track = state.config.track_length
    remaining = track - max(p.score for p in state.players)
    reserve = min(1.0, remaining / 5)
    fruit = {b.height: b.fruit for b in state.branches}
    strengths = []
    for p in state.players:
        # 被击落会使接下来可争夺的层数减少。观察者和暴风雪都是一次性资源。
        loss = sum(0.20 + 0.18 * fruit.get(c.value, 0) for c in p.discard)
        for card in p.removed:
            if card.kind is CardKind.PEEK:
                loss += 1.25
            elif card.kind is CardKind.WIPE:
                loss += 1.9 + 0.65 * (len(state.players) - 3)
        strengths.append(p.score - reserve * loss)
    me = strengths.pop(viewer)
    rival = 0.35 * max(strengths) + 0.65 * sum(strengths) / len(strengths)
    return min(0.95, max(0.05, 0.5 + (me - rival) / (2 * track)))


def playout(
    state: GameState,
    viewer: int,
    rng: random.Random,
    max_rounds: int | None = None,
    max_steps: int = 2000,
    *,
    deadline: float | None = None,
) -> float:
    """按启发式推进到指定回合边界，保留真实的补牌与取牌决策。"""
    stop_round = None if max_rounds is None else state.round_no + max_rounds
    for _ in range(max_steps):
        if deadline is not None and time.perf_counter() >= deadline:
            break
        if state.phase is Phase.GAME_OVER:
            break
        if stop_round is not None and state.round_no >= stop_round:
            break  # 回合整数边界截断（新回合的 COMMIT 一开始就停）
        pid = next(p.pid for p in state.players if legal_actions(state, p.pid))
        action = NormalBot(pid, seed=rng.getrandbits(64)).choose(state)
        state = apply_action(state, action).state
    return _position_value(state, viewer)


class HardBot(Bot):
    difficulty = "hard"

    def __init__(
        self,
        pid: int,
        seed: int = 0,
        playout_budget: int = 200,
        time_budget_ms: int | None = 200,
        playout_rounds: int | None = 1,
    ) -> None:
        super().__init__(pid, seed)
        if playout_budget <= 0:
            raise ValueError("playout_budget 必须大于 0")
        if time_budget_ms is not None and time_budget_ms <= 0:
            raise ValueError("time_budget_ms 必须大于 0 或为 None")
        if playout_rounds is not None and playout_rounds <= 0:
            raise ValueError("playout_rounds 必须大于 0 或为 None")
        self.playout_budget = playout_budget
        self.time_budget_ms = time_budget_ms
        self.playout_rounds = playout_rounds

    def choose(self, state: GameState) -> Action:
        actions = legal_actions(state, self.pid)
        if len(actions) == 1:
            return actions[0]
        root = _before_choices(state)
        if state.phase is Phase.RECOVER_PICK or (
            state.phase is Phase.PEEK_PICK
            and not any(
                p.pid != self.pid and p.committed and p.committed.kind is CardKind.PEEK
                for p in root.players
            )
        ):
            # 只有自己需要换牌时牌面已知，可直接求解，避免未来骰子干扰。
            return NormalBot(self.pid, seed=self.rng.getrandbits(64)).choose(state)

        deadline = time.perf_counter() + self.time_budget_ms / 1000 if self.time_budget_ms else None
        totals = [0.0] * len(actions)
        completed = 0
        # 仅提交完整批次，预算余数或时间截断不能偏袒排在前面的候选。
        for _ in range(self.playout_budget // len(actions)):
            if deadline is not None and time.perf_counter() >= deadline:
                break
            rng = random.Random(self.rng.getrandbits(128))
            playout_seed = rng.getrandbits(128)
            world = determinize(
                root,
                self.pid,
                rng,
                chance_seed=rng.getrandbits(128),
                canonicalize_opponent_hands=True,
            )
            world = _sample_opponents(world, self.pid, rng)
            batch = []
            for action in actions:
                nxt = apply_action(world, action).state
                # 本候选可能直接触发结算，或还需走完换牌 / 取牌。以同一回合边界截断。
                rounds = self.playout_rounds
                if rounds is not None:
                    rounds -= nxt.round_no - root.round_no
                value = playout(
                    nxt, self.pid, random.Random(playout_seed), rounds, deadline=deadline
                )
                if deadline is not None and time.perf_counter() >= deadline:
                    break
                batch.append(value)
            if len(batch) != len(actions):
                break
            for i, value in enumerate(batch):
                totals[i] += value
            completed += 1

        if not completed:
            return NormalBot(self.pid, seed=self.rng.getrandbits(128)).choose(state)
        # 空弃堆出治疗师会白白让过一轮。多人桌若都预测暴风雪，可能反复空过。
        skip_empty = state.phase is Phase.COMMIT and not state.players[self.pid].discard
        choices = [
            (a, v)
            for a, v in zip(actions, totals, strict=True)
            if not (skip_empty and a.card.kind is CardKind.RECOVER)
        ]
        best = max(value for _, value in choices)
        return self.rng.choice([a for a, value in choices if value == best])
