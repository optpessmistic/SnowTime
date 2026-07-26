"""可见性规则：哪些状态是公开的，哪些对其他玩家保密。

这是**规则层**的概念（docs/rules.md：弃牌区面朝上公开、暗出的牌保密），
因此放在 engine/ 而非某个消费方，由 AI（ai/base.py）与联机服务端
（server/views.py）共用同一份判定，避免两处实现漂移出反作弊漏洞。

公开：所有人的 discard / removed / score、树上果实、回合数、阶段、
      "某人是否已经出牌"（实体桌游里看得见他把牌扣在桌上）。
保密：暗出但尚未亮开的那张牌本身；治疗师已选定但未结算的取回列表；
      对手手牌的具体内容（张数可由 10 张恒等式公开推导）。
"""

from __future__ import annotations

from engine.models import GameState, Phase, PlayerState


def committed_is_hidden(state: GameState, player: PlayerState) -> bool:
    """player 暗出的那张牌，对其他玩家是否仍是秘密。"""
    if player.committed is None:
        return False
    if state.phase is Phase.COMMIT:
        return True  # 尚未亮牌
    if state.phase is Phase.PEEK_PICK:
        # 首轮亮牌已公开；只有观察者补出的新牌要等"同时亮开"
        return player.pid in state.peek_done_pids
    return False  # RECOVER_PICK / RESOLVE / GAME_OVER：全部已亮


def recover_pick_is_hidden(state: GameState, player: PlayerState) -> bool:
    """治疗师已选定、但尚未在结算中生效的取回列表，对其他玩家保密。"""
    return player.recover_pick is not None and state.phase is Phase.RECOVER_PICK
