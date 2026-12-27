"""Bounded, per-seat chat inboxes. Callers hold the room lock."""

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

MAX_CHAT_LENGTH = 160
CHAT_HISTORY = 50
CHAT_COOLDOWN = 1.0


@dataclass(frozen=True, slots=True)
class ChatMessage:
    """Public fields only. Seat numbers and names are snapshots at send time."""

    pid: int
    name: str
    text: str
    mine: bool


# None revokes access when this seat leaves or its room closes.
ChatListener = Callable[[ChatMessage | None], None]


class ChatInbox:
    """New seats start empty, even if a previous occupant had the same name or pid."""

    def __init__(self) -> None:
        self.history: deque[ChatMessage] = deque(maxlen=CHAT_HISTORY)
        self.listeners: dict[object, ChatListener] = {}
        self.last_sent_at: float | None = None

    def publish(self, message: ChatMessage | None) -> None:
        if message is not None:
            self.history.append(message)
        else:
            self.history.clear()
        for key, callback in tuple(self.listeners.items()):
            try:
                callback(message)
            except Exception:  # A broken connection must not block the other players.
                self.listeners.pop(key, None)
        if message is None:
            self.listeners.clear()
