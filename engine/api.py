"""引擎对外 API（Phase 1：完整结算实现）。

权威规格：docs/rules.md（规则）、docs/state-machine.md（状态机与伪代码）。
本文件的段落编号（A2/A3/B/C/D/E）与 state-machine.md 第 3 节一一对应。
"""

from __future__ import annotations

import random
from itertools import combinations

from pydantic import BaseModel, ConfigDict

from engine.models import (
    Action,
    BattleScored,
    BonusAdvanced,
    Branch,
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
    PeekReplace,
    PeekReplaced,
    Phase,
    PlayerKnocked,
    PlayerState,
    PointKind,
    RecoverPick,
    RecoverTaken,
    RevealedPlay,
    ScoreAdvanced,
    WipeScored,
)


class IllegalAction(Exception):
    """动作不在 legal_actions(state, pid) 之内。"""


class ApplyResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    state: GameState
    events: tuple[Event, ...]


# ---------------------------------------------------------------- 建局


def new_game(config: GameConfig) -> GameState:
    """按配置建局。人手一套同构牌；首回合果实已生成（体现在 branches 上，
    建局无事件通道，后续回合的生果会发 FruitSpawned 事件）。"""
    # Pydantic 的 model_copy(update=...) 是不校验的；在公共建局入口重新验证，
    # 避免调用方把绕过字段校验的配置带进状态机。
    config = GameConfig.model_validate(config)
    hand = tuple(
        [Card(kind=CardKind.NUMBER, value=v) for v in config.number_card_values]
        + [Card(kind=k) for k in (CardKind.WIPE, CardKind.PEEK, CardKind.RECOVER)]
    )
    players = tuple(PlayerState(pid=i, hand=hand) for i in range(config.num_players))
    branches = tuple(Branch(height=h) for h in config.branch_heights)
    branches, _ = _spawn_fruit(config, branches, round_no=1)
    return GameState(config=config, players=players, branches=branches)


def _spawn_fruit(
    config: GameConfig, branches: tuple[Branch, ...], round_no: int
) -> tuple[tuple[Branch, ...], FruitSpawned]:
    """生果（state-machine.md 第 3 节末）。RNG 只由 seed+round_no 决定，
    保证同 seed 同动作序列 = 同对局。先按剩余供给缩减骰子数量，再实际掷骰。"""
    fruit = {b.height: b.fruit for b in branches}
    remaining_supply = max(config.fruit_supply - sum(fruit.values()), 0)
    roll_count = min(config.fruit_dice, remaining_supply)
    rng = random.Random(f"{config.seed}:{round_no}")
    rolls = sorted(rng.randint(1, config.fruit_die_faces) for _ in range(roll_count))
    placed: list[int] = []
    for r in rolls:
        if r in fruit:
            fruit[r] += 1
            placed.append(r)
    new_branches = tuple(Branch(height=b.height, fruit=fruit[b.height]) for b in branches)
    return new_branches, FruitSpawned(rolls=tuple(rolls), placed=tuple(placed))


# ---------------------------------------------------------------- 合法动作


def legal_actions(state: GameState, pid: int) -> list[Action]:
    """pid 当前可执行的全部动作（见 state-machine.md 第 2 节）。

    查询语义：未知 pid 返回空列表（校验并抛错的是 apply_action）。
    """
    player = next((p for p in state.players if p.pid == pid), None)
    if player is None:
        return []

    if state.phase is Phase.COMMIT:
        if player.committed is not None:
            return []
        return [CommitCard(pid=pid, card=c) for c in _distinct(player.hand)]

    if state.phase is Phase.PEEK_PICK:
        if player.committed is not None and player.committed.kind is CardKind.PEEK:
            return [PeekReplace(pid=pid, card=c) for c in _distinct(player.hand)]
        return []

    if state.phase is Phase.RECOVER_PICK:
        if (
            player.committed is not None
            and player.committed.kind is CardKind.RECOVER
            and player.recover_pick is None
        ):
            own = sorted(player.discard, key=lambda c: c.value or 0)
            # 防锁死规则：全部数字牌都在弃堆 → 唯一合法动作是全取
            if len(own) == len(state.config.number_card_values):
                return [RecoverPick(pid=pid, cards=tuple(own))]
            max_n = min(state.config.recover_max_cards, len(own))
            return [
                RecoverPick(pid=pid, cards=combo)
                for n in range(max_n + 1)
                for combo in combinations(own, n)
            ]
        return []

    return []  # RESOLVE（瞬时，从不驻留）/ GAME_OVER


