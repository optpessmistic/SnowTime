"""Small, testable adapter between NiceGUI lifecycle hooks and a room seat."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from server import PlayerView


def same_pending_choice(previous: PlayerView | None, current: PlayerView) -> bool:
    """An opponent's response or a presence update doesn't invalidate our controls."""
    return (
        previous is not None
        and bool(current.my_actions)
        and previous.viewer_pid == current.viewer_pid
        and previous.round_no == current.round_no
        and previous.phase == current.phase
        and previous.me == current.me
        and previous.my_actions == current.my_actions
        and previous.branches == current.branches
    )


class ConnectableRoom(Protocol):
    def mark_connected(
        self,
        token: str,
        connected: bool,
        connection_id: str | None = None,
    ) -> None: ...


@dataclass
class RoomConnection:
    """Keep a subscription alive across transient socket reconnects.

    NiceGUI calls ``on_disconnect`` even when the same page is about to
    reconnect, and an old socket can disconnect after its replacement has
    connected. Presence and subscription cleanup therefore both belong to
    ``on_delete`` (after the reconnect timeout), while ``on_connect`` restores
    or establishes the page's connection lease.
    """

    room: ConnectableRoom
    token: str | None
    connection_id: str
    unsubscribe: Callable[[], None]
    _deleted: bool = False

    def on_connect(self) -> None:
        if not self._deleted and self.token is not None:
            self.room.mark_connected(self.token, True, self.connection_id)

    def on_disconnect(self) -> None:
        """Keep the lease during NiceGUI's transient reconnect window."""

    def on_delete(self) -> None:
        if self._deleted:
            return
        try:
            if self.token is not None:
                self.room.mark_connected(self.token, False, self.connection_id)
        finally:
            # A room may already have expired or the seat may have been kicked.
            # Subscription cleanup must still happen in either case.
            self.unsubscribe()
            self._deleted = True


__all__ = ["RoomConnection", "same_pending_choice"]
