"""Normal：根据公开牌池和果实分布评估风险，在高分动作间随机选择。

所有对手的牌已公开时，复用规则引擎精确比较观察者换牌的结果。
治疗师优先取回结算后仍有果实可采、或能埋伏采果者的数字牌。
"""

from __future__ import annotations

import math

from ai.base import Bot, committed_is_hidden, hidden_pool
from engine import (
    Action,
    ApplyResult,
    Card,
    CardKind,
    FruitScored,
    GameState,
    Phase,
    RecoverPick,
    apply_action,
    legal_actions,
)

W_FRUIT = 1.0  # 每个果实的分值
W_BATTLE = 1.0  # 每击落一人的分值
W_ENERGY = 0.9  # 能量分权重（×最低概率估计）
W_ONCE = 0.8  # 一次性特殊卡的机会成本
WIPE_RESERVE = 0.5  # 每多一名对手，保留暴风雪供后续回合使用的额外价值
LOSS_BASE, LOSS_PER_VALUE = 0.35, 0.06  # 丢一张数字牌的隐性损失（大牌更贵）
# Normal 不是全知规划器，同一公开局面本就不存在唯一正确动作。只在距离最佳
# 不超过 1 分的可信候选之间按 softmax 混合，既保留强度，也避免多个同构 AI
# 永远挤向同一果实热点。固定 bot seed 时仍完全可复现。
MIX_MAX_REGRET = 1.0
MIX_TEMPERATURE = 0.45


def _loss(v: int) -> float:
    return LOSS_BASE + LOSS_PER_VALUE * v


