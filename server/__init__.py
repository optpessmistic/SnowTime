"""联机服务端：房间管理与按玩家视角的状态投影（服务端权威）。"""

from server.rooms import (
    MAX_PLAYERS,
    MIN_PLAYERS,
    Room,
    RoomError,
    RoomPhase,
    RoomRegistry,
    Seat,
    registry,
)
from server.views import OpponentView, PlayerView, SelfView, project, project_spectator

__all__ = [
    "MAX_PLAYERS",
    "MIN_PLAYERS",
    "OpponentView",
    "PlayerView",
    "Room",
    "RoomError",
    "RoomPhase",
    "RoomRegistry",
    "Seat",
    "SelfView",
    "project",
    "project_spectator",
    "registry",
]
