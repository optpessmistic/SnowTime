"""多级 AI（Phase 2）：easy 随机 / normal 启发式 / hard 确定化蒙特卡洛。"""

from ai.base import Bot
from ai.heuristic import NormalBot
from ai.mcts import HardBot, determinize
from ai.random_bot import EasyBot

DIFFICULTIES = ("easy", "normal", "hard")


def make_bot(difficulty: str, pid: int, seed: int = 0, **kwargs) -> Bot:
    match difficulty:
        case "easy":
            return EasyBot(pid, seed)
        case "normal":
            return NormalBot(pid, seed)
        case "hard":
            return HardBot(pid, seed, **kwargs)
    raise ValueError(f"未知难度 {difficulty!r}，可选：{DIFFICULTIES}")


__all__ = [
    "DIFFICULTIES",
    "Bot",
    "EasyBot",
    "HardBot",
    "NormalBot",
    "determinize",
    "make_bot",
]
