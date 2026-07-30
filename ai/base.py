"""Bot 基类与信息卫生工具。

信息模型（docs/rules.md：弃堆/移除区公开、暗出牌保密）：
- 公开：所有人的 discard / removed / score、果实、回合数——手牌**集合**因此可推导
  （10 张恒等式：hand ∪ committed = 全套 − discard − removed）。
- 隐藏：对手"已暗出但未亮开"的那张牌。COMMIT 阶段所有已出牌均未亮；
  PEEK_PICK 阶段只有 peek_done_pids 里玩家的补牌未亮（首轮亮牌已公开）。

Bot 实现约定：绝不直接读取隐藏的 committed——需要时用 hidden_pool 采样/估计。
可见性判定统一来自 engine.visibility（与联机服务端的视角过滤同源）。
"""

from __future__ import annotations

import random
from abc import ABC, abstractmethod

from engine import Action, Card, GameState, PlayerState
from engine.visibility import committed_is_hidden

__all__ = ["Bot", "committed_is_hidden", "hidden_pool"]


class Bot(ABC):
    difficulty: str = "?"

    def __init__(self, pid: int, seed: int = 0) -> None:
        self.pid = pid
        self.rng = random.Random(seed)

    @abstractmethod
    def choose(self, state: GameState) -> Action:
        """从 legal_actions(state, self.pid) 中选一个动作。"""


def _card_sort_key(card: Card) -> tuple[str, int]:
    """牌集合的稳定顺序；不能让权威状态中的隐藏分区影响 Bot RNG。"""
    return (card.kind.value, card.value if card.value is not None else -1)


def hidden_pool(player: PlayerState) -> list[Card]:
    """对手暗出牌的候选集合，以只依赖公开集合的稳定顺序返回。

    ``hand`` 的 tuple 顺序和真实 ``committed`` 所在位置都不是公开信息。若直接把
    committed 追加到 hand 尾部，固定 RNG 会因真实暗牌不同而采到不同的确定化，
    即使候选集合完全相同。
    """
    assert player.committed is not None
    return sorted((*player.hand, player.committed), key=_card_sort_key)
