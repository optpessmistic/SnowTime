# 状态机与结算算法说明书（v1.1）

> 与 [rules.md](rules.md) 配套：那边说"规则是什么"，这边说"机器怎么一步步执行"。
> 引擎实现（`engine/`）必须与本文档一致；不一致时先改文档再改代码。
> v1.1：按双审查修订——PEEK 换牌原子化、终局收尾拆分、并列判定粒度、果实供给循环等。

## 1. 顶层状态机

```mermaid
stateDiagram-v2
    [*] --> COMMIT : new_game()
    COMMIT --> PEEK_PICK : 全员出牌且有人出 PEEK
    COMMIT --> RECOVER_PICK : 全员出牌，无 PEEK，有人出 RECOVER
    COMMIT --> RESOLVE : 全员出牌，无 PEEK / RECOVER
    PEEK_PICK --> RECOVER_PICK : 全部 PEEK 玩家已补牌，final_play 中有 RECOVER
    PEEK_PICK --> RESOLVE : 全部 PEEK 玩家已补牌，final_play 中无 RECOVER
    RECOVER_PICK --> RESOLVE : 全部 RECOVER 玩家已选牌
    RESOLVE --> COMMIT : 结算完毕，无人到终点（自动）
    RESOLVE --> GAME_OVER : 有人到达终点（自动，即时获胜）
```

- **COMMIT / PEEK_PICK / RECOVER_PICK** 是等待玩家输入的状态。
- **RESOLVE** 是**瞬时状态**：不接受任何玩家动作，引擎自动执行第 3 节算法后落到 `COMMIT`（下一回合）或 `GAME_OVER`。
- PEEK_PICK → RECOVER_PICK 的判定基于**补牌后的 final_play**：原本暗出 RECOVER 的玩家、和 PEEK 补出 RECOVER 的玩家，都要经过 RECOVER_PICK。
- 弃堆为空的 RECOVER 玩家依然经过 RECOVER_PICK（其唯一合法动作是取空集，见第 2 节）——转移图因此不需要"弃堆空则跳过"的特判。
- 掉线重连（Phase 4）只需重发当前 `GameState` 的玩家视角投影，状态机本身无"暂停"态；`GAME_OVER` 下从 `GameState.winner_pids` 读取胜者。

## 2. 各状态的合法动作

| 状态 | 谁行动 | 动作（engine 类型） | 合法性约束 |
|---|---|---|---|
| COMMIT | 所有未出牌玩家（并行） | `CommitCard(pid, card)` | card ∈ 手牌；出牌即把牌从 `hand` 移入 `committed`；每人一回合一次 |
| PEEK_PICK | final_play 为 PEEK 的玩家（多人则并行暗选） | `PeekReplace(pid, card)` | card ∈ 当前手牌（PEEK 牌已在 `committed`，不可能补出它自己） |
| RECOVER_PICK | final_play 为 RECOVER 的玩家（并行） | `RecoverPick(pid, cards)` | cards ⊆ 自己弃堆的数字牌（回合开始快照）；张数 ≤ `config.recover_max_cards`，**含空集**；若自己全部 `len(config.number_card_values)` 张数字牌都在弃堆，唯一合法动作是全取 |
| RESOLVE / GAME_OVER | 无 | — | `legal_actions` 返回空 |

服务端权威：任何不在 `legal_actions(state, pid)` 内的动作抛 `IllegalAction`，客户端状态一律不信任。

**`PeekReplace` 是原子操作**：同一动作内把 PEEK 牌从 `committed` 移入 `removed`、把补出的牌从 `hand` 移入 `committed`。因此任意时刻每张牌都恰好位于 `hand / committed / discard / removed` 之一，10 张守恒不变量（第 6 节）在动作间恒成立。

## 3. RESOLVE 算法（权威伪代码）

进入 RESOLVE 时的输入：每位玩家的**最终出牌** `committed[pid]`（即 final_play，PEEK 玩家 = 补出的那张），以及 RECOVER 玩家在 RECOVER_PICK 选定的 `picks[pid]`。

