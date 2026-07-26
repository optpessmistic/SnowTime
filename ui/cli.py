"""CLI 演示（Phase 1 里程碑）：不依赖 UI 完整模拟对局。

用法:
  uv run python -m ui.cli                    # 观战一局 3 人随机 bot 对弈
  uv run python -m ui.cli --players 5 --seed 7 --bot-seed 3
  uv run python -m ui.cli --benchmark 1000   # 性能基准：N 局自对弈计时
"""

from __future__ import annotations

import argparse
import contextlib
import random
import sys
import time

# Windows 控制台默认 GBK，中文事件日志会乱码
with contextlib.suppress(AttributeError):
    sys.stdout.reconfigure(encoding="utf-8")

from engine import (
    BattleScored,
    BonusAdvanced,
    Card,
    CardKind,
    CardsRevealed,
    EnergyScored,
    Event,
    FruitScored,
    FruitSpawned,
    GameConfig,
    GameEnded,
    GameState,
    PeekReplaced,
    Phase,
    PlayerKnocked,
    RecoverTaken,
    ScoreAdvanced,
    WipeScored,
    apply_action,
    legal_actions,
    new_game,
)

SPECIAL_NAMES = {CardKind.WIPE: "暴风雪", CardKind.PEEK: "观察者", CardKind.RECOVER: "治疗师"}
KNOCK_CAUSES = {"melee": "同层混战", "ambush": "遭埋伏", "wipe": "被暴风雪扫落"}


def card_name(card: Card) -> str:
    if card.kind is CardKind.NUMBER:
        return f"数字{card.value}"
    return SPECIAL_NAMES[card.kind]


def describe(e: Event) -> str | None:
    match e:
        case FruitSpawned():
            return f"生果：掷出 {e.rolls}，果实落在 {e.placed} 层"
        case CardsRevealed():
            plays = "，".join(f"P{p.pid}={card_name(p.card)}" for p in e.plays)
            return f"亮牌：{plays}"
        case PeekReplaced():
            return f"P{e.pid} 的观察者改出 {card_name(e.card)}"
        case RecoverTaken():
            names = "、".join(card_name(c) for c in e.cards) or "（无）"
            return f"P{e.pid} 的治疗师取回：{names}"
        case WipeScored():
            return f"P{e.pid} 的暴风雪扫落 {e.points} 张数字牌，+{e.points} 战斗分"
        case PlayerKnocked():
            where = f"于 {e.height} 层" if e.height is not None else ""
            return f"P{e.pid} {where}{KNOCK_CAUSES[e.cause]}坠落"
        case BattleScored():
            return f"P{e.pid} +{e.points} 战斗分"
        case FruitScored():
            return f"P{e.pid} 在 {e.height} 层采果 +{e.points} 果实分"
        case EnergyScored():
            return f"P{e.pid} 位置最低 +1 能量分"
        case BonusAdvanced():
            return f"P{e.pid} 踩中奖励格，额外前进 {e.points} 格"
        case GameEnded():
            return f"游戏结束！获胜：{'、'.join(f'P{p}' for p in e.winner_pids)}"
        case ScoreAdvanced():
            return None  # 每次得分事件已含分值，积分轨移动不单独刷屏
    return None


def play_one(
    num_players: int, seed: int, bot_seed: int, verbose: bool = False, max_steps: int = 5000
) -> GameState:
    rng = random.Random(bot_seed)
    state = new_game(GameConfig(num_players=num_players, seed=seed))
    if verbose:
        fruits = {b.height: b.fruit for b in state.branches if b.fruit}
        print(f"=== 第 1 回合 ===\n初始果实：{fruits}")
    for _ in range(max_steps):
        if state.phase is Phase.GAME_OVER:
            return state
        acts = {p.pid: a for p in state.players if (a := legal_actions(state, p.pid))}
        pid = rng.choice(sorted(acts))
        action = rng.choice(acts[pid])
        result = apply_action(state, action)
        prev_round = state.round_no
        state = result.state
        if verbose:
            for e in result.events:
                line = describe(e)
                if line:
                    print("  " + line)
            if state.round_no != prev_round:
                board = "  ".join(f"P{p.pid}:{p.score}" for p in state.players)
                print(f"积分 [{board}]\n=== 第 {state.round_no} 回合 ===")
    raise RuntimeError(f"{max_steps} 步内未终局（检查引擎或调大 max_steps）")


def benchmark(n_games: int, num_players: int) -> None:
    t0 = time.perf_counter()
    rounds = 0
    for i in range(n_games):
        final = play_one(num_players, seed=i, bot_seed=i * 31 + 7)
        rounds += final.round_no
    dt = time.perf_counter() - t0
    print(
        f"{n_games} 局 {num_players} 人随机自对弈：{dt:.2f}s "
        f"（{n_games / dt:.0f} 局/秒，平均 {rounds / n_games:.1f} 回合/局）"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="随机 bot 自对弈演示 / 性能基准")
    parser.add_argument("--players", type=int, default=3, choices=(3, 4, 5))
    parser.add_argument("--seed", type=int, default=0, help="果实骰种子")
    parser.add_argument("--bot-seed", type=int, default=0, help="bot 决策种子")
    parser.add_argument("--benchmark", type=int, metavar="N", help="计时 N 局（不打印过程）")
    args = parser.parse_args()

    if args.benchmark:
        benchmark(args.benchmark, args.players)
        return
    final = play_one(args.players, args.seed, args.bot_seed, verbose=True)
    board = "  ".join(f"P{p.pid}:{p.score}" for p in final.players)
    print(f"最终积分 [{board}]，共 {final.round_no} 回合")


if __name__ == "__main__":
    main()