def _distinct(hand: tuple[Card, ...]) -> list[Card]:
    seen: set[tuple[CardKind, int | None]] = set()
    out: list[Card] = []
    for card in hand:
        key = (card.kind, card.value)
        if key not in seen:
            seen.add(key)
            out.append(card)
    return out


# ---------------------------------------------------------------- 执行动作


def apply_action(state: GameState, action: Action) -> ApplyResult:
    """纯函数：校验并执行动作，返回 (新状态, 事件列表)，绝不修改入参。"""
    if isinstance(action, RecoverPick):  # 选牌集合无序，先规范化
        action = RecoverPick(
            pid=action.pid, cards=tuple(sorted(action.cards, key=lambda c: c.value or 0))
        )
    if not _is_legal(state, action):
        raise IllegalAction(f"玩家 {action.pid} 不可执行 {action!r}（phase={state.phase}）")

    if isinstance(action, CommitCard):
        return _apply_commit(state, action)
    if isinstance(action, PeekReplace):
        return _apply_peek_replace(state, action)
    return _apply_recover_pick(state, action)


def _is_legal(state: GameState, action: Action) -> bool:
    """与 legal_actions 枚举语义完全等价的结构化校验（热路径，免构造动作清单）。

    等价性由 tests/test_props.py 的随机对局不变量与场景测试共同背书。
    """
    try:
        player = _get_player(state, action.pid)
    except IllegalAction:
        return False
    if isinstance(action, CommitCard):
        return (
            state.phase is Phase.COMMIT and player.committed is None and action.card in player.hand
        )
    if isinstance(action, PeekReplace):
        return (
            state.phase is Phase.PEEK_PICK
            and player.committed is not None
            and player.committed.kind is CardKind.PEEK
            and action.card in player.hand
        )
    if isinstance(action, RecoverPick):
        if not (
            state.phase is Phase.RECOVER_PICK
            and player.committed is not None
            and player.committed.kind is CardKind.RECOVER
            and player.recover_pick is None
        ):
            return False
        cards = action.cards
        if len(set(cards)) != len(cards) or any(c not in player.discard for c in cards):
            return False
        if len(player.discard) == len(state.config.number_card_values):
            return len(cards) == len(player.discard)  # 防锁死：必须全取
        return len(cards) <= state.config.recover_max_cards
    return False


def _apply_commit(state: GameState, action: CommitCard) -> ApplyResult:
    player = _get_player(state, action.pid)
    state = _replace_player(
        state,
        player.model_copy(
            update={"hand": _remove_cards(player.hand, [action.card]), "committed": action.card}
        ),
    )
    if any(p.committed is None for p in state.players):
        return ApplyResult(state=state, events=())

    # 全员出牌 → 亮牌，然后分流（state-machine.md 第 1 节）
    events: list[Event] = [
        CardsRevealed(plays=tuple(RevealedPlay(pid=p.pid, card=p.committed) for p in state.players))
    ]
    if _pending_peek(state):
        state = state.model_copy(update={"phase": Phase.PEEK_PICK})
    elif _pending_recover(state):
        state = state.model_copy(update={"phase": Phase.RECOVER_PICK})
    else:
        state = _resolve(state, events)
    return ApplyResult(state=state, events=tuple(events))


def _apply_peek_replace(state: GameState, action: PeekReplace) -> ApplyResult:
    player = _get_player(state, action.pid)
    peek_card = player.committed
    assert peek_card is not None
    # 原子换牌：PEEK → removed，补出牌 hand → committed（守恒不变量见 models.PlayerState）
    state = _replace_player(
        state,
        player.model_copy(
            update={
                "hand": _remove_cards(player.hand, [action.card]),
                "committed": action.card,
                "removed": (*player.removed, peek_card),
            }
        ),
    )
    state = state.model_copy(update={"peek_done_pids": (*state.peek_done_pids, action.pid)})

    if _pending_peek(state):  # 还有 PEEK 玩家未补牌（含补出 PEEK 的理论情形）
        return ApplyResult(state=state, events=())

    # 全部补完 →"同时亮开"：按座位序批量发 PeekReplaced
    done = set(state.peek_done_pids)
    events: list[Event] = [
        PeekReplaced(pid=p.pid, card=p.committed)
        for p in state.players
        if p.pid in done and p.committed is not None
    ]
    state = state.model_copy(update={"peek_done_pids": ()})
    if _pending_recover(state):
        state = state.model_copy(update={"phase": Phase.RECOVER_PICK})
    else:
        state = _resolve(state, events)
    return ApplyResult(state=state, events=tuple(events))


