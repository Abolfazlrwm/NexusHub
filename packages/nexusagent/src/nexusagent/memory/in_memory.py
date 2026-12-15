"""In-memory conversation history with an optional sliding window."""

from __future__ import annotations

from collections.abc import Iterable

from ..types import Message, Role
from .base import BaseMemory


class InMemoryMemory(BaseMemory):
    """Keeps the conversation in process memory.

    When ``max_messages`` is set, the oldest messages are dropped once the
    history grows past the limit — except system messages, which are pinned
    so the agent's instructions survive every trim. Trimming happens in
    whole turns: an assistant message that requested tool calls is never
    separated from its tool results, since providers reject a history where
    a tool result has no matching request.
    """

    def __init__(self, max_messages: int | None = None) -> None:
        if max_messages is not None:
            if isinstance(max_messages, bool) or not isinstance(max_messages, int):
                raise TypeError("max_messages must be an integer or None")
            if max_messages < 1:
                raise ValueError("max_messages must be at least 1")
        self._max_messages = max_messages
        self._messages: list[Message] = []

    @property
    def max_messages(self) -> int | None:
        """History size limit, or ``None`` for unbounded history."""
        return self._max_messages

    async def add(self, message: Message) -> None:
        self._messages.append(message)
        self._trim()

    async def extend(self, messages: Iterable[Message]) -> None:
        # Materialize before mutating: if a generator fails partway through,
        # a partial turn must not leak into history or bypass the window.
        batch = list(messages)
        self._messages.extend(batch)
        self._trim()

    async def messages(self) -> list[Message]:
        return list(self._messages)

    async def clear(self) -> None:
        self._messages.clear()

    def _trim(self) -> None:
        """Drop the oldest complete turns until within the limit."""
        if self._max_messages is None:
            return
        while len(self._messages) > self._max_messages:
            start = self._first_removable()
            if start is None:
                return
            boundary = self._turn_boundary(start)
            if boundary is None or boundary >= len(self._messages):
                # Nothing removable without breaking the history up: either
                # only pinned system messages remain, or the trailing turn
                # would be cut. Consistency wins over the budget.
                return
            del self._messages[start:boundary]

    def _first_removable(self) -> int | None:
        """Index of the first non-system message, or ``None``."""
        for index, message in enumerate(self._messages):
            if message.role is not Role.SYSTEM:
                return index
        return None

    def _turn_boundary(self, start: int) -> int | None:
        """Index one past the oldest removable turn starting at ``start``."""
        head = self._messages[start]
        if head.role is Role.ASSISTANT and head.tool_calls:
            # Keep the request together with every result it produced.
            start += 1
            while start < len(self._messages) and self._messages[start].role is Role.TOOL:
                start += 1
            return start
        return start + 1
