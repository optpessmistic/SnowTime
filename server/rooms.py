"""房间注册表：建房 / 加入 / 机器人填座 / 开始 / 出牌 / 重连（纯 Python）。

服务端权威（SnowTime-Plan.md Phase 4）：
- 客户端只送 token + 动作；座位号由服务端从 token 反查，**不信任**客户端自称的 pid
- 所有动作先过 engine.legal_actions 校验，非法即拒
- 下发的状态一律经 server.views.project 过滤，隐藏信息不出服务端

不依赖 NiceGUI：UI 通过 subscribe() 注册回调接收变更通知，便于单测与将来换传输层。
"""

from __future__ import annotations

import hashlib
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum

from ai import DIFFICULTIES, make_bot
from engine import (
    Action,
    CardKind,
    CommitCard,
    Event,
    GameConfig,
    GameState,
    IllegalAction,
    Phase,
    apply_action,
    legal_actions,
    new_game,
)
from server.chat import CHAT_COOLDOWN, MAX_CHAT_LENGTH, ChatInbox, ChatListener, ChatMessage
from server.views import PlayerView, project, project_spectator

MIN_PLAYERS, MAX_PLAYERS = 3, 5
MAX_NICKNAME_LENGTH = 24
ROOM_CODE_LENGTH = 8
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # 去掉易混的 I/O/0/1
ONLINE_SEED_BITS = 128
DEFAULT_MAX_ROOMS = 1_000
DEFAULT_ROOM_TTL_SECONDS = 6 * 60 * 60
DEFAULT_MAX_LOG_EVENTS = 500
DEFAULT_MAX_LISTENERS = 64
DEFAULT_MAX_NO_PROGRESS_ROUNDS = 3
DEFAULT_HOST_CLAIM_GRACE_SECONDS = 30


def _domain_seed(master_seed: int, domain: str) -> int:
    """从秘密主种子派生独立的 128-bit 随机域。"""
    payload = f"snowtime:{domain}:{master_seed}".encode()
    return int.from_bytes(hashlib.blake2b(payload, digest_size=16).digest(), "big")


class RoomError(Exception):
    """房间层面的操作错误（区别于引擎的 IllegalAction）。"""


class ChatCooldown(RoomError):
    """该座位刚发过消息，请稍后发送。"""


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
    connected: bool = False
    _chat: ChatInbox = field(default_factory=ChatInbox, init=False, repr=False, compare=False)


