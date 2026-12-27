"""把引擎细粒度事件整理为 UI 可读的原子结算步骤。

引擎事件刻意保持细粒度，便于日志、网络同步和规则测试；但同一场混战中的
多人坠落，以及一次得分与紧随其后的积分轨道移动，在画面上应当同时发生。
这里仅组合既有事件，不改变事件顺序或规则结果。
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import TypeAlias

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
    GameEnded,
    PeekReplaced,
    PlayerKnocked,
    RecoverTaken,
    ScoreAdvanced,
    WipeScored,
)
from server import PlayerView

PlaybackStep: TypeAlias = tuple[Event, ...]

# 这是每个“可理解的结算步骤”的停留时间，不是每条底层事件的等待时间。
# 每步留出读提示和看清棋盘变化的时间；同一场混战不按人数拆分。
STEP_DELAYS = {
    CardsRevealed: 1.65,
    PeekReplaced: 1.30,
    RecoverTaken: 1.25,
    PlayerKnocked: 1.45,
    BattleScored: 1.25,
    WipeScored: 1.35,
    FruitScored: 1.25,
    EnergyScored: 1.15,
    BonusAdvanced: 1.20,
    FruitSpawned: 1.15,
    ScoreAdvanced: 0.60,
    GameEnded: 0.75,
}
DEFAULT_STEP_DELAY = 0.45


@dataclass
class RoundFrame:
    """Public board during playback; never seed this from a player's private choice."""

    fruits: dict[int, int]
    scores: dict[int, int]
    cards: dict[int, Card] = field(default_factory=dict)
    positions: dict[int, int] = field(default_factory=dict)
    falling: dict[int, int] = field(default_factory=dict)
    gains: dict[int, int] = field(default_factory=dict)
    arriving: set[int] = field(default_factory=set)
    spawning: set[int] = field(default_factory=set)
    harvesting: dict[int, int] = field(default_factory=dict)

    @classmethod
    def before(cls, view: PlayerView) -> RoundFrame:
        scores = {p.pid: p.score for p in view.opponents}
        if view.viewer_pid >= 0:
            scores[view.viewer_pid] = view.me.score
        return cls({b.height: b.fruit for b in view.branches}, scores)

    def advance(self, step: PlaybackStep) -> None:
        self.falling.clear()
        self.gains.clear()
        self.arriving.clear()
        self.spawning.clear()
        self.harvesting.clear()
        for event in step:
            match event:
                case CardsRevealed():
                    for play in event.plays:
                        self._show(play.pid, play.card)
                case PeekReplaced():
                    self._show(event.pid, event.card)
                case PlayerKnocked():
                    if event.pid in self.positions:
                        self.falling[event.pid] = self.positions.pop(event.pid)
                case FruitScored():
                    self.harvesting[event.height] = self.fruits[event.height]
                    self.fruits[event.height] = 0
                case ScoreAdvanced():
                    self.gains[event.pid] = event.to - self.scores[event.pid]
                    self.scores[event.pid] = event.to
                case FruitSpawned():
                    self.positions.clear()
                    for height in event.placed:
                        self.fruits[height] += 1
                        self.spawning.add(height)

    def _show(self, pid: int, card: Card) -> None:
        self.cards[pid] = card
        if card.kind is CardKind.NUMBER:
            self.positions[pid] = card.value
            self.arriving.add(pid)
        else:
            self.positions.pop(pid, None)


_BATCHED_GAIN_TYPES = (BattleScored, WipeScored, BonusAdvanced)
_PAIRED_GAIN_TYPES = (FruitScored, EnergyScored)


def group_playback_events(events: Iterable[Event]) -> tuple[PlaybackStep, ...]:
    """按规则中的最小结算步骤组合事件，避免展示不存在的中间状态。"""

    raw = tuple(events)
    steps: list[PlaybackStep] = []
    index = 0
    while index < len(raw):
        event = raw[index]

        if isinstance(event, PlayerKnocked):
            # 同一原因、同一层、同一攻击者产生的连续坠落属于同一场冲突。
            key = (event.cause, event.height, event.by_pid)
            end = index + 1
            while end < len(raw):
                candidate = raw[end]
                if not isinstance(candidate, PlayerKnocked):
                    break
                if (candidate.cause, candidate.height, candidate.by_pid) != key:
                    break
                end += 1
            steps.append(raw[index:end])
            index = end
            continue

        if isinstance(event, (PeekReplaced, RecoverTaken)):
            # 多名特殊角色的选择在全部完成后同时公开。
            event_type = type(event)
            end = index + 1
            while end < len(raw) and type(raw[end]) is event_type:
                end += 1
            steps.append(raw[index:end])
            index = end
            continue

        if isinstance(event, _BATCHED_GAIN_TYPES):
            # 一场战斗、一次暴风雪或全体奖励格的得分与轨道移动同时呈现。
            event_type = type(event)
            batch: list[Event] = []
            end = index
            while end < len(raw) and type(raw[end]) is event_type:
                gain = raw[end]
                batch.append(gain)
                end += 1
                if end < len(raw) and _is_matching_score(gain, raw[end]):
                    batch.append(raw[end])
                    end += 1
            steps.append(tuple(batch))
            index = end
            continue

        if isinstance(event, _PAIRED_GAIN_TYPES):
            # 每名存活者采果、能量得分各自是一个步骤，但分数条必须同步移动。
            batch = [event]
            end = index + 1
            if end < len(raw) and _is_matching_score(event, raw[end]):
                batch.append(raw[end])
                end += 1
            steps.append(tuple(batch))
            index = end
            continue

        steps.append((event,))
        index += 1

    return tuple(steps)


def playback_delay(step: PlaybackStep) -> float:
    """返回一个原子步骤的停留时间。"""

    visible_event = next(
        (event for event in step if not isinstance(event, ScoreAdvanced)),
        step[0],
    )
    return STEP_DELAYS.get(type(visible_event), DEFAULT_STEP_DELAY)


def _is_matching_score(gain: Event, candidate: Event) -> bool:
    return (
        isinstance(candidate, ScoreAdvanced) and hasattr(gain, "pid") and candidate.pid == gain.pid
    )
