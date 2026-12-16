from collections.abc import Generator

import logging

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.core.config import DATA_DIR, RASTER_DIR, settings


DATA_DIR.mkdir(parents=True, exist_ok=True)
RASTER_DIR.mkdir(parents=True, exist_ok=True)

def normalize_database_url(url: str) -> str:
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    elif url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql+psycopg://", 1)
    if url.startswith("postgresql+"):
        parsed = urlsplit(url)
        query = [
            (key, value)
            for key, value in parse_qsl(parsed.query, keep_blank_values=True)
            if key not in {"pgbouncer", "prepared_statement_cache_size"}
        ]
        return urlunsplit(
            (parsed.scheme, parsed.netloc, parsed.path, urlencode(query), parsed.fragment)
        )
    return url


database_url = normalize_database_url(settings.database_url)
try:
    engine = create_engine(
        database_url,
        connect_args={"check_same_thread": False} if database_url.startswith("sqlite") else {},
        pool_pre_ping=True,
    )
    if not database_url.startswith("sqlite"):
        with engine.connect() as connection:
            connection.execute(text("select 1"))
except Exception as error:
    logging.getLogger(__name__).warning(
        "PostgreSQL connection failed; using SQLite fallback: %s",
        str(error).splitlines()[0],
    )
    database_url = f"sqlite:///{(DATA_DIR / 'crop_monitor.db').as_posix()}"
    engine = create_engine(
        database_url,
        connect_args={"check_same_thread": False},
        pool_pre_ping=True,
    )
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


class Base(DeclarativeBase):
    pass


def get_db() -> Generator[Session, None, None]:
    with SessionLocal() as database:
        yield database


def init_db() -> None:
    Base.metadata.create_all(bind=engine)
