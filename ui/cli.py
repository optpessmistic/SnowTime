"""CLI：人机对战 / bot 观战 / 性能基准（Phase 1-2 里程碑）。

用法:
  uv run python -m ui.cli --human 0 --bots hard,hard        # 你坐 0 号位打两个 hard
  uv run python -m ui.cli --bots easy,normal,hard           # 观战三档难度互搏
  uv run python -m ui.cli --benchmark 1000                  # 引擎性能基准
"""

from __future__ import annotations

import argparse
import contextlib
import sys
import time

from ai import DIFFICULTIES, make_bot
from engine import (
    BattleScored,
    BonusAdvanced,
    Card,
    CardKind,
    CardsRevealed,
    CommitCard,
    EnergyScored,
    Event,
    FruitScored,
    FruitSpawned,
    GameConfig,
    GameEnded,
    GameState,
    IllegalAction,
    PeekReplace,
    PeekReplaced,
    Phase,
    PlayerKnocked,
    RecoverPick,
    RecoverTaken,
    ScoreAdvanced,
    WipeScored,
    apply_action,
    legal_actions,
    new_game,
)

# Windows 控制台默认 GBK，中文事件日志会乱码
with contextlib.suppress(AttributeError):
    sys.stdout.reconfigure(encoding="utf-8")

SPECIAL_NAMES = {CardKind.WIPE: "暴风雪", CardKind.PEEK: "观察者", CardKind.RECOVER: "治疗师"}
KNOCK_CAUSES = {"melee": "同层混战", "ambush": "遭埋伏", "wipe": "被暴风雪扫落"}
KEY_TO_SPECIAL = {"w": CardKind.WIPE, "p": CardKind.PEEK, "r": CardKind.RECOVER}


def card_name(card: Card) -> str:
    if card.kind is CardKind.NUMBER:
        return f"数字{card.value}"
    return SPECIAL_NAMES[card.kind]


def card_key(card: Card) -> str:
    """人类输入用的短写：数字牌=数值，特殊卡=w/p/r。"""
    if card.kind is CardKind.NUMBER:
        return str(card.value)
    return {v: k for k, v in KEY_TO_SPECIAL.items()}[card.kind]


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


class HumanPlayer:
    """终端交互玩家：与 Bot 同接口（choose）。"""

    difficulty = "human"

    def __init__(self, pid: int) -> None:
        self.pid = pid

    def choose(self, state: GameState) -> CommitCard | PeekReplace | RecoverPick:
        me = next(p for p in state.players if p.pid == self.pid)
        self._show_board(state, me)
        if state.phase is Phase.RECOVER_PICK:
            return self._ask_recover(state, me)
        return self._ask_card(state, me)

    def _show_board(self, state: GameState, me) -> None:
        fruits = "  ".join(f"{b.height}层×{b.fruit}" for b in state.branches if b.fruit) or "无"
        scores = "  ".join(
            f"P{p.pid}{'(你)' if p.pid == self.pid else ''}:{p.score}" for p in state.players
        )
        print(f"\n—— 第 {state.round_no} 回合 · 果实: {fruits} · 积分 {scores} ——")
        hand = " ".join(sorted((card_key(c) for c in me.hand), key=_key_order))
        discard = " ".join(str(c.value) for c in sorted(me.discard, key=lambda c: c.value or 0))
        print(f"你的手牌: {hand}" + (f" | 你的弃堆: {discard}" if discard else ""))

    def _ask_card(self, state: GameState, me) -> CommitCard | PeekReplace:
        verb = "暗出" if state.phase is Phase.COMMIT else "观察者改出"
        while True:
            raw = input(f"{verb}哪张？（数字 1-7 或 w=暴风雪 p=观察者 r=治疗师）> ").strip().lower()
            card = self._parse_card(raw)
            if card is None:
                print("看不懂，请重新输入。")
                continue
            cls = CommitCard if state.phase is Phase.COMMIT else PeekReplace
            action = cls(pid=self.pid, card=card)
            try:
                apply_action(state, action)  # 只为校验；纯函数，不会污染真状态
            except IllegalAction:
                print(f"{card_name(card)} 现在不能出（不在手牌里？），换一张。")
                continue
            return action

    def _ask_recover(self, state: GameState, me) -> RecoverPick:
        limit = state.config.recover_max_cards
        discard = " ".join(str(c.value) for c in sorted(me.discard, key=lambda c: c.value or 0))
        print(f"治疗师：你的弃堆 [{discard}]，最多取回 {limit} 张（全在弃堆则必须全取）")
        while True:
            raw = input("输入要取回的数字（空格分隔，直接回车=不取）> ").strip()
            try:
                values = [int(x) for x in raw.split()] if raw else []
                cards = tuple(Card(kind=CardKind.NUMBER, value=v) for v in values)
            except ValueError:
                print("请输入数字。")
                continue
            action = RecoverPick(pid=self.pid, cards=cards)
            try:
                apply_action(state, action)
            except IllegalAction:
                print("这组牌取不了（不在弃堆/超上限/该局面必须全取），再试。")
                continue
            return action

    @staticmethod
    def _parse_card(raw: str) -> Card | None:
        if raw in KEY_TO_SPECIAL:
            return Card(kind=KEY_TO_SPECIAL[raw])
        if raw.isdigit():
            return Card(kind=CardKind.NUMBER, value=int(raw))
        return None


