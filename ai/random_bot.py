"""Easy：合法动作里均匀随机（Phase 2 基线，也是 MCTS 的 playout 策略）。"""

from __future__ import annotations

from ai.base import Bot
from engine import Action, GameState, legal_actions


class EasyBot(Bot):
    difficulty = "easy"

    def choose(self, state: GameState) -> Action:
        return self.rng.choice(legal_actions(state, self.pid))
