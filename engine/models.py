"""引擎核心数据模型（Phase 0 Day 6，数值已按 docs/rules.md 考证结果定稿）。

设计原则：
- 所有模型 frozen（不可变）：`apply_action` 永不原地修改状态，只通过
  `model_copy` 返回新状态，保证引擎是纯函数、可回放、可被 MCTS 复用。
- 所有数值参数集中在 `GameConfig`；标注 [设计] 的默认值待公测调参，
  其余来自原作考证（见 docs/rules.md 第 0 节的证据等级约定）。
- 命名机制中立（WIPE/PEEK/RECOVER），不出现原作卡名；对照表见
  docs/rules.md 第 1 节。

注意：`GameState` 是服务端权威全量状态（含各玩家暗出的牌）。发给客户端前
需要做按玩家视角的信息过滤，那是 server/ 层（Phase 4）的职责，引擎不管。
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class CardKind(StrEnum):
    NUMBER = "number"
    WIPE = "wipe"  # 弃光全场数字牌并按张数得分，一次性（playtest 名：暴风雪）
    PEEK = "peek"  # 亮牌后从手牌改出一张，一次性（playtest 名：观察者）
    RECOVER = "recover"  # 取回自己弃堆的数字牌，可反复（playtest 名：治疗师）


class PointKind(StrEnum):
    BATTLE = "battle"  # 战斗分（混战/埋伏/WIPE）
    FRUIT = "fruit"  # 果实分
    ENERGY = "energy"  # 能量分（最低层存活奖励）


class Card(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: CardKind
    value: int | None = None  # 仅数字牌有值

    @model_validator(mode="after")
    def _value_iff_number(self) -> Card:
        if (self.kind is CardKind.NUMBER) != (self.value is not None):
            raise ValueError("value 当且仅当 kind=NUMBER 时提供")
        if self.kind is CardKind.NUMBER and self.value is not None and self.value <= 0:
            raise ValueError("数字牌 value 必须为正整数")
        return self


class Phase(StrEnum):
    """状态机状态，转移图见 docs/state-machine.md 第 1 节。"""

    COMMIT = "commit"  # 各玩家暗出一张牌
    PEEK_PICK = "peek_pick"  # PEEK 玩家看牌后补出一张
    RECOVER_PICK = "recover_pick"  # RECOVER 玩家从弃堆选牌
    RESOLVE = "resolve"  # 瞬时：引擎自动结算（Phase 1 实现）
    GAME_OVER = "game_over"


class Branch(BaseModel):
    model_config = ConfigDict(frozen=True)

    height: int = Field(gt=0)  # 1 = 最低层
    fruit: int = Field(default=0, ge=0)  # 当前果实数；由每回合 2d6 生果


class PlayerState(BaseModel):
    model_config = ConfigDict(frozen=True)

    pid: int = Field(ge=0)
    hand: tuple[Card, ...]
    discard: tuple[Card, ...] = ()  # 被击落/被弃的数字牌（RECOVER 的取回来源）
    removed: tuple[Card, ...] = ()  # 用掉的一次性特殊卡（PEEK/WIPE），永久移出
    committed: Card | None = None  # 本回合暗出的牌（服务端视角，对他人保密）
    score: int = Field(default=0, ge=0)  # 积分轨位置
    # RECOVER_PICK 中选定的取回牌；None=未选，()=选了空集。牌本身仍在 discard，
    # 到 RESOLVE 的 A2 步才移动（state-machine.md 第 3 节），故不影响 10 张守恒。
    recover_pick: tuple[Card, ...] | None = None
    # 任意时刻每张牌恰在 hand/committed/discard/removed 之一，合计恒为 10 张


class BonusSpace(BaseModel):
    model_config = ConfigDict(frozen=True)

    pos: int = Field(gt=0)  # 积分轨格号
    kind: PointKind  # 本回合得过该类型分才触发
    amount: int = Field(gt=0)  # 额外前进格数，不叠加、不连锁


class GameConfig(BaseModel):
    # model_copy(update=...) 不会自行校验；作为其他模型的嵌套字段或经
    # GameConfig.model_validate 再进入引擎时，必须重新检查所有不变量。
    model_config = ConfigDict(frozen=True, revalidate_instances="always")

    num_players: int = Field(ge=3, le=5)
    number_card_values: tuple[int, ...] = Field(
        default=(1, 2, 3, 4, 5, 6, 7), min_length=1
    )  # [原作]
    branch_heights: tuple[int, ...] = Field(
        default=(1, 2, 3, 4, 5, 6, 7), min_length=1
    )  # [原作] 7 层
    track_length: int = Field(default=20, gt=0)  # [设计] 原作轨长未考证到，公测调参
    bonus_spaces: tuple[BonusSpace, ...] = (  # [设计] 布局自定，机制为原作
        BonusSpace(pos=3, kind=PointKind.FRUIT, amount=1),
        BonusSpace(pos=7, kind=PointKind.BATTLE, amount=1),
        BonusSpace(pos=11, kind=PointKind.ENERGY, amount=2),
        BonusSpace(pos=15, kind=PointKind.BATTLE, amount=2),
    )
    recover_max_cards: int = Field(default=2, gt=0)  # [原作] 至多取回 2 张；全在弃堆则必须全取
    fruit_supply: int = Field(default=15, gt=0)  # [原作] 果实标记总数
    fruit_dice: int = Field(default=2, gt=0)  # [原作] 每回合 2 颗
    fruit_die_faces: int = Field(default=6, gt=0)  # [原作] d6，因此 7 层永不生果
    seed: int = 0  # 果实骰 RNG 种子；同 seed + 同动作序列 = 同对局

    @model_validator(mode="after")
    def _validate_layout(self) -> GameConfig:
        number_values = self.number_card_values
        branch_heights = self.branch_heights

        if any(value <= 0 for value in number_values):
            raise ValueError("number_card_values 必须全部为正整数")
        if len(set(number_values)) != len(number_values):
            raise ValueError("number_card_values 不得重复")
        if any(height <= 0 for height in branch_heights):
            raise ValueError("branch_heights 必须全部为正整数")
        if len(set(branch_heights)) != len(branch_heights):
            raise ValueError("branch_heights 不得重复")
        if set(number_values) != set(branch_heights):
            raise ValueError("number_card_values 必须与 branch_heights 一一对应")
        if self.recover_max_cards > len(number_values):
            raise ValueError("recover_max_cards 不得超过数字牌数量")

        fruit_positions = set(range(1, self.fruit_die_faces + 1))
        missing_fruit_positions = fruit_positions.difference(branch_heights)
        if missing_fruit_positions:
            missing = ", ".join(str(pos) for pos in sorted(missing_fruit_positions))
            raise ValueError(f"骰子可能产生不存在的树层: {missing}")

        bonus_positions = [space.pos for space in self.bonus_spaces]
        if len(set(bonus_positions)) != len(bonus_positions):
            raise ValueError("bonus_spaces 的 pos 不得重复")
        if any(pos >= self.track_length for pos in bonus_positions):
            raise ValueError("bonus_spaces 的 pos 必须位于终点之前")
        return self


class GameState(BaseModel):
    model_config = ConfigDict(frozen=True)

    config: GameConfig
    round_no: int = Field(default=1, ge=1)
    phase: Phase = Phase.COMMIT
    players: tuple[PlayerState, ...]
    branches: tuple[Branch, ...]
    winner_pids: tuple[int, ...] = ()  # GAME_OVER 时非空；重连/旁观直接可读
    # PEEK_PICK 中已补牌的玩家（补牌"同时亮开"：全部补完才批量发 PeekReplaced）
    peek_done_pids: tuple[int, ...] = ()

    @model_validator(mode="after")
    def _validate_shape(self) -> GameState:
        expected_pids = tuple(range(self.config.num_players))
        actual_pids = tuple(player.pid for player in self.players)
        if actual_pids != expected_pids:
            raise ValueError("players 必须按 pid 0..num_players-1 的座位序排列")

        actual_heights = tuple(branch.height for branch in self.branches)
        if actual_heights != self.config.branch_heights:
            raise ValueError("branches 必须与 config.branch_heights 顺序一致")
        if sum(branch.fruit for branch in self.branches) > self.config.fruit_supply:
            raise ValueError("树上果实总数不得超过 fruit_supply")
        if any(player.score > self.config.track_length for player in self.players):
            raise ValueError("玩家分数不得超过 track_length")

        valid_pids = set(expected_pids)
        if len(set(self.winner_pids)) != len(self.winner_pids):
            raise ValueError("winner_pids 不得重复")
        if not set(self.winner_pids).issubset(valid_pids):
            raise ValueError("winner_pids 包含不存在的玩家")
        if len(set(self.peek_done_pids)) != len(self.peek_done_pids):
            raise ValueError("peek_done_pids 不得重复")
        if not set(self.peek_done_pids).issubset(valid_pids):
            raise ValueError("peek_done_pids 包含不存在的玩家")
        return self


# ---------------------------------------------------------------- actions


class CommitCard(BaseModel):
    model_config = ConfigDict(frozen=True)

    type: Literal["commit_card"] = "commit_card"
    pid: int
    card: Card


class PeekReplace(BaseModel):
    """PEEK 玩家亮牌后补出的一张（docs/state-machine.md 第 2 节）。"""

    model_config = ConfigDict(frozen=True)

    type: Literal["peek_replace"] = "peek_replace"
    pid: int
    card: Card


class RecoverPick(BaseModel):
    """RECOVER 玩家从自己弃堆选择取回的数字牌。"""

    model_config = ConfigDict(frozen=True)

    type: Literal["recover_pick"] = "recover_pick"
    pid: int
    cards: tuple[Card, ...]


Action = Annotated[CommitCard | PeekReplace | RecoverPick, Field(discriminator="type")]


# ---------------------------------------------------------------- events


class FruitSpawned(BaseModel):
    model_config = ConfigDict(frozen=True)

    type: Literal["fruit_spawned"] = "fruit_spawned"
    rolls: tuple[int, ...]  # 实际掷出的骰面；骰子数量受回合开始时剩余供给限制
    placed: tuple[int, ...]  # 实际放置的层；合法配置下与 rolls 一一对应


class RevealedPlay(BaseModel):
    model_config = ConfigDict(frozen=True)

    pid: int
    card: Card


class CardsRevealed(BaseModel):
    model_config = ConfigDict(frozen=True)

    type: Literal["cards_revealed"] = "cards_revealed"
    plays: tuple[RevealedPlay, ...]


class PeekReplaced(BaseModel):
    model_config = ConfigDict(frozen=True)

    type: Literal["peek_replaced"] = "peek_replaced"
    pid: int
    card: Card


class RecoverTaken(BaseModel):
    model_config = ConfigDict(frozen=True)

    type: Literal["recover_taken"] = "recover_taken"
    pid: int
    cards: tuple[Card, ...]


class PlayerKnocked(BaseModel):
    model_config = ConfigDict(frozen=True)

    type: Literal["player_knocked"] = "player_knocked"
    pid: int
    by_pid: int | None  # ambush = 攻击者；melee / wipe = None
    height: int | None  # wipe = None（角色未上树即被扫落）
    cause: Literal["melee", "ambush", "wipe"]


class BattleScored(BaseModel):
    model_config = ConfigDict(frozen=True)

    type: Literal["battle_scored"] = "battle_scored"
    pid: int
    points: int


class WipeScored(BaseModel):
    model_config = ConfigDict(frozen=True)

    type: Literal["wipe_scored"] = "wipe_scored"
    pid: int
    points: int


class FruitScored(BaseModel):
    model_config = ConfigDict(frozen=True)

    type: Literal["fruit_scored"] = "fruit_scored"
    pid: int
    height: int
    points: int


class EnergyScored(BaseModel):
    model_config = ConfigDict(frozen=True)

    type: Literal["energy_scored"] = "energy_scored"
    pid: int


class BonusAdvanced(BaseModel):
    model_config = ConfigDict(frozen=True)

    type: Literal["bonus_advanced"] = "bonus_advanced"
    pid: int
    points: int


class ScoreAdvanced(BaseModel):
    model_config = ConfigDict(frozen=True)

    type: Literal["score_advanced"] = "score_advanced"
    pid: int
    to: int


class GameEnded(BaseModel):
    model_config = ConfigDict(frozen=True)

    type: Literal["game_ended"] = "game_ended"
    winner_pids: tuple[int, ...]  # 并列获胜见 docs/rules.md Q19


Event = Annotated[
    FruitSpawned
    | CardsRevealed
    | PeekReplaced
    | RecoverTaken
    | PlayerKnocked
    | BattleScored
    | WipeScored
    | FruitScored
    | EnergyScored
    | BonusAdvanced
    | ScoreAdvanced
    | GameEnded,
    Field(discriminator="type"),
]
