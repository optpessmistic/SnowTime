"""Normal：启发式评分（Phase 2）。

思路（SnowTime-Plan.md：人数热图 + 已弃牌推断 + 自己分数）：
- 对每个对手，用其"可出牌池"（公开可推导，见 ai/base.py）估计他出现在
  各层的概率 → 得到每层的碰撞 / 埋伏 / 猎物概率。
- 数字牌按「独占收益（果实+能量+埋伏）− 混战/被埋伏损失」打分；
  特殊卡按期望收益打分。PEEK_PICK 阶段概率退化为 0/1（首轮已亮牌）。
- 权重为手调值，Hard+（离线自对弈调参）留作后续。
"""

from __future__ import annotations

from ai.base import Bot, committed_is_hidden, hidden_pool
from engine import (
    Action,
    Card,
    CardKind,
    GameState,
    Phase,
    RecoverPick,
    legal_actions,
)

W_FRUIT = 1.0  # 每个果实的分值
W_BATTLE = 1.0  # 每击落一人的分值
W_ENERGY = 0.9  # 能量分权重（×最低概率估计）
W_ONCE = 0.8  # 一次性特殊卡的机会成本
LOSS_BASE, LOSS_PER_VALUE = 0.35, 0.06  # 丢一张数字牌的隐性损失（大牌更贵）
JITTER = 0.01  # 打破平手的随机扰动


def _loss(v: int) -> float:
    return LOSS_BASE + LOSS_PER_VALUE * v


class NormalBot(Bot):
    difficulty = "normal"

    def choose(self, state: GameState) -> Action:
        actions = legal_actions(state, self.pid)
        if len(actions) == 1:
            return actions[0]
        if state.phase is Phase.RECOVER_PICK:
            return self._pick_recover(actions)
        # COMMIT / PEEK_PICK：给每个候选打分
        probs = self._level_probs(state)
        fruit = {b.height: b.fruit for b in state.branches}
        best, best_val = actions[0], float("-inf")
        for a in actions:
            if a.card.kind is CardKind.RECOVER:
                val = self._recover_value(state)
            else:
                val = self._card_value(a.card, probs, fruit)
            val += self.rng.uniform(-JITTER, JITTER)
            if val > best_val:
                best, best_val = a, val
        return best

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

        COMMIT：对手池均匀估计；已亮的牌（PEEK_PICK 阶段的首轮牌）按 0/1 计。
        绝不读取仍隐藏的 committed 本身，只用其并集池。
        """
        levels = state.config.branch_heights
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
                    self._append_pool_probs(probs, p.hand, levels)
                # WIPE/RECOVER 已亮 → 不上树，无贡献
            elif p.committed is not None:  # 已暗出未亮：用并集池估计
                self._append_pool_probs(probs, hidden_pool(p), levels)
            else:  # 还没出牌：用手牌池估计
                self._append_pool_probs(probs, p.hand, levels)
        return probs

    @staticmethod
    def _append_pool_probs(
        probs: dict[int, list[float]], pool: list[Card] | tuple[Card, ...], levels: tuple[int, ...]
    ) -> None:
        if not pool:
            return
        for v in levels:
            n = sum(1 for c in pool if c.kind is CardKind.NUMBER and c.value == v)
            probs[v].append(n / len(pool))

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
            stakes = sum(fruit.values()) * 0.1
            return 0.5 + stakes - W_ONCE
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

    def _pick_recover(self, actions: list[Action]) -> Action:
        """取回优先级：张数多 > 牌值高（高牌埋伏面广）。"""

        def key(a: Action) -> tuple[int, int]:
            assert isinstance(a, RecoverPick)
            return (len(a.cards), sum(c.value or 0 for c in a.cards))

        return max(actions, key=key)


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
