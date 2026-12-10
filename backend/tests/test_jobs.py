# Очередь фоновых задач: постановка, атомарная заявка, retry с бэкоффом и
# встроенный режим тестов.

import asyncio
import time

import pytest

from backend import jobs
from backend.db import connection


@pytest.fixture(autouse=True)
def clean_jobs(monkeypatch):
    # база на xdist-воркере общая для всех тестов: без очистки незакрытые
    # строки перетекли бы в соседние тесты и в их run_pending()
    with connection() as conn:
        conn.execute("delete from jobs")
    yield
    with connection() as conn:
        conn.execute("delete from jobs")


@pytest.fixture
def no_inline(monkeypatch):
    monkeypatch.delenv("PINLY_JOBS_INLINE", raising=False)


def _jobs():
    with connection() as conn:
        return [dict(r) for r in conn.execute("select * from jobs").fetchall()]


def test_enqueue_writes_row(no_inline):
    job_id = asyncio.run(jobs.enqueue("vectorize", {"pinId": "up-1"}))
    assert job_id
    rows = _jobs()
    assert len(rows) == 1
    assert rows[0]["kind"] == "vectorize"
    assert rows[0]["status"] == "queued"


def test_run_pending_executes_and_deletes(no_inline, monkeypatch):
    seen = []

    @jobs.handler("test-echo")
    async def echo(payload):
        seen.append(payload)

    try:
        asyncio.run(jobs.enqueue("test-echo", {"x": 1}))
        processed = asyncio.run(jobs.run_pending())
        assert processed == 1
        assert seen == [{"x": 1}]
        assert _jobs() == []  # выполненная задача удаляется
    finally:
        jobs._handlers.pop("test-echo", None)


def test_retry_then_failed(no_inline, monkeypatch):
    calls = {"n": 0}

    @jobs.handler("test-boom")
    async def boom(payload):
        calls["n"] += 1
        raise RuntimeError("упс")

    try:
        monkeypatch.setattr(jobs, "BACKOFF_S", (0.0, 0.0, 0.0))
        asyncio.run(jobs.enqueue("test-boom", {}, delay_s=-1))
        asyncio.run(jobs.run_pending())
        asyncio.run(jobs.run_pending())
        asyncio.run(jobs.run_pending())
        rows = _jobs()
        assert calls["n"] == 3
        assert len(rows) == 1
        assert rows[0]["status"] == "failed"
        assert "упс" in rows[0]["last_error"]
    finally:
        jobs._handlers.pop("test-boom", None)


def test_unknown_kind_fails_job(no_inline, monkeypatch):
    monkeypatch.setattr(jobs, "BACKOFF_S", (0.0, 0.0, 0.0))
    asyncio.run(jobs.enqueue("no-such-kind", {}))
    for _ in range(3):
        asyncio.run(jobs.run_pending())
    rows = _jobs()
    assert rows[0]["status"] == "failed"
    assert "нет обработчика" in rows[0]["last_error"]


def test_disabled_queue_returns_none(monkeypatch):
    monkeypatch.setenv("PINLY_JOBS_DISABLED", "1")
    job_id = asyncio.run(jobs.enqueue("vectorize", {}))
    assert job_id is None
    assert _jobs() == []


def test_inline_mode_executes_immediately(monkeypatch):
    monkeypatch.setenv("PINLY_JOBS_INLINE", "1")
    seen = []

    @jobs.handler("test-inline")
    async def echo(payload):
        seen.append(payload)

    try:
        asyncio.run(jobs.enqueue("test-inline", {"y": 2}))
        assert seen == [{"y": 2}]
        assert _jobs() == []  # в строку ничего не писалось
    finally:
        jobs._handlers.pop("test-inline", None)


def test_requeue_stale(no_inline):
    with connection() as conn:
        now = time.time()
        conn.execute(
            "insert into jobs (id, kind, payload, status, run_at, created_at, updated_at) "
            "values ('stale-1', 'vectorize', '{}', 'running', ?, ?, ?)",
            (now, now, now),
        )
    assert jobs.requeue_stale() == 1
    rows = _jobs()
    assert rows[0]["status"] == "queued"
