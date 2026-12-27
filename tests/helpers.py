"""测试辅助：便捷构造牌与自定义局面。"""

from collections import Counter

from engine import (
    ApplyResult,
    Branch,
    Card,
    CardKind,
    CommitCard,
    Event,
    GameConfig,
    GameState,
    PlayerState,
    apply_action,
)


def num(v: int) -> Card:
    return Card(kind=CardKind.NUMBER, value=v)


WIPE = Card(kind=CardKind.WIPE)
PEEK = Card(kind=CardKind.PEEK)
RECOVER = Card(kind=CardKind.RECOVER)


def full_hand(config: GameConfig | None = None) -> tuple[Card, ...]:
    values = config.number_card_values if config else (1, 2, 3, 4, 5, 6, 7)
    return tuple([num(v) for v in values] + [WIPE, PEEK, RECOVER])


def custom_state(
    players: list[dict],
    fruit: dict[int, int] | None = None,
    config: GameConfig | None = None,
) -> GameState:
    """手工构造局面。players 每项可给 hand/discard/removed/score，缺省=整套在手。"""
    cfg = config or GameConfig(num_players=len(players))
    ps = tuple(
        PlayerState(
            pid=i,
            hand=spec.get("hand", full_hand(cfg)),
            discard=spec.get("discard", ()),
            removed=spec.get("removed", ()),
            score=spec.get("score", 0),
        )
        for i, spec in enumerate(players)
    )
    fruit = fruit or {}
    branches = tuple(Branch(height=h, fruit=fruit.get(h, 0)) for h in cfg.branch_heights)
    return GameState(config=cfg, players=ps, branches=branches)


def commit_all(state: GameState, plays: dict[int, Card]) -> tuple[GameState, list[Event]]:
    """按 pid 升序为每位玩家出牌，返回最终状态与全部事件。"""
    events: list[Event] = []
    for pid in sorted(plays):
        result: ApplyResult = apply_action(state, CommitCard(pid=pid, card=plays[pid]))
        state = result.state
        events.extend(result.events)
    return state, events


def assert_conserved(state: GameState) -> None:
    """每位玩家的完整牌组多重集合守恒（不只是总张数相同）。"""
    expected = Counter(full_hand(state.config))
    for p in state.players:
        actual = Counter((*p.hand, *p.discard, *p.removed))
        if p.committed is not None:
            actual[p.committed] += 1
        assert actual == expected, f"玩家 {p.pid} 牌组不守恒：{actual} != {expected}"


def events_of(events: list[Event], event_type: type) -> list[Event]:
    return [e for e in events if isinstance(e, event_type)]
