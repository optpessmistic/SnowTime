"""双语文案与事件描述（纯 Python：CLI 与 NiceGUI 共用，禁止 import nicegui）。"""

from __future__ import annotations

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

SPECIAL_NAMES = {
    "zh": {CardKind.WIPE: "暴风雪", CardKind.PEEK: "观察者", CardKind.RECOVER: "治疗师"},
    "en": {CardKind.WIPE: "Blizzard", CardKind.PEEK: "Observer", CardKind.RECOVER: "Healer"},
}
KNOCK_CAUSES = {
    "zh": {"melee": "同层混战", "ambush": "遭埋伏", "wipe": "被暴风雪扫落"},
    "en": {"melee": "brawl", "ambush": "ambushed", "wipe": "swept by Blizzard"},
}

TEXTS: dict[str, dict[str, str]] = {
    "zh": {
        "title": "雪之时",
        "eyebrow": "一场 3–5 人的雪林博弈",
        "subtitle": "在雪落之前登上枝头，采果、伏击，也别忘了留一手。",
        "solo_title": "与 AI 对战",
        "solo_hint": "选择人数与难度，随时开始一局。",
        "players": "人数",
        "difficulty": "AI 难度",
        "easy": "简单",
        "normal": "普通",
        "hard": "困难",
        "easy_hint": "轻松随机，适合熟悉规则",
        "normal_hint": "权衡采果、伏击和撞层的风险",
        "hard_hint": "推测对手出牌，模拟本轮得分与留牌价值",
        "start": "开始对局",
        "online_play": "联机对战",
        "language": "English",
        "rules": "规则速查",
        "rules_md": (
            "**目标**：积分先到 20 格立即获胜。\n\n"
            "每回合掷骰在树上生果，然后所有人**暗出一张牌**同时亮开，从高到低结算：\n\n"
            "- **同层多人**：全部坠落，每人按对手数得战斗分\n"
            "- **独占一层**：可击落**紧邻下一层**的所有人（每人 1 分）\n"
            "- **存活者**：采走所在层果实（每个 1 分）；最低的存活者再得 1 能量分\n"
            "- 积分停在奖励格且得过对应类型分 → 额外前进\n\n"
            "特殊卡（出牌回合角色不上树）：**暴风雪**（一局一次）弃光全场数字牌、"
            "每张得 1 分；**观察者**（一局一次）看完亮牌后改出一张；"
            "**治疗师**（可反复）取回至多 2 张自己弃掉的数字牌。\n\n"
            "被击落的牌进弃堆，存活的牌回手。"
        ),
        "round": "第 {n} 回合",
        "your_hand": "选择一张手牌",
        "your_discard": "你的弃堆",
        "score_panel": "积分（先到 {track} 格获胜）",
        "you": "你",
        "ai": "AI{pid}·{diff}",
        "log": "对局日志",
        "initial_fruit": "初始果实",
        "choose_card": "选择手牌，预览效果",
        "preview_level": "第 {level} 层 · 现有 {count} 个果实",
        "selected_card": "已选择：{card}",
        "confirm_play": "确认暗出",
        "confirm_replace": "确认换牌",
        "status_your_turn": "轮到你出牌",
        "status_ai_thinking": "AI 正在推演…",
        "status_resolving": "正在结算本回合…",
        "status_waiting": "等待其他玩家…",
        "status_multi_knock": "{n} 名玩家同时坠落",
        "status_multi_score": "{n} 名玩家同时获得积分",
        "status_multi_peek": "{n} 名观察者同时完成换牌",
        "status_multi_recover": "{n} 名治疗师同时完成取牌",
        "card_aria": "选择{card}",
        "card_selected_aria": "已选择{card}",
        "wipe_help": "扫落所有已出的数字牌，并按张数得分",
        "peek_help": "亮牌后再选择一张手牌替换",
        "recover_help": "从自己的弃堆取回数字牌",
        "peek_title": "观察者：看完亮牌后，改出一张",
        "peek_blizzard": "{players} 已亮出暴风雪。你换出的数字牌也会被扫落！",
        "recover_title": "治疗师：选择取回的牌（最多 {limit} 张）",
        "recover_all_hint": "全部数字牌都在弃堆：必须全部取回",
        "recover_empty": "弃堆没有你的牌，本回合等于跳过",
        "confirm": "确定",
        "game_over": "游戏结束",
        "you_win": "🎉 你赢了！",
        "you_lose": "获胜：{names}",
        "play_again": "再来一局",
        "back_menu": "返回菜单",
        "illegal": "这组选择不合法，再试一次",
        "unexpected": "出了点意外，操作区已恢复，请重试",
        "waiting": "结算中…",
        "lobby_title": "联机对战",
        "connecting_room": "正在连接房间…",
        "copy_manually": "未能确认复制，请复制浏览器地址栏中的房间链接。",
        "nickname": "昵称",
        "default_player": "玩家",
        "create_room": "创建房间",
        "join_room": "加入房间",
        "take_seat": "加入这个房间",
        "room_code": "房间号",
        "room": "房间 {code}",
        "seats": "座位",
        "host": "房主",
        "bot": "AI",
        "offline": "掉线",
        "add_bot": "添加 AI",
        "kick": "移除",
        "start_game": "开始对局",
        "waiting_host": "等待房主开始…",
        "need_players": "还需要至少 {n} 名玩家（可添加 AI）",
        "invite": "把房间号或本页链接发给朋友即可加入",
        "copy_link": "复制邀请链接",
        "copied": "链接已复制",
        "waiting_others": "已暗出，等待其他玩家…",
        "your_turn": "轮到你出牌",
        "back_lobby": "返回大厅",
        "new_round": "再来一局",
        "spectating": "旁观中",
        "claim_host": "接管掉线房主",
        "abort_game": "中止本局",
        "abort_confirm": "确定中止当前对局并返回大厅吗？",
        "confirm_abort": "确定中止",
        "cancel": "取消",
        "room_closed": "房间已关闭或已过期",
        "none": "不取",
        "submitting": "正在提交动作…",
    },
    "en": {
        "title": "SnowTime",
        "eyebrow": "A woodland duel for 3–5 players",
        "subtitle": (
            "Climb before the snow falls. Harvest, ambush, and always keep a card in reserve."
        ),
        "solo_title": "Play against AI",
        "solo_hint": "Choose a table and difficulty, then jump straight in.",
        "players": "Players",
        "difficulty": "AI level",
        "easy": "Easy",
        "normal": "Normal",
        "hard": "Hard",
        "easy_hint": "Relaxed random play for learning the rules",
        "normal_hint": "Fast risk-and-reward analysis",
        "hard_hint": "Predicts rival plays and weighs cards worth saving",
        "start": "Start game",
        "online_play": "Online play",
        "language": "中文",
        "rules": "Quick rules",
        "rules_md": (
            "**Goal**: first to square 20 on the track wins instantly.\n\n"
            "Each round dice grow fruit on the tree, then everyone plays a card "
            "**face-down**, revealed together and resolved top-down:\n\n"
            "- **Shared level**: everyone falls; each scores 1 per opponent there\n"
            "- **Alone on a level**: knock down everyone **one level below** (1 pt each)\n"
            "- **Survivors** harvest their level's fruit (1 pt each); the lowest "
            "survivor gains 1 energy point\n"
            "- Landing on a bonus square with a matching point type advances you extra\n\n"
            "Specials (your pawn stays off the tree): **Blizzard** (once) discards all "
            "number cards played, 1 pt each; **Observer** (once) replay a card after "
            "seeing the reveal; **Healer** (reusable) recover up to 2 of your discarded "
            "numbers.\n\n"
            "Knocked-down cards go to your discard; survivors return to hand."
        ),
        "round": "Round {n}",
        "your_hand": "Choose a card",
        "your_discard": "Your discard",
        "score_panel": "Score (first to {track} wins)",
        "you": "You",
        "ai": "AI{pid}·{diff}",
        "log": "Game log",
        "initial_fruit": "Initial fruit",
        "choose_card": "Select a card to preview its effect",
        "preview_level": "Level {level} · Fruit: {count}",
        "selected_card": "Selected: {card}",
        "confirm_play": "Play face-down",
        "confirm_replace": "Replace card",
        "status_your_turn": "Your turn",
        "status_ai_thinking": "AI is exploring possibilities…",
        "status_resolving": "Resolving the round…",
        "status_waiting": "Waiting for other players…",
        "status_multi_knock": "{n} players fall together",
        "status_multi_score": "{n} players score together",
        "status_multi_peek": "{n} Observers replay together",
        "status_multi_recover": "{n} Healers recover together",
        "card_aria": "Select {card}",
        "card_selected_aria": "{card} selected",
        "wipe_help": "Sweep every number card in play and score one per card",
        "peek_help": "After the reveal, replace this with another card",
        "recover_help": "Recover number cards from your discard",
        "peek_title": "Observer: pick a replacement after the reveal",
        "peek_blizzard": (
            "Blizzard revealed by {players}. Any number card you play will be swept away!"
        ),
        "recover_title": "Healer: choose cards to take back (up to {limit})",
        "recover_all_hint": "All your numbers are discarded: you must take them all",
        "recover_empty": "Your discard is empty — this round is a pass",
        "confirm": "Confirm",
        "game_over": "Game over",
        "you_win": "🎉 You win!",
        "you_lose": "Winner: {names}",
        "play_again": "Play again",
        "back_menu": "Back to menu",
        "illegal": "That selection is not legal, try again",
        "unexpected": "Something went wrong. Controls were restored; please try again",
        "waiting": "Resolving…",
        "lobby_title": "Online play",
        "connecting_room": "Connecting to the room…",
        "copy_manually": "Could not confirm the copy. Please copy the room URL from your browser.",
        "nickname": "Nickname",
        "default_player": "Player",
        "create_room": "Create room",
        "join_room": "Join room",
        "take_seat": "Take a seat",
        "room_code": "Room code",
        "room": "Room {code}",
        "seats": "Seats",
        "host": "Host",
        "bot": "AI",
        "offline": "offline",
        "add_bot": "Add AI",
        "kick": "Remove",
        "start_game": "Start game",
        "waiting_host": "Waiting for the host…",
        "need_players": "Need at least {n} more player(s) — you can add AI",
        "invite": "Share the room code or this page's link to invite friends",
        "copy_link": "Copy invite link",
        "copied": "Link copied",
        "waiting_others": "Card played — waiting for others…",
        "your_turn": "Your turn",
        "back_lobby": "Back to lobby",
        "new_round": "Play again",
        "spectating": "Spectating",
        "claim_host": "Claim offline host",
        "abort_game": "Abort game",
        "abort_confirm": "Abort the current game and return to the lobby?",
        "confirm_abort": "Abort game",
        "cancel": "Cancel",
        "room_closed": "This room has closed or expired",
        "none": "none",
        "submitting": "Submitting action…",
    },
}