def _apply_recover_pick(state: GameState, action: RecoverPick) -> ApplyResult:
    player = _get_player(state, action.pid)
    # 只记录选择；牌到 RESOLVE 的 A2 步才移动（state-machine.md 第 2 节）
    state = _replace_player(state, player.model_copy(update={"recover_pick": action.cards}))
    if _pending_recover(state):
        return ApplyResult(state=state, events=())
    events: list[Event] = []
    state = _resolve(state, events)
    return ApplyResult(state=state, events=tuple(events))


def _pending_peek(state: GameState) -> bool:
    return any(p.committed is not None and p.committed.kind is CardKind.PEEK for p in state.players)


def _pending_recover(state: GameState) -> bool:
    return any(
        p.committed is not None and p.committed.kind is CardKind.RECOVER and p.recover_pick is None
        for p in state.players
    )


# ---------------------------------------------------------------- RESOLVE


class _W:
    """resolve 工作区：单个玩家的可变副本，结束时一次性回写 PlayerState。"""

    __slots__ = ("pid", "hand", "discard", "removed", "committed", "score", "recover_pick")

    def __init__(self, p: PlayerState) -> None:
        self.pid = p.pid
        self.hand = list(p.hand)
        self.discard = list(p.discard)
        self.removed = list(p.removed)
        self.committed = p.committed
        self.score = p.score
        self.recover_pick = p.recover_pick


