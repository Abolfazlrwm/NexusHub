"""Tests for conversation memory."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from nexusagent.memory import InMemoryMemory
from nexusagent.types import Message, Role, ToolCall


async def test_add_and_snapshot() -> None:
    memory = InMemoryMemory()
    await memory.add(Message.user("hello"))
    snapshot = await memory.messages()
    assert [m.role for m in snapshot] == [Role.USER]
    assert snapshot == await memory.messages()


async def test_snapshot_is_a_copy() -> None:
    memory = InMemoryMemory()
    await memory.add(Message.user("hello"))
    snapshot = await memory.messages()
    snapshot.clear()
    assert len(await memory.messages()) == 1


async def test_extend_preserves_order() -> None:
    memory = InMemoryMemory()
    await memory.extend(
        [
            Message.system("sys"),
            Message.user("one"),
            Message.assistant("two"),
        ]
    )
    roles = [m.role for m in await memory.messages()]
    assert roles == [Role.SYSTEM, Role.USER, Role.ASSISTANT]


async def test_clear() -> None:
    memory = InMemoryMemory()
    await memory.add(Message.user("hello"))
    await memory.clear()
    assert await memory.messages() == []


async def test_unbounded_by_default() -> None:
    memory = InMemoryMemory()
    for index in range(50):
        await memory.add(Message.user(f"m{index}"))
    assert len(await memory.messages()) == 50


async def test_window_trims_oldest_first() -> None:
    memory = InMemoryMemory(max_messages=3)
    await memory.extend(
        [
            Message.user("first"),
            Message.user("second"),
            Message.user("third"),
            Message.user("fourth"),
        ]
    )
    snapshot = await memory.messages()
    assert len(snapshot) == 3
    assert [m.content for m in snapshot] == ["second", "third", "fourth"]


async def test_window_pins_system_messages() -> None:
    memory = InMemoryMemory(max_messages=3)
    await memory.add(Message.system("instructions"))
    for index in range(5):
        await memory.add(Message.user(f"m{index}"))
    snapshot = await memory.messages()
    assert len(snapshot) == 3
    assert snapshot[0].role is Role.SYSTEM  # instructions survived every trim
    assert snapshot[0].content == "instructions"
    assert [m.content for m in snapshot[1:]] == ["m3", "m4"]


async def test_extend_trims_once_after_bulk_add() -> None:
    memory = InMemoryMemory(max_messages=4)
    await memory.extend([Message.system("s"), Message.user("u1"), Message.user("u2")])
    await memory.extend([Message.user("u3"), Message.user("u4"), Message.user("u5")])
    snapshot = await memory.messages()
    assert [m.content for m in snapshot] == ["s", "u3", "u4", "u5"]


async def test_window_never_splits_a_tool_call_group() -> None:
    # Dropping the assistant request but keeping its tool result (or vice
    # versa) produces a history providers reject with a 400.
    memory = InMemoryMemory(max_messages=4)
    call = ToolCall(id="c1", name="calc", arguments={"expression": "1+1"})
    await memory.add(Message.system("sys"))
    await memory.add(Message.user("hi"))
    await memory.add(Message.assistant(None, [call]))
    await memory.add(Message.tool("2", tool_call_id="c1", name="calc"))
    await memory.add(Message.assistant("the answer is 2"))
    snapshot = await memory.messages()
    assert [m.role for m in snapshot] == [Role.SYSTEM, Role.ASSISTANT, Role.TOOL, Role.ASSISTANT]
    assert snapshot[1].tool_calls[0].id == "c1"
    assert snapshot[2].tool_call_id == "c1"


async def test_window_drops_whole_turns_rather_than_cutting_the_open_group() -> None:
    memory = InMemoryMemory(max_messages=3)
    call = ToolCall(id="c1", name="calc", arguments={})
    await memory.extend(
        [
            Message.assistant(None, [call]),
            Message.tool("2", tool_call_id="c1"),
            Message.user("next"),
        ]
    )
    await memory.add(Message.user("again"))
    snapshot = await memory.messages()
    assert [m.content for m in snapshot] == ["next", "again"]


def test_invalid_window_size_rejected() -> None:
    with pytest.raises(ValueError, match="at least 1"):
        InMemoryMemory(max_messages=0)


async def test_failed_bulk_iterator_leaves_the_window_intact() -> None:
    memory = InMemoryMemory(max_messages=2)
    await memory.extend([Message.user("initial"), Message.assistant("answer")])
    before = await memory.messages()

    def interrupted_batch() -> Iterator[Message]:
        yield Message.user("partial")
        raise RuntimeError("interrupted batch")

    with pytest.raises(RuntimeError, match="interrupted batch"):
        await memory.extend(interrupted_batch())
    assert await memory.messages() == before


async def test_extending_with_a_generator_keeps_only_the_final_window() -> None:
    memory = InMemoryMemory(max_messages=2)
    await memory.extend(Message.user(f"item {index}") for index in range(5))
    assert [message.content for message in await memory.messages()] == ["item 3", "item 4"]


@pytest.mark.parametrize("limit", [True, 1.5, float("nan")])
def test_non_integer_limits_are_rejected(limit: object) -> None:
    with pytest.raises(TypeError, match="max_messages"):
        InMemoryMemory(max_messages=limit)  # type: ignore[arg-type]
