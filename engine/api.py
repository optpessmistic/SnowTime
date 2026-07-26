"""引擎对外 API（Phase 0 Day 6：签名 + 最小可测实现）。

已实现：建局、COMMIT 阶段的合法动作与出牌、全员出牌后进入 RESOLVE。
未实现（Phase 1，以 docs/state-machine.md 为准）：PEEK_PICK / RECOVER_PICK
分支判定与动作、RESOLVE 结算算法、果实骰、即时获胜。
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from engine.models import (
    Action,
    Branch,
    Card,
    CardKind,
    CardsRevealed,
    CommitCard,
    Event,
    GameConfig,
    GameState,
    Phase,
    PlayerState,
    RevealedPlay,
)


class IllegalAction(Exception):
    """动作不在 legal_actions(state, pid) 之内。"""


class ApplyResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    state: GameState
    events: tuple[Event, ...]


def new_game(config: GameConfig) -> GameState:
    """按配置建局。人手一套同构牌（全部数字牌 + 三张特殊牌各一）。

    注意：首回合的果实骰生果在 Phase 1 接线（docs/state-machine.md 第 6 节）。
    """
    hand = tuple(
        [Card(kind=CardKind.NUMBER, value=v) for v in config.number_card_values]
        + [Card(kind=k) for k in (CardKind.WIPE, CardKind.PEEK, CardKind.RECOVER)]
    )
    players = tuple(PlayerState(pid=i, hand=hand) for i in range(config.num_players))
    branches = tuple(Branch(height=h) for h in config.branch_heights)
    return GameState(config=config, players=players, branches=branches)


def legal_actions(state: GameState, pid: int) -> list[Action]:
    """pid 当前可执行的全部动作。

    COMMIT：未出牌则每种手牌各一个 CommitCard。
    PEEK_PICK / RECOVER_PICK：Phase 1 实现，暂返回空。
    RESOLVE / GAME_OVER：恒为空（RESOLVE 是瞬时状态，不接受输入）。
    """
    if state.phase is not Phase.COMMIT:
        return []
    player = _get_player(state, pid)
    if player.committed is not None:
        return []
    actions: list[Action] = []
    seen: set[tuple[CardKind, int | None]] = set()
    for card in player.hand:
        key = (card.kind, card.value)
        if key in seen:
            continue
        seen.add(key)
        actions.append(CommitCard(pid=pid, card=card))
    return actions


def apply_action(state: GameState, action: Action) -> ApplyResult:
    """纯函数：校验并执行动作，返回 (新状态, 事件列表)，绝不修改入参。"""
    if state.phase is Phase.RESOLVE:
        raise NotImplementedError("回合结算（docs/state-machine.md 第 3 节）在 Phase 1 实现")
    if action not in legal_actions(state, action.pid):
        # 合同见 state-machine.md 第 2 节：不合法一律 IllegalAction。
        # Phase 0 中 legal_actions 只会给出 CommitCard，故 PEEK/RECOVER 动作也走这里。
        raise IllegalAction(f"玩家 {action.pid} 不可执行 {action!r}（phase={state.phase}）")
    assert isinstance(action, CommitCard)

    player = _get_player(state, action.pid)
    new_player = player.model_copy(
        update={"hand": _remove_one(player.hand, action.card), "committed": action.card}
    )
    players = tuple(new_player if p.pid == action.pid else p for p in state.players)
    new_state = state.model_copy(update={"players": players})

    events: tuple[Event, ...] = ()
    if all(p.committed is not None for p in new_state.players):
        # Phase 1：此处按有无 PEEK/RECOVER 分流到 PEEK_PICK / RECOVER_PICK，
        # 并在 RESOLVE 内自动执行结算。目前统一停在 RESOLVE。
        new_state = new_state.model_copy(update={"phase": Phase.RESOLVE})
        events = (
            CardsRevealed(
                plays=tuple(
                    RevealedPlay(pid=p.pid, card=p.committed)
                    for p in new_state.players
                    if p.committed is not None
                )
            ),
        )
    return ApplyResult(state=new_state, events=events)


def _get_player(state: GameState, pid: int) -> PlayerState:
    for p in state.players:
        if p.pid == pid:
            return p
    raise IllegalAction(f"不存在的玩家 id: {pid}")


def _remove_one(hand: tuple[Card, ...], card: Card) -> tuple[Card, ...]:
    cards = list(hand)
    cards.remove(card)
    return tuple(cards)
