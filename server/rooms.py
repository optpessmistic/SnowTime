"""房间注册表：建房 / 加入 / 机器人填座 / 开始 / 出牌 / 重连（纯 Python）。

服务端权威（SnowTime-Plan.md Phase 4）：
- 客户端只送 token + 动作；座位号由服务端从 token 反查，**不信任**客户端自称的 pid
- 所有动作先过 engine.legal_actions 校验，非法即拒
- 下发的状态一律经 server.views.project 过滤，隐藏信息不出服务端

不依赖 NiceGUI：UI 通过 subscribe() 注册回调接收变更通知，便于单测与将来换传输层。
"""

from __future__ import annotations

import random
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum

from ai import DIFFICULTIES, make_bot
from engine import (
    Action,
    Event,
    GameConfig,
    GameState,
    IllegalAction,
    Phase,
    apply_action,
    legal_actions,
    new_game,
)
from server.views import PlayerView, project, project_spectator

MIN_PLAYERS, MAX_PLAYERS = 3, 5
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # 去掉易混的 I/O/0/1


class RoomError(Exception):
    """房间层面的操作错误（区别于引擎的 IllegalAction）。"""


class RoomPhase(StrEnum):
    LOBBY = "lobby"  # 等人 / 配置中
    PLAYING = "playing"
    FINISHED = "finished"


@dataclass
class Seat:
    pid: int
    name: str
    token: str
    is_bot: bool = False
    connected: bool = True