@dataclass
class Room:
    code: str
    host_token: str
    difficulty: str = "normal"
    seats: list[Seat] = field(default_factory=list)
    phase: RoomPhase = RoomPhase.LOBBY
    state: GameState | None = None
    log: list[Event] = field(default_factory=list)
    _game_id: int = field(default=0, init=False)
    _round_events: list[Event] = field(default_factory=list, init=False, repr=False)
    _completed_round: tuple[Event, ...] = field(default=(), init=False, repr=False)
    max_log_events: int = DEFAULT_MAX_LOG_EVENTS
    max_listeners: int = DEFAULT_MAX_LISTENERS
    max_no_progress_rounds: int | None = DEFAULT_MAX_NO_PROGRESS_ROUNDS
    host_claim_grace_seconds: float = DEFAULT_HOST_CLAIM_GRACE_SECONDS
    consecutive_no_progress_rounds: int = 0
    created_at: float = field(default_factory=time.monotonic)
    last_activity_at: float = field(default_factory=time.monotonic)
    _bots: dict = field(default_factory=dict)
    _listeners: list[Callable[[], None]] = field(default_factory=list)
    _connections: dict[str, set[str]] = field(default_factory=dict, repr=False)
    _disconnected_at: dict[str, float] = field(default_factory=dict, repr=False)
    _bot_master_seed: int | None = field(default=None, repr=False)
    _closed: bool = field(default=False, repr=False)
    _clock: Callable[[], float] = field(default=time.monotonic, repr=False, compare=False)
    _lock: object = field(default_factory=threading.RLock, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self.max_log_events <= 0:
            raise ValueError("max_log_events 必须大于 0")
        if self.max_listeners <= 0:
            raise ValueError("max_listeners 必须大于 0")
        if self.max_no_progress_rounds is not None and self.max_no_progress_rounds <= 0:
            raise ValueError("max_no_progress_rounds 必须大于 0 或为 None")
        if self.host_claim_grace_seconds < 0:
            raise ValueError("host_claim_grace_seconds 不能小于 0")

    # ---------------------------------------------------------------- 查询

    @property
    def humans(self) -> list[Seat]:
        with self._lock:
            return [s for s in self.seats if not s.is_bot]

    @property
    def closed(self) -> bool:
        with self._lock:
            return self._closed

    def seat_of(self, token: str) -> Seat:
        with self._lock:
            for s in self.seats:
                if s.token == token:
                    return s
            raise RoomError("无效的令牌（不在本房间）")

    def is_host(self, token: str) -> bool:
        with self._lock:
            return not self._closed and token == self.host_token

    def view_for(self, token: str | None) -> PlayerView | None:
        """token 视角的安全视图；None 或未开局返回旁观/空。"""
        with self._lock:
            if self._closed or self.state is None:
                return None
            state = self.state
            if token is None:
                return project_spectator(state)
            seat = next((s for s in self.seats if s.token == token), None)
            if seat is None:
                return project_spectator(state)
            return project(state, seat.pid)

    def table_snapshot(self, token: str | None) -> tuple[int, PlayerView | None, tuple[Event, ...]]:
        """Take a consistent view and the last fully resolved public event batch.

        A round may span multiple observer/healer decisions. Keep its events separate
        from the size-limited log, never exposing a pending private selection.
        """
        with self._lock:
            return self._game_id, self.view_for(token), self._completed_round

    def is_expired(self, now: float, ttl_seconds: float) -> bool:
        """返回房间是否超过空闲 TTL；调用方负责从注册表中移除。"""
        with self._lock:
            return self._closed or now - self.last_activity_at >= ttl_seconds

    def expire_if_idle(self, now: float, ttl_seconds: float) -> bool:
        """若已超过 TTL，则在房间锁内原子关闭并释放资源。"""
        with self._lock:
            if not self._closed and now - self.last_activity_at < ttl_seconds:
                return False
            self._dispose_locked()
            return True

    def recent_events(self, limit: int) -> tuple[Event, ...]:
        """在线程锁内截取最近事件，避免 UI 与后台动作并发迭代可变日志。"""
        if limit <= 0:
            raise ValueError("limit 必须大于 0")
        with self._lock:
            return tuple(self.log[-limit:])

    # ---------------------------------------------------------------- 订阅

    def subscribe(self, cb: Callable[[], None]) -> Callable[[], None]:
        with self._lock:
            self._ensure_open()
            if len(self._listeners) >= self.max_listeners:
                raise RoomError(f"房间连接数已达上限（{self.max_listeners}）")
            self._listeners.append(cb)

        def unsubscribe() -> None:
            with self._lock:
                if cb in self._listeners:
                    self._listeners.remove(cb)

        return unsubscribe

    def notify(self) -> None:
        # 回调执行期间持有房间的可重入锁，确保观察者不会看见另一个并发动作的半截状态。
        with self._lock:
            for cb in list(self._listeners):
                try:
                    cb()
                except Exception:  # noqa: BLE001 — 单个客户端异常不能拖垮房间
                    if cb in self._listeners:
                        self._listeners.remove(cb)

    # ---------------------------------------------------------------- 房间聊天

    def _chat_seat(self, token: str) -> Seat:
        self._ensure_open()
        seat = self.seat_of(token)
        if seat.is_bot:
            raise RoomError("仅真人玩家可以使用聊天")
        return seat

    def subscribe_chat(
        self, token: str, callback: ChatListener
    ) -> tuple[tuple[ChatMessage, ...], Callable[[], None]]:
        """原子获取入座后的聊天记录并订阅增量；刷新页面不会遗漏或重复消息。"""
        with self._lock:
            inbox = self._chat_seat(token)._chat
            if sum(len(s._chat.listeners) for s in self.seats) >= self.max_listeners:
                raise RoomError("聊天连接数已达上限")
            key = object()
            inbox.listeners[key] = callback
            history = tuple(inbox.history)

        def unsubscribe() -> None:
            with self._lock:
                inbox.listeners.pop(key, None)

        return history, unsubscribe

    def send_chat(self, token: str, text: str) -> None:
        """聊天与对局事件分开广播，发送消息不会触发整桌重绘或重置选牌。"""
        with self._lock:
            sender = self._chat_seat(token)
            if not sender.connected:
                raise RoomError("请先连接房间")
            if not isinstance(text, str) or len(text) > MAX_CHAT_LENGTH:
                raise RoomError(f"消息不能超过 {MAX_CHAT_LENGTH} 字")
            text = " ".join(text.split())
            if not text or any(not c.isprintable() and c != "\u200d" for c in text):
                raise RoomError("请输入有效消息")
            now = self._clock()
            last = sender._chat.last_sent_at
            if last is not None and now - last < CHAT_COOLDOWN:
                raise ChatCooldown("发送太快，请稍后再试")
            sender._chat.last_sent_at = now
            self._touch()
            for seat in self.humans:
                seat._chat.publish(ChatMessage(sender.pid, sender.name, text, seat is sender))

    # ---------------------------------------------------------------- 变更

    def join(self, name: str, *, connected: bool = False) -> Seat:
        with self._lock:
            self._ensure_open()
            if self.phase is not RoomPhase.LOBBY:
                raise RoomError("对局已开始，无法加入")
            if len(self.seats) >= MAX_PLAYERS:
                raise RoomError(f"房间已满（上限 {MAX_PLAYERS} 人）")
            name = (name or "").strip()
            if len(name) > MAX_NICKNAME_LENGTH:
                raise RoomError(f"昵称不能超过 {MAX_NICKNAME_LENGTH} 个字符")
            seat = Seat(
                pid=len(self.seats),
                name=name or f"玩家{len(self.seats) + 1}",
                token=secrets.token_urlsafe(16),
                connected=connected,
            )
            self.seats.append(seat)
            self._touch()
            self.notify()
            return seat

    def add_bot(self, token: str) -> Seat:
        with self._lock:
            self._ensure_open()
            self._require_host(token)
            if self.phase is not RoomPhase.LOBBY:
                raise RoomError("对局已开始")
            if len(self.seats) >= MAX_PLAYERS:
                raise RoomError(f"房间已满（上限 {MAX_PLAYERS} 人）")
            pid = len(self.seats)
            seat = Seat(
                pid=pid,
                name=f"AI{pid}",
                token=secrets.token_urlsafe(16),
                is_bot=True,
                connected=True,
            )
            self.seats.append(seat)
            self._touch()
            self.notify()
            return seat

    def remove_seat(self, token: str, target_pid: int) -> None:
        """房主移除一个座位（仅大厅阶段）。移除后 pid 重排以保持连续。"""
        with self._lock:
            self._ensure_open()
            self._require_host(token)
            if self.phase is not RoomPhase.LOBBY:
                raise RoomError("对局已开始")
            target = next((s for s in self.seats if s.pid == target_pid), None)
            if target is None:
                raise RoomError("座位不存在")
            if target.token == self.host_token:
                raise RoomError("房主不能移除自己")
            self.seats.remove(target)
            target._chat.publish(None)
            self._connections.pop(target.token, None)
            self._disconnected_at.pop(target.token, None)
            for i, s in enumerate(self.seats):
                s.pid = i
            self._touch()
            self.notify()

    def set_difficulty(self, token: str, difficulty: str) -> None:
        with self._lock:
            self._ensure_open()
            self._require_host(token)
            if difficulty not in DIFFICULTIES:
                raise RoomError(f"未知难度 {difficulty!r}")
            self.difficulty = difficulty
            self._touch()
            self.notify()

    def start(self, token: str, seed: int | None = None) -> None:
        with self._lock:
            self._ensure_open()
            self._require_host(token)
            if self.phase is not RoomPhase.LOBBY:
                raise RoomError("对局已开始")
            if not MIN_PLAYERS <= len(self.seats) <= MAX_PLAYERS:
                raise RoomError(
                    f"需要 {MIN_PLAYERS}-{MAX_PLAYERS} 名玩家（含 AI），当前 {len(self.seats)}"
                )
            offline = [s.name for s in self.humans if not s.connected]
            if offline:
                raise RoomError(f"有玩家掉线，无法开始：{', '.join(offline)}")

            if seed is None:
                game_seed = secrets.randbits(ONLINE_SEED_BITS)
                bot_master_seed = secrets.randbits(ONLINE_SEED_BITS)
            else:
                # 显式 seed 只用于测试/可复现对局；仍通过独立域派生 bot 主种子。
                game_seed = seed
                bot_master_seed = _domain_seed(seed, "bots")
            self._bot_master_seed = bot_master_seed
            self.state = new_game(GameConfig(num_players=len(self.seats), seed=game_seed))
            self._game_id += 1
            self._bots = {
                s.pid: make_bot(
                    self.difficulty,
                    s.pid,
                    seed=_domain_seed(bot_master_seed, f"bot:{s.pid}"),
                )
                for s in self.seats
                if s.is_bot
            }
            self.phase = RoomPhase.PLAYING
            self.log.clear()
            self.consecutive_no_progress_rounds = 0
            self._drive_bots()
            self._touch()
            self.notify()

    def act(self, token: str, action: Action) -> list[Event]:
        """执行一个玩家动作。座位号来自 token，客户端自称的 pid 不被信任。"""
        with self._lock:
            self._ensure_open()
            if self.phase is not RoomPhase.PLAYING or self.state is None:
                raise RoomError("当前不在对局中")
            seat = self.seat_of(token)
            if seat.is_bot:
                raise RoomError("不能替 AI 出牌")
            # 强制改写 pid：即便客户端伪造 pid，也只能操作自己的座位
            action = action.model_copy(update={"pid": seat.pid})
            self._reject_stalling_action(action)

            before_round = self.state.round_no
            before_score = sum(p.score for p in self.state.players)
            result = apply_action(self.state, action)  # 非法动作抛 IllegalAction
            self.state = result.state
            events = list(result.events)
            events.extend(self._drive_bots())
            self._record_events(events)
            self._round_events.extend(events)
            if self.state.round_no != before_round or self.state.phase is Phase.GAME_OVER:
                self._completed_round = tuple(self._round_events)
                self._round_events.clear()
            self._update_progress(before_round, before_score)
            if self.state.phase is Phase.GAME_OVER:
                self.phase = RoomPhase.FINISHED
            self._touch()
            self.notify()
            return events

    def mark_connected(
        self,
        token: str,
        connected: bool,
        connection_id: str | None = None,
    ) -> None:
        """更新连接状态；connection_id 允许同一座位同时存在多个连接。

        省略 connection_id 时保留旧 API 的直接布尔语义，便于非 WebSocket 调用方
        与已有测试继续使用。
        """
        with self._lock:
            self._ensure_open()
            seat = self.seat_of(token)
            before = seat.connected
            if connection_id is None:
                self._connections.pop(token, None)
                seat.connected = connected
            else:
                connections = self._connections.setdefault(token, set())
                if connected:
                    connections.add(connection_id)
                else:
                    connections.discard(connection_id)
                if not connections:
                    self._connections.pop(token, None)
                seat.connected = bool(connections)
            if seat.connected != before:
                if seat.connected:
                    self._disconnected_at.pop(token, None)
                else:
                    self._disconnected_at[token] = self._clock()
                self._touch()
                self.notify()

    def claim_host(self, token: str) -> None:
        """当前房主掉线超过宽限期后，由已连接真人座位主动接管。"""
        with self._lock:
            self._ensure_open()
            claimant = self.seat_of(token)
            if claimant.is_bot or not claimant.connected:
                raise RoomError("只有已连接的真人玩家可以接管房主")
            current_host = next((s for s in self.seats if s.token == self.host_token), None)
            if current_host is None:
                raise RoomError("当前房主座位不存在")
            if current_host.connected:
                raise RoomError("当前房主仍在线，无法接管")
            disconnected_at = self._disconnected_at.get(current_host.token)
            if disconnected_at is None:
                raise RoomError("无法确认房主掉线时间，请稍后重试")
            offline_seconds = self._clock() - disconnected_at
            if offline_seconds < self.host_claim_grace_seconds:
                remaining = self.host_claim_grace_seconds - offline_seconds
                raise RoomError(f"房主掉线宽限期尚余 {remaining:.0f} 秒")
            self.host_token = claimant.token
            self._disconnected_at.pop(current_host.token, None)
            self._disconnected_at.pop(claimant.token, None)
            self._touch()
            self.notify()

    def restart(self, token: str) -> None:
        """终局后房主再开一局（保留座位与阵容）。"""
        with self._lock:
            self._ensure_open()
            self._require_host(token)
            if self.phase is not RoomPhase.FINISHED:
                raise RoomError("本局尚未结束")
            self._reset_to_lobby()
            self._touch()
            self.notify()

    def abort(self, token: str) -> None:
        """房主中止卡死的进行中对局并返回大厅，以便移除掉线座位后重开。"""
        with self._lock:
            self._ensure_open()
            self._require_host(token)
            if self.phase is not RoomPhase.PLAYING:
                raise RoomError("当前没有可中止的对局")
            self._reset_to_lobby()
            self._touch()
            self.notify()

    # ---------------------------------------------------------------- 内部

    def _ensure_open(self) -> None:
        if self._closed:
            raise RoomError("房间已解散")

    def _touch(self) -> None:
        self.last_activity_at = self._clock()

    def _require_host(self, token: str) -> None:
        if not self.is_host(token):
            raise RoomError("仅房主可执行此操作")

    def _record_events(self, events: list[Event]) -> None:
        self.log.extend(events)
        overflow = len(self.log) - self.max_log_events
        if overflow > 0:
            del self.log[:overflow]

    def _reject_stalling_action(self, action: Action) -> None:
        if (
            self.max_no_progress_rounds is not None
            and self.consecutive_no_progress_rounds >= self.max_no_progress_rounds
            and isinstance(action, CommitCard)
            and action.card.kind is CardKind.RECOVER
        ):
            raise RoomError(
                f"连续 {self.consecutive_no_progress_rounds} 回合无人得分，请改出数字牌推进对局"
            )

    def _update_progress(self, before_round: int, before_score: int) -> None:
        """在完整回合结束后更新防挂机计数；有任何得分即清零。"""
        assert self.state is not None
        completed_rounds = max(0, self.state.round_no - before_round)
        if not completed_rounds:
            return
        after_score = sum(p.score for p in self.state.players)
        if after_score > before_score:
            self.consecutive_no_progress_rounds = 0
        else:
            self.consecutive_no_progress_rounds += completed_rounds

    def _reset_to_lobby(self) -> None:
        self.phase = RoomPhase.LOBBY
        self.state = None
        self._round_events.clear()
        self._completed_round = ()
        self.log.clear()
        self._bots.clear()
        self._bot_master_seed = None
        self.consecutive_no_progress_rounds = 0

    def dispose(self) -> None:
        """释放注册表不再持有的房间资源；幂等。"""
        with self._lock:
            self._dispose_locked()

    def _dispose_locked(self) -> None:
        if self._closed:
            return
        listeners = tuple(self._listeners)
        self._closed = True
        self.state = None
        self._round_events.clear()
        self._completed_round = ()
        self.log.clear()
        self._bots.clear()
        self._listeners.clear()
        for seat in self.seats:
            seat._chat.publish(None)
        self._connections.clear()
        self._disconnected_at.clear()
        self._bot_master_seed = None
        # 页面监听器只负责把刷新调度回各自事件循环；先关闭状态再发最后一次
        # 通知，让仍在线的页面显示“房间已关闭”，随后释放所有订阅。
        for cb in listeners:
            try:
                cb()
            except Exception:  # noqa: BLE001 — 关闭流程不能被单个客户端阻断
                pass

    def _drive_bots(self) -> list[Event]:
        """推进所有 AI，直到轮到某个人类或终局。"""
        events: list[Event] = []
        assert self.state is not None
        while self.state.phase is not Phase.GAME_OVER:
            actionable = [s.pid for s in self.seats if legal_actions(self.state, s.pid)]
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

    def __init__(
        self,
        *,
        max_rooms: int = DEFAULT_MAX_ROOMS,
        room_ttl_seconds: float | None = DEFAULT_ROOM_TTL_SECONDS,
        max_log_events: int = DEFAULT_MAX_LOG_EVENTS,
        max_listeners: int = DEFAULT_MAX_LISTENERS,
        max_no_progress_rounds: int | None = DEFAULT_MAX_NO_PROGRESS_ROUNDS,
        host_claim_grace_seconds: float = DEFAULT_HOST_CLAIM_GRACE_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_rooms <= 0:
            raise ValueError("max_rooms 必须大于 0")
        if room_ttl_seconds is not None and room_ttl_seconds <= 0:
            raise ValueError("room_ttl_seconds 必须大于 0 或为 None")
        if max_log_events <= 0:
            raise ValueError("max_log_events 必须大于 0")
        if max_listeners <= 0:
            raise ValueError("max_listeners 必须大于 0")
        if max_no_progress_rounds is not None and max_no_progress_rounds <= 0:
            raise ValueError("max_no_progress_rounds 必须大于 0 或为 None")
        if host_claim_grace_seconds < 0:
            raise ValueError("host_claim_grace_seconds 不能小于 0")
        self.max_rooms = max_rooms
        self.room_ttl_seconds = room_ttl_seconds
        self.max_log_events = max_log_events
        self.max_listeners = max_listeners
        self.max_no_progress_rounds = max_no_progress_rounds
        self.host_claim_grace_seconds = host_claim_grace_seconds
        self._clock = clock
        self._lock = threading.RLock()
        self.rooms: dict[str, Room] = {}

    def create(
        self,
        host_name: str,
        difficulty: str = "normal",
        *,
        connected: bool = False,
    ) -> tuple[Room, Seat]:
        if difficulty not in DIFFICULTIES:
            raise RoomError(f"未知难度 {difficulty!r}")
        self.cleanup_expired()
        with self._lock:
            if len(self.rooms) >= self.max_rooms:
                raise RoomError(f"服务器房间已满（上限 {self.max_rooms} 间），请稍后重试")
            code = self._new_code()
            now = self._clock()
            # 完成房主入座后再发布到注册表，避免并发 get 看到半初始化房间。
            room = Room(
                code=code,
                host_token="",
                difficulty=difficulty,
                max_log_events=self.max_log_events,
                max_listeners=self.max_listeners,
                max_no_progress_rounds=self.max_no_progress_rounds,
                host_claim_grace_seconds=self.host_claim_grace_seconds,
                created_at=now,
                last_activity_at=now,
                _clock=self._clock,
            )
            host = room.join(host_name, connected=connected)
            room.host_token = host.token
            self.rooms[code] = room
            return room, host

    def get(self, code: str) -> Room:
        self.cleanup_expired()
        with self._lock:
            room = self.rooms.get(self._normalize_code(code))
        if room is None or room.closed:
            raise RoomError("房间不存在（房间号错误或已解散）")
        return room

    def join(self, code: str, name: str, *, connected: bool = False) -> tuple[Room, Seat]:
        room = self.get(code)
        return room, room.join(name, connected=connected)

    def remove(self, code: str) -> Room | None:
        """显式解散房间并释放状态、日志、机器人和监听器。"""
        with self._lock:
            room = self.rooms.pop(self._normalize_code(code), None)
        if room is not None:
            room.dispose()
        return room

    def cleanup_expired(self, now: float | None = None) -> list[str]:
        """移除超过空闲 TTL 的房间，返回被清理的房间号。"""
        if self.room_ttl_seconds is None:
            return []
        if now is None:
            now = self._clock()
        with self._lock:
            snapshot = list(self.rooms.items())
        expired = [
            (code, room)
            for code, room in snapshot
            if room.expire_if_idle(now, self.room_ttl_seconds)
        ]
        with self._lock:
            expired_codes = [code for code, room in expired if self.rooms.get(code) is room]
            for code in expired_codes:
                self.rooms.pop(code)
        return expired_codes

    def _new_code(self) -> str:
        for _ in range(100):
            code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(ROOM_CODE_LENGTH))
            if code not in self.rooms:
                return code
        raise RoomError("房间号分配失败，请重试")  # pragma: no cover

    @staticmethod
    def _normalize_code(code: str) -> str:
        return (code or "").strip().upper()


registry = RoomRegistry()

__all__ = [
    "DEFAULT_HOST_CLAIM_GRACE_SECONDS",
    "DEFAULT_MAX_LOG_EVENTS",
    "DEFAULT_MAX_LISTENERS",
    "DEFAULT_MAX_NO_PROGRESS_ROUNDS",
    "DEFAULT_MAX_ROOMS",
    "DEFAULT_ROOM_TTL_SECONDS",
    "MAX_PLAYERS",
    "MAX_NICKNAME_LENGTH",
    "MIN_PLAYERS",
    "ONLINE_SEED_BITS",
    "ROOM_CODE_LENGTH",
    "IllegalAction",
    "Room",
    "RoomError",
    "RoomPhase",
    "RoomRegistry",
    "Seat",
    "registry",
]
