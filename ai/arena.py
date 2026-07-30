"""AI 对战基准（Phase 2 验收：Easy vs Hard 胜率差 ≥60 个百分点）。

用法:
  uv run python -m ai.arena --bots hard,easy,easy --games 60
  uv run python -m ai.arena --bots normal,easy,easy --games 200 --playouts 80
"""

from __future__ import annotations

import argparse
import contextlib
import sys
import time
from collections import defaultdict

from ai import make_bot
from engine import GameConfig, Phase, apply_action, legal_actions, new_game

with contextlib.suppress(AttributeError):
    sys.stdout.reconfigure(encoding="utf-8")


def run_arena(
    labels: list[str],
    games: int,
    playouts: int = 160,
    time_budget_ms: int | None = None,
    max_steps: int = 5000,
) -> dict:
    """跑 games 局，每局把 bot 阵容轮转一个座位（消除座位偏差）。

    返回 {label: 胜场份额}（并列均分）与每难度的平均决策耗时。
    """
    n = len(labels)
    wins: dict[str, float] = defaultdict(float)
    think_time: dict[str, list[float]] = defaultdict(list)
    hard_kwargs = {"playout_budget": playouts, "time_budget_ms": time_budget_ms}

    for g in range(games):
        seats = [labels[(i + g) % n] for i in range(n)]  # 轮转座位
        bots = {
            pid: make_bot(lab, pid, seed=g * 1000 + pid, **(hard_kwargs if lab == "hard" else {}))
            for pid, lab in enumerate(seats)
        }
        state = new_game(GameConfig(num_players=n, seed=g))
        for _ in range(max_steps):
            if state.phase is Phase.GAME_OVER:
                break
            pending = [p.pid for p in state.players if legal_actions(state, p.pid)]
            pid = pending[0]
            t0 = time.perf_counter()
            action = bots[pid].choose(state)
            think_time[seats[pid]].append(time.perf_counter() - t0)
            state = apply_action(state, action).state
        assert state.phase is Phase.GAME_OVER, f"第 {g} 局未终局"
        for w in state.winner_pids:
            wins[seats[w]] += 1 / len(state.winner_pids)

    share = {lab: wins[lab] / games for lab in set(labels)}
    avg_ms = {lab: 1000 * sum(ts) / len(ts) for lab, ts in think_time.items()}
    return {"win_share": share, "avg_think_ms": avg_ms, "games": games, "seats": labels}


def main() -> None:
    parser = argparse.ArgumentParser(description="AI 对战基准")
    parser.add_argument("--bots", default="hard,easy,easy", help="逗号分隔的难度阵容")
    parser.add_argument("--games", type=int, default=60)
    parser.add_argument("--playouts", type=int, default=160, help="hard 的 playout 预算")
    parser.add_argument("--time-ms", type=int, default=None, help="hard 的时间预算（毫秒）")
    args = parser.parse_args()

    labels = args.bots.split(",")
    t0 = time.perf_counter()
    r = run_arena(labels, args.games, playouts=args.playouts, time_budget_ms=args.time_ms)
    dt = time.perf_counter() - t0

    print(f"阵容 {labels} × {args.games} 局（座位轮转），耗时 {dt:.1f}s")
    seat_count = {lab: labels.count(lab) for lab in set(labels)}
    for lab, share in sorted(r["win_share"].items(), key=lambda kv: -kv[1]):
        per_seat = share / seat_count[lab]  # 该难度平均每个座位的胜率
        ms = r["avg_think_ms"].get(lab, 0)
        print(f"  {lab:7s} 胜场份额 {share:5.1%}（每席 {per_seat:5.1%}），平均决策 {ms:6.1f}ms")


if __name__ == "__main__":
    main()