@dataclass
class Room:
    code: str
    host_token: str
    difficulty: str = "normal"
    seats: list[Seat] = field(default_factory=list)
    phase: RoomPhase = RoomPhase.LOBBY
    state: GameState | None = None
    log: list[Event] = field(default_factory=list)
    _bots: dict = field(default_factory=dict)
    _listeners: list[Callable[[], None]] = field(default_factory=list)

    # ---------------------------------------------------------------- 查询

    @property
    def humans(self) -> list[Seat]:
        return [s for s in self.seats if not s.is_bot]

    def seat_of(self, token: str) -> Seat:
        for s in self.seats:
            if s.token == token:
                return s
        raise RoomError("无效的令牌（不在本房间）")

    def is_host(self, token: str) -> bool:
        return token == self.host_token

    def view_for(self, token: str | None) -> PlayerView | None:
        """token 视角的安全视图；None 或未开局返回旁观/空。"""
        if self.state is None:
            return None
        if token is None:
            return project_spectator(self.state)
        try:
            seat = self.seat_of(token)
        except RoomError:
            return project_spectator(self.state)
        return project(self.state, seat.pid)

    # ---------------------------------------------------------------- 订阅

    def subscribe(self, cb: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(cb)

        def unsubscribe() -> None:
            if cb in self._listeners:
                self._listeners.remove(cb)

        return unsubscribe

    def notify(self) -> None:
        for cb in list(self._listeners):
            try:
                cb()
            except Exception:  # noqa: BLE001 — 单个客户端异常不能拖垮房间
                self._listeners.remove(cb)

    # ---------------------------------------------------------------- 变更

    def join(self, name: str) -> Seat:
        if self.phase is not RoomPhase.LOBBY:
            raise RoomError("对局已开始，无法加入")
        if len(self.seats) >= MAX_PLAYERS:
            raise RoomError(f"房间已满（上限 {MAX_PLAYERS} 人）")
        seat = Seat(pid=len(self.seats), name=name or f"玩家{len(self.seats) + 1}",
                    token=secrets.token_urlsafe(16))
        self.seats.append(seat)
        self.notify()
        return seat

    def add_bot(self, token: str) -> Seat:
        self._require_host(token)
        if self.phase is not RoomPhase.LOBBY:
            raise RoomError("对局已开始")
        if len(self.seats) >= MAX_PLAYERS:
            raise RoomError(f"房间已满（上限 {MAX_PLAYERS} 人）")
        pid = len(self.seats)
        seat = Seat(pid=pid, name=f"AI{pid}", token=secrets.token_urlsafe(16), is_bot=True)
        self.seats.append(seat)
        self.notify()
        return seat

    def remove_seat(self, token: str, target_pid: int) -> None:
        """房主移除一个座位（仅大厅阶段）。移除后 pid 重排以保持连续。"""
        self._require_host(token)
        if self.phase is not RoomPhase.LOBBY:
            raise RoomError("对局已开始")
        target = next((s for s in self.seats if s.pid == target_pid), None)
        if target is None:
            raise RoomError("座位不存在")
        if target.token == self.host_token:
            raise RoomError("房主不能移除自己")
        self.seats.remove(target)
        for i, s in enumerate(self.seats):
            s.pid = i
        self.notify()

    def set_difficulty(self, token: str, difficulty: str) -> None:
        self._require_host(token)
        if difficulty not in DIFFICULTIES:
            raise RoomError(f"未知难度 {difficulty!r}")
        self.difficulty = difficulty
        self.notify()

    def start(self, token: str, seed: int | None = None) -> None:
        self._require_host(token)
        if self.phase is not RoomPhase.LOBBY:
            raise RoomError("对局已开始")
        if not MIN_PLAYERS <= len(self.seats) <= MAX_PLAYERS:
            raise RoomError(
                f"需要 {MIN_PLAYERS}-{MAX_PLAYERS} 名玩家（含 AI），当前 {len(self.seats)}"
            )
        if seed is None:
            seed = random.randrange(1_000_000)
        self.state = new_game(GameConfig(num_players=len(self.seats), seed=seed))
        self._bots = {
            s.pid: make_bot(self.difficulty, s.pid, seed=seed * 100 + s.pid)
            for s in self.seats
            if s.is_bot
        }
        self.phase = RoomPhase.PLAYING
        self.log = []
        self._drive_bots()
        self.notify()

    def act(self, token: str, action: Action) -> list[Event]:
        """执行一个玩家动作。座位号来自 token，客户端自称的 pid 不被信任。"""
        if self.phase is not RoomPhase.PLAYING or self.state is None:
            raise RoomError("当前不在对局中")
        seat = self.seat_of(token)
        if seat.is_bot:
            raise RoomError("不能替 AI 出牌")
        # 强制改写 pid：即便客户端伪造 pid，也只能操作自己的座位
        action = action.model_copy(update={"pid": seat.pid})
        result = apply_action(self.state, action)  # 非法动作抛 IllegalAction
        self.state = result.state
        events = list(result.events)
        events.extend(self._drive_bots())
        self.log.extend(events)
        if self.state.phase is Phase.GAME_OVER:
            self.phase = RoomPhase.FINISHED
        self.notify()
        return events

    def mark_connected(self, token: str, connected: bool) -> None:
        """掉线/重连：只改标记，座位与手牌一直保留（重连即恢复）。"""
        seat = self.seat_of(token)
        if seat.connected != connected:
            seat.connected = connected
            self.notify()

    def restart(self, token: str) -> None:
        """终局后房主再开一局（保留座位与阵容）。"""
        self._require_host(token)
        if self.phase is not RoomPhase.FINISHED:
            raise RoomError("本局尚未结束")
        self.phase = RoomPhase.LOBBY
        self.state = None
        self.log = []
        self.notify()

    # ---------------------------------------------------------------- 内部

    def _require_host(self, token: str) -> None:
        if not self.is_host(token):
            raise RoomError("仅房主可执行此操作")

    def _drive_bots(self) -> list[Event]:
        """推进所有 AI，直到轮到某个人类或终局。"""
        events: list[Event] = []
        assert self.state is not None
        while self.state.phase is not Phase.GAME_OVER:
            actionable = [
                s.pid for s in self.seats if legal_actions(self.state, s.pid)
            ]
            if not actionable:
                break
            bot_pids = [pid for pid in actionable if pid in self._bots]
            if not bot_pids:
                break  # 等人类
            result = apply_action(self.state, self._bots[bot_pids[0]].choose(self.state))
            self.state = result.state
            events.extend(result.events)
        if self.state.phase is Phase.GAME_OVER:
            self.phase = RoomPhase.FINISHED
        return events


class RoomRegistry:
    """进程内房间表（MVP）。上线可换 Redis，接口不变。"""

    def __init__(self) -> None:
        self.rooms: dict[str, Room] = {}

    def create(self, host_name: str, difficulty: str = "normal") -> tuple[Room, Seat]:
        code = self._new_code()
        # 先建房再让房主入座，使 host_token 与 0 号座位一致
        room = Room(code=code, host_token="", difficulty=difficulty)
        self.rooms[code] = room
        host = room.join(host_name)
        room.host_token = host.token
        return room, host

    def get(self, code: str) -> Room:
        room = self.rooms.get((code or "").strip().upper())
        if room is None:
            raise RoomError("房间不存在（房间号错误或已解散）")
        return room

    def join(self, code: str, name: str) -> tuple[Room, Seat]:
        room = self.get(code)
        return room, room.join(name)

    def _new_code(self) -> str:
        for _ in range(100):
            code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(4))
            if code not in self.rooms:
                return code
        raise RoomError("房间号分配失败，请重试")  # pragma: no cover


registry = RoomRegistry()

__all__ = [
    "MAX_PLAYERS",
    "MIN_PLAYERS",
    "IllegalAction",
    "Room",
    "RoomError",
    "RoomPhase",
    "RoomRegistry",
    "Seat",
    "registry",
]
