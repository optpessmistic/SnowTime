"""Bot 基类与信息卫生工具。

信息模型（docs/rules.md：弃堆/移除区公开、暗出牌保密）：
- 公开：所有人的 discard / removed / score、果实、回合数——手牌**集合**因此可推导
  （10 张恒等式：hand ∪ committed = 全套 − discard − removed）。
- 隐藏：对手"已暗出但未亮开"的那张牌。COMMIT 阶段所有已出牌均未亮；
  PEEK_PICK 阶段只有 peek_done_pids 里玩家的补牌未亮（首轮亮牌已公开）。

Bot 实现约定：绝不直接读取隐藏的 committed——需要时用 hidden_pool 采样/估计。
"""

from __future__ import annotations

import random
from abc import ABC, abstractmethod

from engine import Action, Card, GameState, Phase, PlayerState


class Bot(ABC):
    difficulty: str = "?"

    def __init__(self, pid: int, seed: int = 0) -> None:
        self.pid = pid
        self.rng = random.Random(seed)

    @abstractmethod
    def choose(self, state: GameState) -> Action:
        """从 legal_actions(state, self.pid) 中选一个动作。"""


def committed_is_hidden(state: GameState, player: PlayerState) -> bool:
    """player 的暗出牌对其他玩家是否仍是秘密。"""
    if player.committed is None:
        return False
    if state.phase is Phase.COMMIT:
        return True  # 尚未亮牌
    if state.phase is Phase.PEEK_PICK:
        return player.pid in state.peek_done_pids  # 补牌未"同时亮开"
    return False  # RECOVER_PICK / GAME_OVER：全部已亮


def hidden_pool(player: PlayerState) -> list[Card]:
    """对手暗出牌的候选集合 = 其手牌 ∪ 暗出牌（旁观者只知并集，不知哪张被出）。"""
    assert player.committed is not None
    return [*player.hand, player.committed]
