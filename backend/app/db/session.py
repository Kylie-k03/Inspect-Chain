"""Engines and session factories. Owner: P2.

Two engines on the same database:
  * `engine` / SessionLocal: normal reads and writes (WAL mode, so readers never block).
  * `write_engine` / WriteSession: every transaction starts with BEGIN IMMEDIATE, which takes
    SQLite's write lock up front. Use it for anything that reads-then-writes shared state:
    chain appends (trust/append.py), batch transitions, signing. Two such transactions can
    never both read the same chain tip.

pysqlite normally issues its own deferred BEGIN, which defeats BEGIN IMMEDIATE, so the write
engine switches that off (isolation_level = None) and emits BEGIN IMMEDIATE itself.
"""

from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from ..config import get_settings

BUSY_TIMEOUT_MS = 5000


def _sqlite_pragmas(dbapi_conn) -> None:
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
    cur.execute("PRAGMA foreign_keys=ON")
    cur.close()


def make_engine(url: str | None = None, *, immediate: bool = False) -> Engine:
    settings = get_settings()
    url = url or settings.DATABASE_URL
    is_sqlite = url.startswith("sqlite")
    if is_sqlite and ":memory:" not in url:
        settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        url,
        connect_args={"check_same_thread": False, "timeout": BUSY_TIMEOUT_MS / 1000}
        if is_sqlite else {},
        pool_size=10,
        max_overflow=20,
    )
    if not is_sqlite:
        return engine

    @event.listens_for(engine, "connect")
    def _on_connect(dbapi_conn, _record) -> None:
        if immediate:
            dbapi_conn.isolation_level = None  # we issue BEGIN ourselves
        _sqlite_pragmas(dbapi_conn)

    if immediate:

        @event.listens_for(engine, "begin")
        def _on_begin(conn) -> None:
            conn.exec_driver_sql("BEGIN IMMEDIATE")

    return engine


engine = make_engine()
write_engine = make_engine(immediate=True)

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
WriteSession = sessionmaker(bind=write_engine, autoflush=False, expire_on_commit=False)


def get_session() -> Iterator[Session]:
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