class NormalBot(Bot):
    difficulty = "normal"

    def choose(self, state: GameState) -> Action:
        actions = legal_actions(state, self.pid)
        if len(actions) == 1:
            return actions[0]
        if state.phase is Phase.RECOVER_PICK:
            return self._pick_recover(actions, state)
        if state.phase is Phase.PEEK_PICK:
            # 只要有其他观察者，已提交的补牌和未提交的补牌都不能当成已知牌。
            revealed = [
                p.committed.kind
                for p in state.players
                if p.pid != self.pid and not committed_is_hidden(state, p) and p.committed
            ]
            if len(revealed) == len(state.players) - 1 and CardKind.PEEK not in revealed:
                return max(actions, key=lambda a: self._revealed_value(state, a))
            if CardKind.WIPE in revealed:
                # 此时任何数字牌都只会被扫落，为对手送分。治疗师始终可用。
                actions = [a for a in actions if a.card.kind is not CardKind.NUMBER]
                if len(actions) == 1:
                    return actions[0]
        elif all(a.card.kind in (CardKind.PEEK, CardKind.RECOVER) for a in actions):
            # 观察者只能替换成治疗师，留待取回数字牌后再用。
            return next(a for a in actions if a.card.kind is CardKind.RECOVER)

        # COMMIT / PEEK_PICK：给每个候选打分
        probs = self._level_probs(state)
        fruit = {b.height: b.fruit for b in state.branches}
        to_finish = state.config.track_length - max(p.score for p in state.players)
        urgent = to_finish <= 2
        scored: list[tuple[Action, float]] = []
        for a in actions:
            if a.card.kind is CardKind.RECOVER:
                if urgent:
                    continue
                val = self._recover_value(state)
            else:
                val = self._card_value(a.card, probs, fruit)
                if urgent and a.card.kind in (CardKind.WIPE, CardKind.PEEK):
                    val += W_ONCE  # 终局就在眼前，保留一次性牌的意义降低
                elif a.card.kind is CardKind.WIPE:
                    # 否则五人局开局暴风雪远超其他牌，所有 AI 都会同时打空。
                    val -= WIPE_RESERVE * (len(state.players) - 3)
            scored.append((a, val))
        return self._pick_mixed(scored)

    def _revealed_value(self, state: GameState, action: Action) -> tuple[float, float]:
        """优先独赢、并列、续局，继而比较对领先对手的分差和保留的手牌。"""
        after = _resolve_public_round(state, action).state
        if after.winner_pids:
            share = 1 / len(after.winner_pids) if self.pid in after.winner_pids else -1.0
            return share, 0.0

        me = after.players[self.pid]
        leader = max(p.score for p in after.players if p.pid != self.pid)
        value = me.score - 0.6 * leader - 0.3 * len(me.discard)
        if action.card.kind is CardKind.WIPE:
            value -= W_ONCE
        return 0.0, value

    def _pick_mixed(self, scored: list[tuple[Action, float]]) -> Action:
        """在高质量候选间采样，形成可复现的混合策略。

        低于最佳值超过 ``MIX_MAX_REGRET`` 的动作绝不会入选；其余动作按
        ``exp((value-best)/temperature)`` 加权，所以更优动作仍更常见。
        """

        best = max(value for _, value in scored)
        credible = [(action, value) for action, value in scored if best - value <= MIX_MAX_REGRET]
        credible.sort(
            key=lambda item: (
                item[0].type,
                item[0].card.kind.value,
                item[0].card.value or 0,
            )
        )
        weights = [math.exp((value - best) / MIX_TEMPERATURE) for _, value in credible]
        return self.rng.choices(
            [action for action, _ in credible],
            weights=weights,
            k=1,
        )[0]

    def _recover_value(self, state: GameState) -> float:
        """出治疗师的价值：弃堆越厚、手越薄越值；空弃堆≈纯跳过。"""
        me = next(p for p in state.players if p.pid == self.pid)
        d = len(me.discard)
        if d == 0:
            return -1.0
        number_count = len(state.config.number_card_values)
        take = d if d == number_count else min(state.config.recover_max_cards, d)
        deck_size = number_count + 3  # NUMBER 套牌 + WIPE/PEEK/RECOVER
        thin_bonus = 0.4 * (deck_size - len(me.hand)) / deck_size
        return 0.35 * take + thin_bonus - 0.15

    # -------------------------------------------------- 概率热图

    def _level_probs(self, state: GameState) -> dict[int, list[float]]:
        """probs[v] = 各对手本回合"角色出现在 v 层"的概率列表。

        暗出更可能争夺果实；已亮的牌（PEEK_PICK 阶段的首轮牌）按 0/1 计。
        绝不读取仍隐藏的 committed 本身，只用其并集池。
        """
        levels = state.config.branch_heights
        fruit = {b.height: b.fruit for b in state.branches}
        probs: dict[int, list[float]] = {v: [] for v in levels}
        for p in state.players:
            if p.pid == self.pid:
                continue
            if p.committed is not None and not committed_is_hidden(state, p):
                # 已亮：确定性。特殊卡=不上树；PEEK 待补牌的对手按"池估计"处理
                if p.committed.kind is CardKind.NUMBER:
                    for v in levels:
                        probs[v].append(1.0 if v == p.committed.value else 0.0)
                elif p.committed.kind is CardKind.PEEK:
                    self._append_pool_probs(probs, p.hand, levels, fruit)
                # WIPE/RECOVER 已亮 → 不上树，无贡献
            elif p.committed is not None:  # 已暗出未亮：用并集池估计
                self._append_pool_probs(probs, hidden_pool(p), levels, fruit)
            else:  # 还没出牌：用手牌池估计
                self._append_pool_probs(probs, p.hand, levels, fruit)
        return probs

    @staticmethod
    def _append_pool_probs(
        probs: dict[int, list[float]],
        pool: list[Card] | tuple[Card, ...],
        levels: tuple[int, ...],
        fruit: dict[int, int] | None = None,
    ) -> None:
        if not pool:
            return
        # 保留特殊牌的基准权重，果实热点的权重封顶，避免过度预测。
        weights = {
            c.value: 1.0 + min((fruit or {}).get(c.value, 0), 3)
            for c in pool
            if c.value is not None
        }
        total = len(pool) - len(weights) + sum(weights.values())
        for v in levels:
            probs[v].append(weights.get(v, 0.0) / total)

    # -------------------------------------------------- 打分

    def _card_value(
        self, card: Card, probs: dict[int, list[float]], fruit: dict[int, int]
    ) -> float:
        if card.kind is CardKind.NUMBER:
            return self._number_value(card.value or 0, probs, fruit)
        if card.kind is CardKind.WIPE:
            # 期望扫落的数字牌数 = Σ 对手在任意层的概率
            exp_numbers = sum(sum(ps) for ps in probs.values())
            return exp_numbers * W_BATTLE - W_ONCE
        if card.kind is CardKind.PEEK:
            # 信息价值难以静态量化：给个与"场面风险"挂钩的温和估值
            stakes = min(0.8, sum(fruit.values()) * 0.15)
            return 1.1 + stakes - W_ONCE
        raise AssertionError("RECOVER 由 _recover_value 处理")  # pragma: no cover

    def _number_value(self, v: int, probs: dict[int, list[float]], fruit: dict[int, int]) -> float:
        p_at = probs.get(v, [])
        p_above = probs.get(v + 1, [])
        p_below = probs.get(v - 1, [])
        alone = _prod(1 - p for p in p_at)
        collision = 1 - alone
        # 从高到低结算：恰有一名对手在紧邻上层时才会埋伏我方；0 人不会
        # 攻击，2+ 人则先在上层混战并坠落。
        survive_above = 1 - _prob_exactly_one(p_above)
        exp_melee = sum(p_at)
        exp_victims = sum(p_below)
        levels = sorted(probs)
        rank = levels.index(v) if v in levels else len(levels)
        p_lowest = (len(levels) - rank) / len(levels) if levels else 0.0

        value = alone * survive_above * (fruit.get(v, 0) * W_FRUIT + W_ENERGY * p_lowest)
        value += alone * survive_above * exp_victims * W_BATTLE
        # E[同层对手数] = Σp_i；碰撞概率只决定是否丢牌，不能再乘一次得分期望。
        value += survive_above * exp_melee * W_BATTLE - collision * _loss(v)
        value -= alone * (1 - survive_above) * _loss(v)
        return value

    def _pick_recover(self, actions: list[Action], state: GameState | None = None) -> Action:
        """优先保留可采果和埋伏热点的选择，忽略下一轮尚未掷出的骰子。"""
        weights = {}
        if state is not None:
            result = _resolve_public_round(state, actions[0])
            picked = {e.height for e in result.events if isinstance(e, FruitScored)}
            fruit = {b.height: b.fruit for b in state.branches if b.height not in picked}
            for level in state.config.number_card_values:
                weights[level] = (
                    fruit.get(level, 0)
                    + 0.45 * fruit.get(level - 1, 0)
                    + 0.4 * (level <= state.config.fruit_die_faces)
                    + 0.6 / level
                )

        def key(a: Action) -> tuple[int, float]:
            assert isinstance(a, RecoverPick)
            return (len(a.cards), sum(weights.get(c.value, c.value or 0) for c in a.cards))

        return max(actions, key=key)


