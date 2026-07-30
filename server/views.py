"""按玩家视角投影 GameState —— 联机反作弊的核心。

原则（SnowTime-Plan.md Phase 4「服务端不信任客户端任何状态字段」）：
发给客户端的**只有**该玩家有权看到的信息。对手的手牌只给张数，暗出的牌在
亮开前一律不下发。可见性判定来自 engine.visibility，与 AI 用的是同一份。

因此即使玩家打开开发者工具看 WebSocket 报文，也拿不到任何隐藏信息。
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from engine import Action, Branch, Card, GameState, Phase, legal_actions
from engine.visibility import committed_is_hidden, recover_pick_is_hidden


class OpponentView(BaseModel):
    """对手的公开信息。注意：没有 hand，只有 hand_size。"""

    model_config = ConfigDict(frozen=True)

    pid: int
    hand_size: int
    discard: tuple[Card, ...]  # 公开：面朝上按颜色摊在弃牌区
    removed: tuple[Card, ...]  # 公开：用掉的一次性特殊卡摆在图板上方
    score: int
    has_committed: bool  # 公开：看得见他把牌扣在桌上
    committed_card: Card | None  # 仅在已亮开后才有值
    recover_pending: bool  # 公开：他正在选取回的牌（选了什么保密）


class SelfView(BaseModel):
    """自己的完整信息。"""

    model_config = ConfigDict(frozen=True)

    pid: int
    hand: tuple[Card, ...]
    discard: tuple[Card, ...]
    removed: tuple[Card, ...]
    score: int
    committed: Card | None
    recover_pick: tuple[Card, ...] | None


class PlayerView(BaseModel):
    """一名玩家能看到的全部内容 —— 客户端渲染只依赖它。"""

    model_config = ConfigDict(frozen=True)

    viewer_pid: int
    round_no: int
    phase: Phase
    track_length: int
    branches: tuple[Branch, ...]
    me: SelfView
    opponents: tuple[OpponentView, ...]
    winner_pids: tuple[int, ...]
    my_actions: tuple[Action, ...]  # 服务端算好的合法动作，客户端无需引擎逻辑


def project(state: GameState, viewer_pid: int) -> PlayerView:
    """把权威状态投影成 viewer_pid 视角下的安全视图。"""
    me_state = next(p for p in state.players if p.pid == viewer_pid)
    opponents = []
    for p in state.players:
        if p.pid == viewer_pid:
            continue
        hidden = committed_is_hidden(state, p)
        opponents.append(
            OpponentView(
                pid=p.pid,
                hand_size=len(p.hand),
                discard=p.discard,
                removed=p.removed,
                score=p.score,
                has_committed=p.committed is not None,
                committed_card=None if hidden else p.committed,
                recover_pending=recover_pick_is_hidden(state, p),
            )
        )
    return PlayerView(
        viewer_pid=viewer_pid,
        round_no=state.round_no,
        phase=state.phase,
        track_length=state.config.track_length,
        branches=state.branches,
        me=SelfView(
            pid=me_state.pid,
            hand=me_state.hand,
            discard=me_state.discard,
            removed=me_state.removed,
            score=me_state.score,
            committed=me_state.committed,
            recover_pick=me_state.recover_pick,
        ),
        opponents=tuple(opponents),
        winner_pids=state.winner_pids,
        my_actions=tuple(legal_actions(state, viewer_pid)),
    )


def project_spectator(state: GameState) -> PlayerView:
    """旁观者视角：没有"自己"，且看不到任何人未亮开的暗牌。

    实现为一个不存在的 viewer_pid，使 project 的隐藏判定对所有座位生效。
    """
    view = project(state, viewer_pid=state.players[0].pid)
    hidden = committed_is_hidden(state, state.players[0])
    first = state.players[0]
    opponents = (
        OpponentView(
            pid=first.pid,
            hand_size=len(first.hand),
            discard=first.discard,
            removed=first.removed,
            score=first.score,
            has_committed=first.committed is not None,
            committed_card=None if hidden else first.committed,
            recover_pending=recover_pick_is_hidden(state, first),
        ),
        *view.opponents,
    )
    return view.model_copy(
        update={
            "viewer_pid": -1,
            "me": SelfView(
                pid=-1, hand=(), discard=(), removed=(), score=0, committed=None, recover_pick=None
            ),
            "opponents": tuple(sorted(opponents, key=lambda o: o.pid)),
            "my_actions": (),
        }
    )
