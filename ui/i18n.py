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
        "title": "雪之树（开发代号）",
        "subtitle": "爬树·采果·扔雪球——诈唬桌游 · Phase 3 单机版",
        "players": "人数",
        "difficulty": "AI 难度",
        "easy": "简单",
        "normal": "普通",
        "hard": "困难",
        "start": "开始对局",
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
        "your_hand": "你的手牌（点击暗出）",
        "your_discard": "你的弃堆",
        "score_panel": "积分（先到 {track} 格获胜）",
        "you": "你",
        "ai": "AI{pid}·{diff}",
        "log": "对局日志",
        "peek_title": "观察者：看完亮牌后，改出一张",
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
        "waiting": "结算中…",
    },
    "en": {
        "title": "Snow Tree (working title)",
        "subtitle": "Climb, harvest, snowball — a bluffing game · Phase 3 local build",
        "players": "Players",
        "difficulty": "AI level",
        "easy": "Easy",
        "normal": "Normal",
        "hard": "Hard",
        "start": "Start game",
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
        "your_hand": "Your hand (click to play face-down)",
        "your_discard": "Your discard",
        "score_panel": "Score (first to {track} wins)",
        "you": "You",
        "ai": "AI{pid}·{diff}",
        "log": "Game log",
        "peek_title": "Observer: pick a replacement after the reveal",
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
        "waiting": "Resolving…",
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
            return (
                f"生果：掷出 {e.rolls}，果实落在 {e.placed} 层"
                if zh
                else f"Dice {e.rolls} → fruit on levels {e.placed}"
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
                f"{n(e.pid)} 的治疗师取回：{got}"
                if zh
                else f"{n(e.pid)}'s Healer recovers: {got}"
            )
        case WipeScored():
            return (
                f"{n(e.pid)} 的暴风雪扫落 {e.points} 张数字牌，+{e.points} 战斗分"
                if zh
                else f"{n(e.pid)}'s Blizzard sweeps {e.points} cards, +{e.points}"
            )
        case PlayerKnocked():
            cause = KNOCK_CAUSES[lang][e.cause]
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