def _key_order(k: str) -> tuple[int, str]:
    return (0, k) if k.isdigit() else (1, k)


def play_loop(state: GameState, players: dict, verbose: bool, max_steps: int = 5000) -> GameState:
    for _ in range(max_steps):
        if state.phase is Phase.GAME_OVER:
            return state
        pid = next(p.pid for p in state.players if legal_actions(state, p.pid))
        result = apply_action(state, players[pid].choose(state))
        prev_round = state.round_no
        state = result.state
        if verbose:
            for e in result.events:
                line = describe(e)
                if line:
                    print("  " + line)
            if state.round_no != prev_round and state.phase is not Phase.GAME_OVER:
                board = "  ".join(f"P{p.pid}:{p.score}" for p in state.players)
                print(f"积分 [{board}]\n=== 第 {state.round_no} 回合 ===")
    raise RuntimeError(f"{max_steps} 步内未终局（检查引擎或调大 max_steps）")


def benchmark(n_games: int, num_players: int) -> None:
    t0 = time.perf_counter()
    rounds = 0
    for i in range(n_games):
        bots = {pid: make_bot("easy", pid, seed=i * 31 + pid) for pid in range(num_players)}
        final = play_loop(new_game(GameConfig(num_players=num_players, seed=i)), bots, False)
        rounds += final.round_no
    dt = time.perf_counter() - t0
    print(
        f"{n_games} 局 {num_players} 人 easy 自对弈：{dt:.2f}s "
        f"（{n_games / dt:.0f} 局/秒，平均 {rounds / n_games:.1f} 回合/局）"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="人机对战 / bot 观战 / 性能基准")
    parser.add_argument("--bots", default=None, help=f"逗号分隔难度（{'/'.join(DIFFICULTIES)}）")
    parser.add_argument("--human", type=int, default=None, metavar="SEAT", help="人类坐第几号位")
    parser.add_argument("--players", type=int, default=3, choices=(3, 4, 5), help="总人数")
    parser.add_argument("--seed", type=int, default=0, help="果实骰种子")
    parser.add_argument("--bot-seed", type=int, default=0, help="bot 决策种子")
    parser.add_argument("--playouts", type=int, default=160, help="hard 的 playout 预算")
    parser.add_argument("--time-ms", type=int, default=200, help="hard 每步时间预算（毫秒）")
    parser.add_argument("--benchmark", type=int, metavar="N", help="计时 N 局（不打印过程）")
    args = parser.parse_args()

    if args.benchmark:
        benchmark(args.benchmark, args.players)
        return

    # 组装座位：--bots 给 AI 难度；--human 指定的座位换成人类
    labels = args.bots.split(",") if args.bots else ["easy"] * args.players
    if args.human is not None:
        labels.insert(min(args.human, len(labels)), "human")
    num_players = len(labels)
    if not 3 <= num_players <= 5:
        parser.error(f"座位数 {num_players} 不在 3-5（--bots 数量 + 人类）")

    players: dict[int, object] = {}
    hard_kwargs = {"playout_budget": args.playouts, "time_budget_ms": args.time_ms}
    for pid, lab in enumerate(labels):
        if lab == "human":
            players[pid] = HumanPlayer(pid)
        else:
            kw = hard_kwargs if lab == "hard" else {}
            players[pid] = make_bot(lab, pid, seed=args.bot_seed * 100 + pid, **kw)
    print("座位：" + "  ".join(f"P{i}={lab}" for i, lab in enumerate(labels)))

    state = new_game(GameConfig(num_players=num_players, seed=args.seed))
    fruits = {b.height: b.fruit for b in state.branches if b.fruit}
    print(f"=== 第 1 回合 ===\n初始果实：{fruits}")
    final = play_loop(state, players, verbose=True)
    board = "  ".join(f"P{p.pid}:{p.score}" for p in final.players)
    print(f"最终积分 [{board}]，共 {final.round_no} 回合")


if __name__ == "__main__":
    main()
