"""Query-shape regressions: work must not scale with stored rows."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import timedelta

from sqlalchemy import event
from sqlmodel import Session, select

from nexushub_api import crud
from nexushub_api.db import engine_from_settings
from nexushub_api.models import ApiKey, utcnow
from nexushub_api.schemas import SessionCreate


@contextmanager
def count_statements(settings):
    engine = engine_from_settings(settings)
    statements: list[str] = []

    def record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        yield statements
    finally:
        event.remove(engine, "before_cursor_execute", record)


def _seed_transcript(settings, agent_id, sessions=3, messages=40):
    with Session(engine_from_settings(settings)) as db:
        agent = crud.get_agent(db, agent_id)
        for index in range(sessions):
            chat = crud.create_session(db, agent, SessionCreate(title=f"s{index}"))
            for number in range(messages):
                crud.add_message(db, chat.id, role="user", content=f"m{number}")
            crud.create_run(db, agent=agent, text_input="x", chat_session_id=chat.id)
        db.commit()


def test_agent_delete_uses_constant_statements(client, headers, agent, settings):
    _seed_transcript(settings, agent["id"])
    with count_statements(settings) as statements:
        response = client.delete(f"/v1/agents/{agent['id']}", headers=headers)
    assert response.status_code == 204
    deletes = [s for s in statements if s.lstrip().upper().startswith("DELETE")]
    # runs, messages, sessions, agent — not one DELETE per row (120+ before).
    assert len(deletes) == 4

    with Session(engine_from_settings(settings)) as db:
        assert crud.count_api_keys(db) == 1  # unrelated rows untouched


def test_message_page_is_windowed_in_sql(client, headers, agent, settings):
    _seed_transcript(settings, agent["id"], sessions=1, messages=30)
    chat_id = client.get(f"/v1/agents/{agent['id']}/sessions", headers=headers).json()[
        "items"
    ][0]["id"]
    with count_statements(settings) as statements:
        page = client.get(
            f"/v1/sessions/{chat_id}/messages",
            params={"limit": 5, "offset": 10},
            headers=headers,
        ).json()
    assert page["total"] == 30
    assert [item["content"] for item in page["items"]] == [f"m{n}" for n in range(10, 15)]
    message_selects = [s for s in statements if "FROM messages" in s and "count" not in s]
    assert all("LIMIT" in s for s in message_selects)


def test_last_used_at_is_written_at_most_once_per_minute(client, headers, settings):
    client.get("/v1/agents", headers=headers)
    with count_statements(settings) as statements:
        for _ in range(5):
            client.get("/v1/agents", headers=headers)
    assert not [s for s in statements if s.lstrip().upper().startswith("UPDATE API_KEYS")]

    # Once the resolution window has passed, the timestamp moves again.
    with Session(engine_from_settings(settings)) as db:
        key = db.exec(select(ApiKey)).first()
        key.last_used_at = utcnow() - timedelta(minutes=5)
        db.add(key)
        db.commit()
        stale = key.last_used_at
    client.get("/v1/agents", headers=headers)
    with Session(engine_from_settings(settings)) as db:
        key = db.exec(select(ApiKey)).first()
        assert key.last_used_at.replace(tzinfo=None) > stale.replace(tzinfo=None)