```
resolve():
    # ---- A 特殊卡（A1 PEEK 已在 PEEK_PICK 状态原子完成）----
    # A2 RECOVER：picks 生效（各玩家互不影响，按座位序发事件）
    for pid in recover_players（座位序）:
        picks[pid] 从 discard 移回 hand                -> RecoverTaken
    # A3 WIPE：全体 wiper 的得分是【一个最小结算步骤】（同时结算，可并列）
    wipers = [pid | committed[pid].kind == WIPE]
    if wipers:
        wiped = [(pid, c) | committed[pid] = c, c.kind == NUMBER]
        每张 wiped 的牌从 committed 移入其主人的 discard
                     -> PlayerKnocked(pid, by_pid=None, height=None, cause="wipe")
        for w in wipers（座位序，仅定事件顺序）: score(w, BATTLE, len(wiped)) -> WipeScored
        检查获胜 →〔终局跳转〕

    # ---- 站位 ----
    on_tree = { pid: c.value | committed[pid] = c, c.kind == NUMBER }

    # ---- B 战斗：从高层到低层；每场混战/每次埋伏各是一个最小结算步骤 ----
    for L in 7 .. 1:
        alive_L = [pid | on_tree[pid] == L 且未被击落]
        if len(alive_L) >= 2:                        # 同层混战（一个步骤，可并列）
            全部击落：牌从 committed 移入各自 discard
                     -> PlayerKnocked(pid, by_pid=None, height=L, cause="melee") × n
            for pid in alive_L: score(pid, BATTLE, len(alive_L) - 1)  -> BattleScored
            检查获胜 →〔终局跳转〕
        elif len(alive_L) == 1:                      # 埋伏紧邻下一层（一个步骤）
            below = [pid | on_tree[pid] == L-1 且未被击落]
            if below:
                击落 below：牌从 committed 移入各自 discard
                     -> PlayerKnocked(pid, by_pid=alive_L[0], height=L-1, cause="ambush") × n
                score(alive_L[0], BATTLE, len(below)) -> BattleScored
                检查获胜 →〔终局跳转〕

    # ---- C 果实：每名存活者各是一个最小结算步骤，层高降序 ----
    for pid in 存活角色（层高降序）:
        n = branches[所在层].fruit
        if n > 0: 该层果实清零（标记返还供给）, score(pid, FRUIT, n) -> FruitScored
        检查获胜 →〔终局跳转〕

    # ---- D 能量：一个最小结算步骤 ----
    if 存在存活角色:
        pid = 存活角色中 on_tree 值最小者
        score(pid, ENERGY, 1)                        -> EnergyScored
        检查获胜 →〔终局跳转〕

    # ---- E 奖励格：全体玩家的奖励前进是【一个最小结算步骤】（可并列）----
    for pid in 全体玩家（座位序，仅定事件顺序）:
        space = 首个满足 space.pos == player.score 的 config.bonus_spaces 条目
        if space 存在 且 earned[pid][space.kind] > 0:
            advance(pid, space.amount)               -> BonusAdvanced
            # advance 不会再触发奖励格（不叠加、不连锁）
    检查获胜 →〔终局跳转〕

    # ---- 收尾（无人获胜路径）----
    牌位收尾()      # 见下
    round_no += 1; 生果(); 进入 COMMIT

〔终局跳转〕:
    牌位收尾()      # 无论是否有人获胜都执行，保证 10 张守恒（rules.md Q21）
    GameState.winner_pids = winners
    -> GameEnded(winner_pids); 进入 GAME_OVER

牌位收尾():
    存活角色的数字牌从 committed 回 hand
    本回合用掉的 PEEK/WIPE 从 committed 移入 removed
    RECOVER 从 committed 回 hand（永不进弃堆）
    # 注：被击落/被弃的数字牌已在 B/A3 步实时移入 discard

生果():   # new_game 时也调用一次（首回合的果实只体现在初始 branches 上，
          # 不发事件——建局无事件通道；回放由 seed 重建初始局面）
    for 骰值 d in sorted(掷 config.fruit_dice 颗 d6):   # 升序，供给不足时低层优先
        if 树上果实总数 < config.fruit_supply:
            branches[d].fruit += 1
    -> FruitSpawned(rolls, placed)
```

### score / advance 与即时获胜

```
score(pid, kind, n):
    earned[pid][kind] += n        # resolve 的局部变量，供 E 步奖励格判定，不进 GameState
    advance(pid, n)

advance(pid, n):
    player.score = min(player.score + n, config.track_length)
    -> ScoreAdvanced(pid, to=player.score)
    if player.score == config.track_length: winners.add(pid)
```

- **获胜判定粒度**：伪代码中每个「检查获胜」点对应一个**最小结算步骤**的结束；winners 非空即走〔终局跳转〕。同一步骤内多人到达 → 并列获胜（rules.md Q19）。
- 最小结算步骤清单：A3 全体 WIPE 得分（1 个）；B 每场混战 / 每次埋伏（各 1 个）；C 每名玩家的采果（各 1 个）；D 能量（1 个）；E 全体奖励前进（1 个）。
- "座位序"只决定**事件的发出顺序**（回放确定性），不影响得分与胜负。

