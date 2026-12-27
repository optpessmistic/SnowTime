"""GameSession：一局人机对战的控制器（纯 Python，不依赖 NiceGUI，可单测）。

职责：持有引擎状态与 AI bots；人类提交动作后自动推进所有 AI，直到再次轮到
人类输入或终局；把途中发生的全部事件按序返回给 UI 做回放。
"""

from __future__ import annotations

import random

from ai import DIFFICULTIES, make_bot
from engine import (
    Action,
    Event,
    GameConfig,
    GameState,
    IllegalAction,
    Phase,
    apply_action,
    legal_actions,
    new_game,
)


class GameSession:
    def __init__(
        self,
        num_players: int = 3,
        difficulty: str = "normal",
        human_pid: int = 0,
        seed: int | None = None,
        bot_seed: int | None = None,
    ) -> None:
        if difficulty not in DIFFICULTIES:
            raise ValueError(f"未知难度 {difficulty!r}，可选：{DIFFICULTIES}")
        if not 0 <= human_pid < num_players:
            raise ValueError(f"human_pid 必须位于 0..{num_players - 1}，收到 {human_pid}")
        if seed is None:
            seed = random.randrange(1_000_000)
        if bot_seed is None:
            bot_seed = seed
        self.human_pid = human_pid
        self.difficulty = difficulty
        self.state: GameState = new_game(GameConfig(num_players=num_players, seed=seed))
        self.bots = {
            pid: make_bot(difficulty, pid, seed=bot_seed * 100 + pid)
            for pid in range(num_players)
            if pid != human_pid
        }

    @property
    def game_over(self) -> bool:
        return self.state.phase is Phase.GAME_OVER

    def human_actions(self) -> list[Action]:
        return legal_actions(self.state, self.human_pid)

    def submit(self, action: Action) -> list[Event]:
        """执行人类动作，然后推进 AI 直到再次需要人类输入（或终局）。"""
        if action.pid != self.human_pid:
            raise IllegalAction(f"只能替自己（P{self.human_pid}）出牌，收到 pid={action.pid}")
        result = apply_action(self.state, action)
        self.state = result.state
        events = list(result.events)
        events.extend(self._drive_bots())
        return events

    def _drive_bots(self) -> list[Event]:
        events: list[Event] = []
        while not self.game_over:
            if self.human_actions():
                break  # 轮到人类
            pid = next(
                (
                    p.pid
                    for p in self.state.players
                    if p.pid != self.human_pid and legal_actions(self.state, p.pid)
                ),
                None,
            )
            if pid is None:  # 不应发生：非终局必有人可动（引擎无死锁保证）
                raise RuntimeError(f"无人可动：phase={self.state.phase}")
            result = apply_action(self.state, self.bots[pid].choose(self.state))
            self.state = result.state
            events.extend(result.events)
        return events