def t(lang: str, key: str, **kw) -> str:
    text = TEXTS.get(lang, TEXTS["zh"]).get(key, key)
    return text.format(**kw) if kw else text


def card_name(card: Card, lang: str = "zh") -> str:
    if card.kind is CardKind.NUMBER:
        return f"数字{card.value}" if lang == "zh" else str(card.value)
    return SPECIAL_NAMES[lang][card.kind]


def describe_event(e: Event, lang: str = "zh", names: dict[int, str] | None = None) -> str | None:
    """事件 → 一行日志文本；返回 None 表示不值得单独刷屏。"""

    def n(pid: int) -> str:
        return names[pid] if names else f"P{pid}"

    zh = lang == "zh"
    match e:
        case FruitSpawned():
            if not e.placed:
                return "本回合没有新果实" if zh else "No new fruit this round"
            sep = "、" if zh else ", "
            rolls = sep.join(map(str, e.rolls))
            levels = sep.join(map(str, e.placed))
            return (
                f"生果：掷出 {rolls}，果实落在 {levels} 层"
                if zh
                else f"Dice {rolls} → fruit on levels {levels}"
            )
        case CardsRevealed():
            sep = "，" if zh else ", "
            plays = sep.join(f"{n(p.pid)}={card_name(p.card, lang)}" for p in e.plays)
            return f"亮牌：{plays}" if zh else f"Reveal: {plays}"
        case PeekReplaced():
            return (
                f"{n(e.pid)} 的观察者改出 {card_name(e.card, lang)}"
                if zh
                else f"{n(e.pid)}'s Observer replays {card_name(e.card, lang)}"
            )
        case RecoverTaken():
            sep = "、" if zh else ", "
            got = sep.join(card_name(c, lang) for c in e.cards) or ("（无）" if zh else "(none)")
            return (
                f"{n(e.pid)} 的治疗师取回：{got}" if zh else f"{n(e.pid)}'s Healer recovers: {got}"
            )
        case WipeScored():
            return (
                f"{n(e.pid)} 的暴风雪扫落 {e.points} 张数字牌，+{e.points} 战斗分"
                if zh
                else f"{n(e.pid)}'s Blizzard sweeps {e.points} cards, +{e.points}"
            )
        case PlayerKnocked():
            cause = KNOCK_CAUSES[lang][e.cause]
            if zh and e.cause == "wipe":
                return f"{n(e.pid)} {cause}"
            where = (f"于 {e.height} 层" if zh else f"at level {e.height} ") if e.height else ""
            return f"{n(e.pid)} {where}{cause}坠落" if zh else f"{n(e.pid)} {where}falls ({cause})"
        case BattleScored():
            return f"{n(e.pid)} +{e.points} 战斗分" if zh else f"{n(e.pid)} +{e.points} battle"
        case FruitScored():
            return (
                f"{n(e.pid)} 在 {e.height} 层采果 +{e.points} 果实分"
                if zh
                else f"{n(e.pid)} harvests level {e.height}, +{e.points}"
            )
        case EnergyScored():
            return f"{n(e.pid)} 位置最低 +1 能量分" if zh else f"{n(e.pid)} lowest, +1 energy"
        case BonusAdvanced():
            return (
                f"{n(e.pid)} 踩中奖励格，额外前进 {e.points} 格"
                if zh
                else f"{n(e.pid)} bonus square, +{e.points} extra"
            )
        case GameEnded():
            who = ("、" if zh else ", ").join(n(p) for p in e.winner_pids)
            return f"游戏结束！获胜：{who}" if zh else f"Game over! Winner: {who}"
        case ScoreAdvanced():
            return None  # 得分事件已含分值，轨道移动不单独刷屏
    return None