## 4. 随机性与回放

- 唯一随机源：果实骰。掷骰时点 = `new_game` 一次 + 每次无人获胜的 resolve 收尾一次；掷骰次数只由回合数决定。
- RNG 策略：`random.Random(config.seed)` 派生 → **同一 seed + 同一动作序列 = 完全相同的对局**。这同时服务于：pytest 回归、对局回放（只需存 seed + 动作流）、MCTS determinization。
- 引擎内禁止调用未播种的随机数；禁止读取墙钟时间。

## 5. 与 engine/ 类型的对应

| 文档概念 | engine 类型 / 字段 |
|---|---|
| 状态机状态 | `models.Phase`（COMMIT / PEEK_PICK / RECOVER_PICK / RESOLVE / GAME_OVER） |
| 数字/暴风雪/观察者/治疗师 | `models.CardKind`（NUMBER / WIPE / PEEK / RECOVER） |
| 三种分数类型 | `models.PointKind`（BATTLE / FRUIT / ENERGY） |
| 树层与果实 | `models.Branch(height, fruit)` × 7 |
| 玩家手牌/暗出牌/弃堆/移除区/积分 | `models.PlayerState.hand / committed / discard / removed / score` |
| RECOVER 的选牌暂存（牌仍在弃堆） | `models.PlayerState.recover_pick`（None=未选，()=选空集；A2 生效后清 None） |
| PEEK"同时亮开"的簿记 | `models.GameState.peek_done_pids`（补完批量发 PeekReplaced 后清空） |
| 胜者（重连可读） | `models.GameState.winner_pids` |
| 奖励格 | `models.BonusSpace(pos, kind, amount)`，`GameConfig.bonus_spaces`（tuple，按 pos 查找） |
| 可调参数 | `models.GameConfig`（track_length=20、bonus_spaces、recover_max_cards=2、fruit_supply=15 等） |
| 动作 | `models.CommitCard / PeekReplace / RecoverPick`（discriminated union `Action`） |
| 亮牌条目 | `models.RevealedPlay(pid, card)` |
| 事件 | `models.Event` union，见下表 |
| `earned[pid][kind]` | resolve 内部局部变量，**不进** GameState（RESOLVE 是瞬时态，无跨动作存续） |

### 事件词汇表（UI 动画与回放的契约）

| 事件 | 触发点 | 主要字段 |
|---|---|---|
| `FruitSpawned` | 每回合收尾生果（建局的首次生果不发事件，见第 3 节） | rolls, placed（受供给上限影响，可能少于 rolls） |
| `CardsRevealed` | 全员出牌后亮牌 | plays: RevealedPlay[] |
| `PeekReplaced` | PEEK 玩家补牌亮出 | pid, card |
| `RecoverTaken` | RECOVER 生效 | pid, cards |
| `WipeScored` | WIPE 得分 | pid, points |
| `PlayerKnocked` | 角色被击落 | pid, by_pid（ambush=攻击者，melee/wipe=None）, height（wipe=None）, cause |
| `BattleScored` | 混战/埋伏得分 | pid, points |
| `FruitScored` | 采果 | pid, height, points |
| `EnergyScored` | 最低处存活奖励 | pid |
| `BonusAdvanced` | 奖励格加成 | pid, points |
| `ScoreAdvanced` | 任何积分标记移动（由 advance 统一发出；0 分不算移动、不发） | pid, to |
| `GameEnded` | 即时获胜触发 | winner_pids |

## 6. Phase 1 实现清单（按依赖顺序）

> Phase 0 现状：`api.py` 已实现 COMMIT 收牌，全员出牌后**直落并驻留** RESOLVE（未分流 PEEK/RECOVER、未结算）——即本清单第 1 项之前的状态。

1. `COMMIT` 收齐后的分支判定（final_play 有无 PEEK / RECOVER）与 `PEEK_PICK`、`RECOVER_PICK` 的 `legal_actions` + `apply_action`（含 PeekReplace 原子换牌）
2. RESOLVE 算法主体（A2 → A3 → B → C → D → E → 牌位收尾），每步发事件
3. 即时获胜、〔终局跳转〕与并列判定
4. 果实骰与 RNG 接线（`new_game` 与收尾时生果，含供给上限与升序放置）
5. hypothesis 属性测试：任意合法动作序列下——每人 hand+committed+discard+removed 恒等于 10 张；`player.score` 单调不减且 ≤ track_length；结算后每层最多 1 个存活角色；同 seed 同动作序列 → 逐事件相同
