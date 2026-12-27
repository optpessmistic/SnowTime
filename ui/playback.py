"""把引擎细粒度事件整理为 UI 可读的原子结算步骤。

引擎事件刻意保持细粒度，便于日志、网络同步和规则测试；但同一场混战中的
多人坠落，以及一次得分与紧随其后的积分轨道移动，在画面上应当同时发生。
这里仅组合既有事件，不改变事件顺序或规则结果。
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TypeAlias

from engine import (
    BattleScored,
    BonusAdvanced,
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

PlaybackStep: TypeAlias = tuple[Event, ...]

# 这是每个“可理解的结算步骤”的停留时间，不是每条底层事件的等待时间。
# 普通回合约 3.5 秒；多人冲突不会因人数增加而被拆成漫长的逐个结算。
STEP_DELAYS = {
    CardsRevealed: 1.20,
    PeekReplaced: 0.85,
    RecoverTaken: 0.65,
    PlayerKnocked: 0.95,
    BattleScored: 0.80,
    WipeScored: 0.85,
    FruitScored: 0.75,
    EnergyScored: 0.65,
    BonusAdvanced: 0.75,
    FruitSpawned: 0.95,
    ScoreAdvanced: 0.60,
    GameEnded: 0.75,
}
DEFAULT_STEP_DELAY = 0.45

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