def _resolve(state: GameState, events: list[Event]) -> GameState:
    """RESOLVE 瞬时状态：state-machine.md 第 3 节伪代码的直译。

    events 由调用方传入并被就地追加（与触发结算的动作产生的事件同批返回）。
    """
    cfg = state.config
    ws = {p.pid: _W(p) for p in state.players}
    order = [p.pid for p in state.players]  # 座位序，只决定事件顺序
    fruit = {b.height: b.fruit for b in state.branches}
    earned: dict[int, dict[PointKind, int]] = {pid: {k: 0 for k in PointKind} for pid in order}
    winners: set[int] = set()

    def advance(pid: int, n: int) -> None:
        if n <= 0:  # 0 分不算移动，不发 ScoreAdvanced（如暴风雪扫 0 张）
            return
        w = ws[pid]
        w.score = min(w.score + n, cfg.track_length)
        events.append(ScoreAdvanced(pid=pid, to=w.score))
        if w.score == cfg.track_length:
            winners.add(pid)

    def score(pid: int, kind: PointKind, n: int) -> None:
        earned[pid][kind] += n
        advance(pid, n)

    def knock(pid: int, by_pid: int | None, height: int | None, cause: str) -> None:
        w = ws[pid]
        assert w.committed is not None
        w.discard.append(w.committed)
        w.committed = None
        events.append(PlayerKnocked(pid=pid, by_pid=by_pid, height=height, cause=cause))

    # ---- A2 RECOVER：picks 生效（座位序发事件）----
    for pid in order:
        w = ws[pid]
        if w.committed is not None and w.committed.kind is CardKind.RECOVER:
            picks = w.recover_pick
            assert picks is not None, "RECOVER 玩家未经 RECOVER_PICK 就进入结算"
            for c in picks:
                w.discard.remove(c)
                w.hand.append(c)
            events.append(RecoverTaken(pid=pid, cards=picks))

    # ---- A3 WIPE：全体 wiper 得分是一个最小结算步骤 ----
    wipers = [
        pid
        for pid in order
        if ws[pid].committed is not None and ws[pid].committed.kind is CardKind.WIPE
    ]
    if wipers:
        wiped = [
            pid
            for pid in order
            if ws[pid].committed is not None and ws[pid].committed.kind is CardKind.NUMBER
        ]
        for pid in wiped:
            knock(pid, by_pid=None, height=None, cause="wipe")
        for pid in wipers:
            events.append(WipeScored(pid=pid, points=len(wiped)))
            score(pid, PointKind.BATTLE, len(wiped))

    # ---- 站位 ----
    positions = {
        pid: ws[pid].committed.value
        for pid in order
        if ws[pid].committed is not None and ws[pid].committed.kind is CardKind.NUMBER
    }

    # ---- B 战斗：从高到低；每场混战/每次埋伏各是一个最小结算步骤 ----
    if not winners:
        for level in sorted(cfg.branch_heights, reverse=True):
            alive_here = [pid for pid in order if positions.get(pid) == level]
            if len(alive_here) >= 2:  # 同层混战
                for pid in alive_here:
                    positions.pop(pid)
                    knock(pid, by_pid=None, height=level, cause="melee")
                for pid in alive_here:
                    events.append(BattleScored(pid=pid, points=len(alive_here) - 1))
                    score(pid, PointKind.BATTLE, len(alive_here) - 1)
            elif len(alive_here) == 1:  # 埋伏紧邻下一层
                below = [pid for pid in order if positions.get(pid) == level - 1]
                if below:
                    attacker = alive_here[0]
                    for pid in below:
                        positions.pop(pid)
                        knock(pid, by_pid=attacker, height=level - 1, cause="ambush")
                    events.append(BattleScored(pid=attacker, points=len(below)))
                    score(attacker, PointKind.BATTLE, len(below))
            if winners:
                break

    # ---- C 果实：每名存活者各是一个最小结算步骤，层高降序 ----
    if not winners:
        for pid, level in sorted(positions.items(), key=lambda kv: -kv[1]):
            n = fruit.get(level, 0)
            if n > 0:
                fruit[level] = 0  # 采走的标记返还供给（rules.md Q15）
                events.append(FruitScored(pid=pid, height=level, points=n))
                score(pid, PointKind.FRUIT, n)
            if winners:  # 终局检查放循环体层级，不依赖"只有得分才可能获胜"
                break

    # ---- D 能量：一个最小结算步骤 ----
    if not winners and positions:
        lowest = min(positions, key=lambda pid: positions[pid])
        events.append(EnergyScored(pid=lowest))
        score(lowest, PointKind.ENERGY, 1)

    # ---- E 奖励格：全体玩家的奖励前进是一个最小结算步骤 ----
    if not winners:
        for pid in order:
            space = next((s for s in cfg.bonus_spaces if s.pos == ws[pid].score), None)
            if space is not None and earned[pid][space.kind] > 0:
                events.append(BonusAdvanced(pid=pid, points=space.amount))
                advance(pid, space.amount)  # advance 不会再触发奖励（不叠加、不连锁）

    # ---- 牌位收尾：无论是否有人获胜都执行（rules.md Q21）----
    for pid in order:
        w = ws[pid]
        if w.committed is not None:
            if w.committed.kind is CardKind.WIPE:
                w.removed.append(w.committed)
            else:  # 存活的数字牌 / RECOVER 回手（PEEK 在换牌时已入 removed）
                w.hand.append(w.committed)
            w.committed = None
        w.recover_pick = None

    players = tuple(
        PlayerState(
            pid=w.pid,
            hand=tuple(w.hand),
            discard=tuple(w.discard),
            removed=tuple(w.removed),
            committed=None,
            score=w.score,
            recover_pick=None,
        )
        for w in (ws[pid] for pid in order)
    )
    branches = tuple(Branch(height=b.height, fruit=fruit[b.height]) for b in state.branches)

    if winners:
        events.append(GameEnded(winner_pids=tuple(sorted(winners))))
        return state.model_copy(
            update={
                "players": players,
                "branches": branches,
                "phase": Phase.GAME_OVER,
                "winner_pids": tuple(sorted(winners)),
            }
        )

    next_round = state.round_no + 1
    branches, spawned = _spawn_fruit(cfg, branches, round_no=next_round)
    events.append(spawned)
    return state.model_copy(
        update={
            "players": players,
            "branches": branches,
            "phase": Phase.COMMIT,
            "round_no": next_round,
        }
    )


# ---------------------------------------------------------------- 工具


def _get_player(state: GameState, pid: int) -> PlayerState:
    for p in state.players:
        if p.pid == pid:
            return p
    raise IllegalAction(f"不存在的玩家 id: {pid}")


def _replace_player(state: GameState, new_player: PlayerState) -> GameState:
    players = tuple(new_player if p.pid == new_player.pid else p for p in state.players)
    return state.model_copy(update={"players": players})


def _remove_cards(hand: tuple[Card, ...], cards: list[Card]) -> tuple[Card, ...]:
    out = list(hand)
    for c in cards:
        out.remove(c)
    return tuple(out)