def _resolve_public_round(state: GameState, action: Action) -> ApplyResult:
    """只在数字/特殊牌都公开、或仅剩自己的换牌时模拟这一轮。

    治疗师取哪几张不影响战斗或计分，清除其他人的私密选择后用合法占位动作。
    引擎会自动掷下一轮的骰子，模拟中替换权威种子，调用方也不读取新果实。
    """
    public = state.model_copy(
        update={
            "config": state.config.model_copy(update={"seed": 0}),
            "players": tuple(
                p.model_copy(update={"recover_pick": None}) if p.recover_pick is not None else p
                for p in state.players
            ),
        }
    )
    result = apply_action(public, action)
    if result.state.phase is Phase.RECOVER_PICK:
        for p in result.state.players:
            options = legal_actions(result.state, p.pid)
            if options:
                # 自己补出治疗师时预计会取满，具体选牌留到真正的取牌阶段。
                pick = options[-1] if p.pid == action.pid else options[0]
                result = apply_action(result.state, pick)
            if result.state.phase is not Phase.RECOVER_PICK:
                break
    return result


def _prod(xs) -> float:
    out = 1.0
    for x in xs:
        out *= x
    return out


def _prob_exactly_one(ps: list[float]) -> float:
    """Independent Bernoulli approximation for exactly one opponent at a level."""
    return sum(
        p * _prod(1 - other for j, other in enumerate(ps) if j != i) for i, p in enumerate(ps)
    )
